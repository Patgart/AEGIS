"""Report intake (WP-008-01, docs/api/REPORTS.md). Tenant context must be set.

Every function runs in the caller's (request) transaction under row-level security,
so another tenant's report id is simply not found. A submission stores the intake,
the pending bytes and the job in that one transaction; it commits before the
response, so an acknowledged submission is durable.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import datetime

from sqlalchemy import Connection, Row, text

from app import audit
from app.core.config import Settings
from app.reports.schemas import (
    ReportIntake,
    ReportState,
    ReportSubmission,
    SubmissionOutcome,
)

ACCEPTED_MEDIA_TYPES = frozenset(
    {"application/xml", "text/xml", "application/gzip", "application/x-gzip", "application/zip"}
)
BACKLOG_RETRY_AFTER_SECONDS = 60


class ReportError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


_NOT_FOUND = ReportError(404, "not_found", "Not Found")

_COLUMNS = (
    "id, state, state_reason, received_at, state_changed_at, size_bytes, "
    "encode(sha256, 'hex') AS sha256, content_type, submitted_by"
)


def _intake(row: Row[tuple[object, ...]]) -> ReportIntake:
    return ReportIntake.model_validate(row._asdict())


def media_type(header: str | None) -> str:
    """Normalized media type of a Content-Type header, or 415."""
    value = (header or "").split(";", 1)[0].strip().lower()
    if value not in ACCEPTED_MEDIA_TYPES:
        raise ReportError(
            415,
            "unsupported_media_type",
            "Submit XML, gzip or zip report files",
        )
    return value


def _lock_tenant_intake(conn: Connection, tenant_id: uuid.UUID) -> None:
    # Serializes submissions within one tenant for the rest of the transaction, so
    # the deduplication outcome and the pending bounds are decided one at a time.
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"aegis.report_intake:{tenant_id}"},
    )


def _check_pending_bounds(conn: Connection, settings: Settings, size: int) -> None:
    count, total = conn.execute(
        text(
            "SELECT count(*), coalesce(sum(i.size_bytes), 0) FROM report_pending_payloads p "
            "JOIN report_intakes i ON i.id = p.intake_id"
        )
    ).one()
    if (
        count + 1 > settings.report_max_pending_per_tenant
        or total + size > settings.report_max_pending_bytes_per_tenant
    ):
        raise ReportError(
            429,
            "intake_backlog_full",
            "Too many reports are waiting to be processed; retry later",
            {"Retry-After": str(BACKLOG_RETRY_AFTER_SECONDS)},
        )


def submit(
    conn: Connection,
    settings: Settings,
    tenant_id: uuid.UUID,
    account_id: uuid.UUID,
    body: bytes,
    content_type: str,
    request_id: str | None,
) -> ReportSubmission:
    if not body:
        raise ReportError(422, "empty_report", "The submitted report is empty")
    digest = hashlib.sha256(body).digest()
    _lock_tenant_intake(conn, tenant_id)
    existing = conn.execute(
        text(f"SELECT {_COLUMNS} FROM report_intakes WHERE sha256 = :d FOR UPDATE"),  # noqa: S608
        {"d": digest},
    ).one_or_none()

    if existing is not None and existing.state != ReportState.NEEDS_RESUBMISSION:
        outcome, intake_id = SubmissionOutcome.DUPLICATE, existing.id
    elif existing is not None:
        # needs_resubmission -> pending: the only way back, by identical bytes.
        _check_pending_bounds(conn, settings, len(body))
        intake_id = existing.id
        conn.execute(
            text(
                "INSERT INTO report_pending_payloads (intake_id, tenant_id, body) "
                "VALUES (:id, :t, :b)"
            ),
            {"id": intake_id, "t": tenant_id, "b": body},
        )
        conn.execute(
            text(
                "UPDATE report_intakes SET state = 'pending', state_changed_at = now() "
                "WHERE id = :id"
            ),
            {"id": intake_id},
        )
        conn.execute(
            text(
                "UPDATE report_jobs SET state = 'queued', available_at = now(), attempts = 0, "
                "lease_until = NULL, worker = NULL, last_error_code = NULL "
                "WHERE intake_id = :id AND state = 'parked'"
            ),
            {"id": intake_id},
        )
        conn.execute(
            text(
                "INSERT INTO report_requeue_events (tenant_id, intake_id, account_id) "
                "VALUES (:t, :id, :a)"
            ),
            {"t": tenant_id, "id": intake_id, "a": account_id},
        )
        outcome = SubmissionOutcome.REQUEUED
    else:
        _check_pending_bounds(conn, settings, len(body))
        intake_id = uuid.uuid4()
        conn.execute(
            text(
                "INSERT INTO report_intakes (id, tenant_id, sha256, size_bytes, content_type, "
                "submitted_by, request_id) VALUES (:id, :t, :d, :n, :ct, :a, :rid)"
            ),
            {
                "id": intake_id,
                "t": tenant_id,
                "d": digest,
                "n": len(body),
                "ct": content_type,
                "a": account_id,
                "rid": request_id,
            },
        )
        conn.execute(
            text(
                "INSERT INTO report_pending_payloads (intake_id, tenant_id, body) "
                "VALUES (:id, :t, :b)"
            ),
            {"id": intake_id, "t": tenant_id, "b": body},
        )
        conn.execute(
            text("INSERT INTO report_jobs (intake_id, tenant_id) VALUES (:id, :t)"),
            {"id": intake_id, "t": tenant_id},
        )
        outcome = SubmissionOutcome.NEW

    audit.record(
        conn,
        action="report.submitted",
        outcome="success",
        actor_type="account",
        actor_id=account_id,
        tenant_id=tenant_id,
        resource_type="report",
        resource_id=str(intake_id),
        details={"outcome": outcome.value},
    )
    intake = get_report(conn, intake_id)
    return ReportSubmission(**intake.model_dump(), outcome=outcome)


def get_report(conn: Connection, report_id: uuid.UUID) -> ReportIntake:
    row = conn.execute(
        text(f"SELECT {_COLUMNS} FROM report_intakes WHERE id = :id"),  # noqa: S608
        {"id": report_id},
    ).one_or_none()
    if row is None:
        raise _NOT_FOUND
    return _intake(row)


def _encode_cursor(item: ReportIntake) -> str:
    raw = f"{item.received_at.isoformat()}|{item.id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
        at, ident = raw.split("|", 1)
        parsed = datetime.fromisoformat(at)
        if parsed.tzinfo is None:
            raise ValueError("naive timestamp")
        return parsed, uuid.UUID(ident)
    except (ValueError, UnicodeDecodeError):
        raise ReportError(422, "invalid_input", "Invalid cursor") from None


def list_reports(
    conn: Connection, limit: int, cursor: str | None, state: ReportState | None
) -> tuple[list[ReportIntake], str | None]:
    # Only constant fragments are interpolated; every value is a bind parameter.
    clauses: list[str] = []
    params: dict[str, object] = {"lim": limit + 1}
    if cursor:
        at, ident = _decode_cursor(cursor)
        clauses.append("(received_at, id) < (:at, :ident)")
        params.update({"at": at, "ident": ident})
    if state is not None:
        clauses.append("state = :state")
        params["state"] = state.value
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        text(
            f"SELECT {_COLUMNS} FROM report_intakes {where} "  # noqa: S608
            "ORDER BY received_at DESC, id DESC LIMIT :lim"
        ),
        params,
    ).all()
    items = [_intake(r) for r in rows[:limit]]
    return items, _encode_cursor(items[-1]) if len(rows) > limit else None
