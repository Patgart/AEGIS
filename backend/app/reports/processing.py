"""Processing of one pending intake (WP-008-02, docs/api/REPORTS.md "States").

``process_intake`` runs in the caller's transaction with the intake's tenant context
set. In that one transaction it parses the pending bytes, decides the outcome,
writes the normalized report (only when applied), deletes the bytes, records the
final state and completes the job. A crash before commit leaves everything as it
was, so the job can run again without double counting. The leased worker that
calls it, retries and the payload cap are in ``app.reports.worker`` (WP-008-03).

Outcomes:
* ``rejected`` (reason = parser code): unsafe or invalid input;
* ``quarantined`` / ``failure_report``: failure-report intake is disabled;
* ``unverified_domain`` / ``domain_not_verified``: the policy domain is not a
  verified domain of this tenant. The report's claims never authorize a domain;
* ``quarantined`` / ``identity_conflict``: another applied report of this tenant
  has the same identity (reporting organization, report id and date range) but
  different bytes;
* ``applied``: the normalized report and its records are stored.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Connection, text

from app import audit
from app.core.config import Settings
from app.domains import names
from app.reports import parser
from app.reports.parser import ParsedReport
from app.reports.schemas import ReportState

logger = logging.getLogger("aegis.reports")


@dataclass(frozen=True)
class Outcome:
    state: ReportState
    reason: str | None = None


def limits(settings: Settings) -> parser.Limits:
    return parser.Limits(
        max_expanded_bytes=settings.report_max_expanded_bytes,
        max_records=settings.report_max_records,
    )


def _timestamp(epoch: int) -> datetime:
    return datetime.fromtimestamp(epoch, UTC)


def _verified_domain(conn: Connection, policy_domain: str) -> uuid.UUID | None:
    try:
        name, _ = names.normalize(policy_domain)
    except names.InvalidDomainName:
        return None
    found: uuid.UUID | None = conn.execute(
        text("SELECT id FROM domains WHERE name = :n AND status = 'verified'"), {"n": name}
    ).scalar_one_or_none()
    return found


def _store(
    conn: Connection,
    tenant_id: uuid.UUID,
    intake_id: uuid.UUID,
    domain_id: uuid.UUID,
    report: ParsedReport,
) -> bool:
    """Insert the normalized report; False if its identity already exists."""
    stored = conn.execute(
        text(
            "INSERT INTO aggregate_reports (intake_id, tenant_id, domain_id, format, org_name, "
            "org_key, report_id, email, begin_at, end_at, policy, record_count, message_count) "
            "VALUES (:id, :t, :d, :f, :org, :key, :rid, :email, :b, :e, CAST(:policy AS jsonb), "
            ":records, :messages) "
            "ON CONFLICT (tenant_id, org_key, report_id, begin_at, end_at) DO NOTHING "
            "RETURNING intake_id"
        ),
        {
            "id": intake_id,
            "t": tenant_id,
            "d": domain_id,
            "f": report.format,
            "org": report.org_name,
            "key": report.org_name.lower(),
            "rid": report.report_id,
            "email": report.email,
            "b": _timestamp(report.begin),
            "e": _timestamp(report.end),
            "policy": json.dumps(report.policy, sort_keys=True),
            "records": len(report.records),
            "messages": report.message_count,
        },
    ).scalar_one_or_none()
    if stored is None:
        return False
    conn.execute(
        text(
            "INSERT INTO aggregate_records (tenant_id, intake_id, domain_id, source_ip, "
            "message_count, disposition, dkim_aligned, spf_aligned, override_reasons, "
            "header_from, envelope_from, envelope_to, dkim_results, spf_results) VALUES "
            "(:t, :id, :d, CAST(:ip AS inet), :n, :disp, :dkim, :spf, :reasons, :hf, :ef, :et, "
            "CAST(:dr AS jsonb), CAST(:sr AS jsonb))"
        ),
        [
            {
                "t": tenant_id,
                "id": intake_id,
                "d": domain_id,
                "ip": r.source_ip,
                "n": r.count,
                "disp": r.disposition,
                "dkim": r.dkim,
                "spf": r.spf,
                "reasons": list(r.reasons),
                "hf": r.header_from,
                "ef": r.envelope_from,
                "et": r.envelope_to,
                "dr": json.dumps(
                    [
                        {"domain": a.domain, "selector": a.selector, "result": a.result}
                        for a in r.dkim_results
                    ]
                ),
                "sr": json.dumps(
                    [
                        {"domain": a.domain, "scope": a.scope, "result": a.result}
                        for a in r.spf_results
                    ]
                ),
            }
            for r in report.records
        ],
    )
    return True


def decide(
    conn: Connection,
    settings: Settings,
    tenant_id: uuid.UUID,
    intake_id: uuid.UUID,
    body: bytes,
) -> Outcome:
    try:
        report = parser.parse(body, limits(settings))
    except parser.Rejected as exc:
        return Outcome(ReportState.REJECTED, exc.code)
    except parser.FailureReport:
        return Outcome(ReportState.QUARANTINED, "failure_report")
    domain_id = _verified_domain(conn, report.policy_domain)
    if domain_id is None:
        return Outcome(ReportState.UNVERIFIED_DOMAIN, "domain_not_verified")
    if not _store(conn, tenant_id, intake_id, domain_id, report):
        return Outcome(ReportState.QUARANTINED, "identity_conflict")
    return Outcome(ReportState.APPLIED)


def process_intake(conn: Connection, settings: Settings, intake_id: uuid.UUID) -> Outcome | None:
    """Process one pending intake; None if it is not pending or has no bytes."""
    row = conn.execute(
        text(
            "SELECT i.tenant_id, p.body FROM report_intakes i "
            "JOIN report_pending_payloads p ON p.intake_id = i.id "
            "WHERE i.id = :id AND i.state = 'pending' FOR UPDATE OF i, p"
        ),
        {"id": intake_id},
    ).one_or_none()
    if row is None:
        return None
    tenant_id: uuid.UUID = row.tenant_id
    outcome = decide(conn, settings, tenant_id, intake_id, bytes(row.body))
    finish(conn, tenant_id, intake_id, outcome)
    return outcome


def finish(
    conn: Connection,
    tenant_id: uuid.UUID,
    intake_id: uuid.UUID,
    outcome: Outcome,
    *,
    action: str = "report.processed",
) -> None:
    """Record a final state for a locked pending intake, in the caller's transaction.

    Deletes the pending bytes, sets the intake state, completes the job and writes
    the audit event (actor ``system``), so the effect and the deletion commit together.
    """
    conn.execute(
        text("DELETE FROM report_pending_payloads WHERE intake_id = :id"), {"id": intake_id}
    )
    conn.execute(
        text(
            "UPDATE report_intakes SET state = :s, state_reason = :r, state_changed_at = now() "
            "WHERE id = :id"
        ),
        {"s": outcome.state.value, "r": outcome.reason, "id": intake_id},
    )
    conn.execute(
        text(
            "UPDATE report_jobs SET state = 'done', lease_until = NULL, last_error_code = NULL "
            "WHERE intake_id = :id"
        ),
        {"id": intake_id},
    )
    details: dict[str, object] = {"outcome": outcome.state.value}
    if outcome.reason:
        details["reason"] = outcome.reason
    audit.record(
        conn,
        action=action,
        outcome="success",
        actor_type="system",
        actor_id=None,
        tenant_id=tenant_id,
        resource_type="report",
        resource_id=str(intake_id),
        details=details,
    )
    logger.info(
        action.replace(".", "_"),
        extra={"fields": {"outcome": outcome.state.value, "reason": outcome.reason}},
    )
