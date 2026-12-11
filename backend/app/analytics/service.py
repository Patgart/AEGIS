"""Analytics queries (WP-009-01, docs/api/WP009_CONSUMER_CONTRACT.md).

Runs as the runtime role inside the request transaction with the tenant context set,
so row-level security limits every query to the tenant. Only ``aggregate_reports``
and ``aggregate_records`` are read: analytics never sees intakes in other states.

Window: a report belongs to the UTC day of its ``begin_at`` (no proration). A range
``from``..``to`` (inclusive UTC dates, at most 366 days) selects reports with
``begin_at`` in ``[from 00:00Z, to + 1 day 00:00Z)``.

Counts are summed in PostgreSQL (``numeric``, exact) and returned as decimal strings.
DMARC pass means DKIM or SPF aligned pass, as reported; disposition is separate.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Connection, text

from app.analytics.schemas import (
    AnalyticsSummary,
    AuthResult,
    Dispositions,
    EvidenceRecord,
    SourceSummary,
)

MAX_DAYS = 366
MAX_ORGS = 20


class AnalyticsError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


_NOT_FOUND = AnalyticsError(404, "not_found", "Not Found")


@dataclass(frozen=True)
class Window:
    domain_id: uuid.UUID
    first: date
    last: date

    @property
    def params(self) -> dict[str, object]:
        # The exclusive upper bound (last + 1 day) is computed in PostgreSQL: for the last
        # day Python can represent (9999-12-31, which reports may carry) it would overflow.
        return {"d": self.domain_id, "lo": self.first, "hi": self.last}


def window(conn: Connection, domain_id: uuid.UUID, first: date, last: date) -> Window:
    """Validate the range and require a verified domain of this tenant (else 404)."""
    if last < first:
        raise AnalyticsError(422, "invalid_input", "'to' must not be before 'from'")
    if (last - first).days + 1 > MAX_DAYS:
        raise AnalyticsError(422, "invalid_input", f"The range is limited to {MAX_DAYS} days")
    verified = conn.execute(
        text("SELECT 1 FROM domains WHERE id = :d AND status = 'verified'"), {"d": domain_id}
    ).first()
    if verified is None:
        raise _NOT_FOUND
    return Window(domain_id, first, last)


_IN_WINDOW = (
    "a.domain_id = :d "
    "AND a.begin_at >= CAST(:lo AS date)::timestamp AT TIME ZONE 'UTC' "
    "AND a.begin_at < (CAST(:hi AS date) + 1)::timestamp AT TIME ZONE 'UTC'"
)
# Record ids are bigint identities.
MAX_RECORD_ID = 2**63 - 1
_ALIGNED = "(r.dkim_aligned = 'pass' OR r.spf_aligned = 'pass')"


def _sum(condition: str | None = None) -> str:
    inner = (
        f"CASE WHEN {condition} THEN r.message_count ELSE 0 END"
        if condition
        else ("r.message_count")
    )
    return f"coalesce(sum({inner}), 0)::numeric::text"


def summary(conn: Connection, w: Window) -> AnalyticsSummary:
    row = conn.execute(
        text(
            "SELECT count(DISTINCT a.intake_id) AS reports, "  # noqa: S608 - constants only
            f"{_sum()} AS messages, "
            f"{_sum(_ALIGNED)} AS dmarc_pass, "
            f"{_sum('NOT ' + _ALIGNED)} AS dmarc_fail, "
            f"{_sum("r.dkim_aligned = 'pass'")} AS dkim_pass, "
            f"{_sum("r.dkim_aligned = 'fail'")} AS dkim_fail, "
            f"{_sum("r.spf_aligned = 'pass'")} AS spf_pass, "
            f"{_sum("r.spf_aligned = 'fail'")} AS spf_fail, "
            f"{_sum("r.disposition = 'none'")} AS d_none, "
            f"{_sum("r.disposition = 'pass'")} AS d_pass, "
            f"{_sum("r.disposition = 'quarantine'")} AS d_quarantine, "
            f"{_sum("r.disposition = 'reject'")} AS d_reject "
            "FROM aggregate_reports a JOIN aggregate_records r ON r.intake_id = a.intake_id "
            f"WHERE {_IN_WINDOW}"
        ),
        w.params,
    ).one()
    return AnalyticsSummary(
        domain_id=w.domain_id,
        from_=w.first,
        to=w.last,
        reports=row.reports,
        messages=row.messages,
        dmarc_pass=row.dmarc_pass,
        dmarc_fail=row.dmarc_fail,
        dkim_aligned_pass=row.dkim_pass,
        dkim_aligned_fail=row.dkim_fail,
        spf_aligned_pass=row.spf_pass,
        spf_aligned_fail=row.spf_fail,
        disposition=Dispositions(
            none=row.d_none, pass_=row.d_pass, quarantine=row.d_quarantine, reject=row.d_reject
        ),
    )


def _encode(*parts: str) -> str:
    return base64.urlsafe_b64encode("|".join(parts).encode()).decode().rstrip("=")


def _decode(cursor: str, n: int) -> list[str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        raise AnalyticsError(422, "invalid_input", "Invalid cursor") from None
    parts = raw.split("|")
    if len(parts) != n:
        raise AnalyticsError(422, "invalid_input", "Invalid cursor")
    return parts


def _ip(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        raise AnalyticsError(422, "invalid_input", "Invalid IP address") from None


def _count(value: str) -> str:
    if not value.isdigit() or (len(value) > 1 and value[0] == "0") or len(value) > 40:
        raise AnalyticsError(422, "invalid_input", "Invalid cursor")
    return value


def _cursor_time(value: str) -> datetime:
    """A record cursor's report time: an aware timestamp that storage can hold."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise AnalyticsError(422, "invalid_input", "Invalid cursor") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise AnalyticsError(422, "invalid_input", "Invalid cursor")
    return parsed


def _cursor_id(value: str) -> int:
    if not value.isdigit() or len(value) > 19 or int(value) > MAX_RECORD_ID:
        raise AnalyticsError(422, "invalid_input", "Invalid cursor")
    return int(value)


def sources(
    conn: Connection, w: Window, limit: int, cursor: str | None
) -> tuple[list[SourceSummary], str | None]:
    """Sources by messages (descending), then IP (ascending, inet order)."""
    params = {**w.params, "lim": limit + 1}
    after = ""
    if cursor:
        messages, ip = _decode(cursor, 2)
        params.update({"cm": _count(messages), "cip": _ip(ip)})
        after = (
            "WHERE s.messages < CAST(:cm AS numeric) OR "
            "(s.messages = CAST(:cm AS numeric) AND s.source_ip > CAST(:cip AS inet))"
        )
    rows = conn.execute(
        text(
            "SELECT host(s.source_ip) AS ip, s.messages::text AS messages, "  # noqa: S608
            "s.dmarc_pass::text AS dmarc_pass, (s.messages - s.dmarc_pass)::text AS dmarc_fail, "
            "s.reports, s.orgs FROM (SELECT r.source_ip, "
            "sum(r.message_count)::numeric AS messages, "
            f"coalesce(sum(CASE WHEN {_ALIGNED} THEN r.message_count ELSE 0 END), 0)::numeric "
            "AS dmarc_pass, count(DISTINCT a.intake_id) AS reports, "
            f"(array_agg(DISTINCT a.org_name ORDER BY a.org_name))[1:{MAX_ORGS}] AS orgs "
            "FROM aggregate_reports a JOIN aggregate_records r ON r.intake_id = a.intake_id "
            f"WHERE {_IN_WINDOW} GROUP BY r.source_ip) s {after} "
            "ORDER BY s.messages DESC, s.source_ip ASC LIMIT :lim"
        ),
        params,
    ).all()
    items = [
        SourceSummary(
            source_ip=r.ip,
            messages=r.messages,
            dmarc_pass=r.dmarc_pass,
            dmarc_fail=r.dmarc_fail,
            reports=r.reports,
            reporting_orgs=list(r.orgs),
        )
        for r in rows[:limit]
    ]
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        next_cursor = _encode(last.messages, last.source_ip)
    return items, next_cursor


def _results(raw: object) -> list[AuthResult]:
    data = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, list):
        return []
    return [AuthResult(**item) for item in data]


def records(
    conn: Connection, w: Window, source: str, limit: int, cursor: str | None
) -> tuple[str, list[EvidenceRecord], str | None]:
    """Evidence rows of one source, newest report first, then record id."""
    ip = _ip(source)
    params = {**w.params, "ip": ip, "lim": limit + 1}
    after = ""
    if cursor:
        at, ident = _decode(cursor, 2)
        params.update({"cat": _cursor_time(at), "cid": _cursor_id(ident)})
        after = "AND (a.begin_at, r.id) < (:cat, :cid)"
    rows = conn.execute(
        text(
            "SELECT r.id, a.intake_id, a.org_name, a.report_id, a.begin_at, a.end_at, "  # noqa: S608
            "r.message_count::text AS messages, r.disposition, r.dkim_aligned, "
            "r.spf_aligned, r.override_reasons, r.header_from, r.envelope_from, r.envelope_to, "
            "r.dkim_results, r.spf_results "
            "FROM aggregate_reports a JOIN aggregate_records r ON r.intake_id = a.intake_id "
            f"WHERE {_IN_WINDOW} AND r.source_ip = CAST(:ip AS inet) {after} "
            "ORDER BY a.begin_at DESC, r.id DESC LIMIT :lim"
        ),
        params,
    ).all()
    items = [
        EvidenceRecord(
            id=r.id,
            report=r.intake_id,
            org_name=r.org_name,
            report_id=r.report_id,
            begin_at=r.begin_at,
            end_at=r.end_at,
            source_ip=ip,
            messages=r.messages,
            disposition=r.disposition,
            dkim_aligned=r.dkim_aligned,
            spf_aligned=r.spf_aligned,
            override_reasons=list(r.override_reasons),
            header_from=r.header_from,
            envelope_from=r.envelope_from,
            envelope_to=r.envelope_to,
            dkim_results=_results(r.dkim_results),
            spf_results=_results(r.spf_results),
        )
        for r in rows[:limit]
    ]
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        next_cursor = _encode(last.begin_at.isoformat(), str(last.id))
    return ip, items, next_cursor
