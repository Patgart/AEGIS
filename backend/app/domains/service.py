"""Domain inventory and TXT verification (WP-004). Tenant context must be set.

Every function runs in the caller's (request) transaction under row-level security,
so a domain id from another tenant is simply not found.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection, Row, text

from app import audit
from app.core.config import Settings
from app.domains import names
from app.domains.resolver import ResolverUnavailable, TxtResolver
from app.domains.schemas import (
    Challenge,
    Domain,
    DomainStatus,
    VerificationOutcome,
    VerificationResult,
)

VALUE_PREFIX = "aegis-domain-verification="


class DomainError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


_NOT_FOUND = DomainError(404, "not_found", "Not Found")

_COLUMNS = (
    "d.id, d.name, d.display_name, d.status, d.created_at, d.verified_at, "
    "CASE WHEN d.status = 'pending' AND c.consumed_at IS NULL THEN c.expires_at END "
    "AS challenge_expires_at"
)
_FROM = "FROM domains d LEFT JOIN domain_challenges c ON c.domain_id = d.id"


def _domain(row: Row[tuple[object, ...]]) -> Domain:
    return Domain.model_validate(row._asdict())


def value_hash(tenant_id: uuid.UUID, domain_id: uuid.UUID, value: str) -> bytes:
    """Hash of a TXT value bound to tenant and domain, so a value is useless elsewhere."""
    material = f"aegis-domain-challenge-v1:{tenant_id}:{domain_id}:{value}".encode()
    return hashlib.sha256(material).digest()


def _encode_cursor(name: str) -> str:
    return base64.urlsafe_b64encode(name.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> str:
    try:
        return base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        raise DomainError(422, "invalid_input", "Invalid cursor") from None


def list_domains(
    conn: Connection, limit: int, cursor: str | None
) -> tuple[list[Domain], str | None]:
    after = _decode_cursor(cursor) if cursor else ""
    rows = conn.execute(
        text(f"SELECT {_COLUMNS} {_FROM} WHERE d.name > :after ORDER BY d.name LIMIT :lim"),
        {"after": after, "lim": limit + 1},
    ).all()
    items = [_domain(r) for r in rows[:limit]]
    return items, _encode_cursor(items[-1].name) if len(rows) > limit else None


def get_domain(conn: Connection, domain_id: uuid.UUID) -> Domain:
    row = conn.execute(
        text(f"SELECT {_COLUMNS} {_FROM} WHERE d.id = :id"), {"id": domain_id}
    ).one_or_none()
    if row is None:
        raise _NOT_FOUND
    return _domain(row)


def create_domain(
    conn: Connection, tenant_id: uuid.UUID, actor: uuid.UUID, raw_name: str
) -> Domain:
    try:
        name, display = names.normalize(raw_name)
    except names.InvalidDomainName as exc:
        raise DomainError(422, "invalid_domain_name", str(exc)) from None
    created = conn.execute(
        text(
            "INSERT INTO domains (id, tenant_id, name, display_name, created_by) "
            "VALUES (:id, :t, :n, :d, :a) ON CONFLICT (tenant_id, name) DO NOTHING RETURNING id"
        ),
        {"id": uuid.uuid4(), "t": tenant_id, "n": name, "d": display, "a": actor},
    ).scalar_one_or_none()
    if created is None:
        raise DomainError(409, "domain_exists", "Domain already exists in this tenant")
    audit.record(
        conn,
        action="domain.created",
        outcome="success",
        actor_type="account",
        actor_id=actor,
        tenant_id=tenant_id,
        resource_type="domain",
        resource_id=str(created),
        details={"name": name},
    )
    return get_domain(conn, created)


def _lock(conn: Connection, domain_id: uuid.UUID) -> Row[tuple[object, ...]]:
    row = conn.execute(
        text("SELECT id, name, status FROM domains WHERE id = :id FOR UPDATE"), {"id": domain_id}
    ).one_or_none()
    if row is None:
        raise _NOT_FOUND
    return row


def issue_challenge(
    conn: Connection,
    settings: Settings,
    tenant_id: uuid.UUID,
    actor: uuid.UUID,
    domain_id: uuid.UUID,
) -> Challenge:
    domain = _lock(conn, domain_id)
    if domain.status == DomainStatus.VERIFIED:
        raise DomainError(409, "already_verified", "Domain is already verified")
    value = VALUE_PREFIX + secrets.token_urlsafe(32)
    expires_at: datetime = conn.execute(
        text(
            "INSERT INTO domain_challenges "
            "(domain_id, tenant_id, value_hash, issued_at, expires_at) "
            "VALUES (:d, :t, :h, now(), now() + make_interval(secs => :ttl)) "
            "ON CONFLICT (domain_id) DO UPDATE SET value_hash = EXCLUDED.value_hash, "
            "issued_at = EXCLUDED.issued_at, expires_at = EXCLUDED.expires_at, consumed_at = NULL "
            "RETURNING expires_at"
        ),
        {
            "d": domain_id,
            "t": tenant_id,
            "h": value_hash(tenant_id, domain_id, value),
            "ttl": settings.domain_challenge_ttl_seconds,
        },
    ).scalar_one()
    audit.record(
        conn,
        action="domain.challenge_issued",
        outcome="success",
        actor_type="account",
        actor_id=actor,
        tenant_id=tenant_id,
        resource_type="domain",
        resource_id=str(domain_id),
    )
    return Challenge(
        domain_id=domain_id,
        record_name=names.challenge_record_name(str(domain.name)),
        record_type="TXT",
        record_value=value,
        expires_at=expires_at,
    )


def _check_rate(
    conn: Connection, settings: Settings, tenant_id: uuid.UUID, domain_id: uuid.UUID
) -> None:
    counts = conn.execute(
        text(
            "SELECT count(*) FILTER (WHERE domain_id = :d) AS per_domain, count(*) AS per_tenant "
            "FROM domain_verification_attempts WHERE attempted_at > now() - interval '1 minute'"
        ),
        {"d": domain_id},
    ).one()
    if (
        counts.per_domain >= settings.dns_verify_per_domain_per_minute
        or counts.per_tenant >= settings.dns_verify_per_tenant_per_minute
    ):
        raise DomainError(
            429, "rate_limited", "Too many attempts; try again later", {"Retry-After": "60"}
        )
    conn.execute(
        text("INSERT INTO domain_verification_attempts (tenant_id, domain_id) VALUES (:t, :d)"),
        {"t": tenant_id, "d": domain_id},
    )
    # Keep the ledger small; rows older than the window carry no information.
    conn.execute(
        text(
            "DELETE FROM domain_verification_attempts "
            "WHERE domain_id = :d AND attempted_at < now() - interval '10 minutes'"
        ),
        {"d": domain_id},
    )


@dataclass(frozen=True)
class VerifyCall:
    """Inputs for a verification; the resolver is injected for testability."""

    tenant_id: uuid.UUID
    actor: uuid.UUID
    domain_id: uuid.UUID


def verify(
    conn: Connection, settings: Settings, resolver: TxtResolver, call: VerifyCall
) -> VerificationResult:
    tenant_id, domain_id = call.tenant_id, call.domain_id
    # The row lock serializes concurrent verifications of one domain: exactly one can
    # move it to verified, the others then see already_verified. It also serializes the
    # rate-limit ledger per domain.
    domain = _lock(conn, domain_id)
    if domain.status == DomainStatus.VERIFIED:
        return _result(conn, VerificationOutcome.ALREADY_VERIFIED, domain_id)
    _check_rate(conn, settings, tenant_id, domain_id)
    challenge = conn.execute(
        text(
            "SELECT value_hash, expires_at <= now() AS expired FROM domain_challenges "
            "WHERE domain_id = :d AND consumed_at IS NULL"
        ),
        {"d": domain_id},
    ).one_or_none()
    if challenge is None:
        raise DomainError(409, "no_active_challenge", "Issue a challenge first")
    if challenge.expired:
        return _audited(conn, call, VerificationOutcome.EXPIRED)
    try:
        answer = resolver.lookup_txt(names.challenge_record_name(str(domain.name)))
    except ResolverUnavailable:
        audit.record(
            conn,
            action="domain.verification",
            outcome="failed",
            actor_type="account",
            actor_id=call.actor,
            tenant_id=tenant_id,
            resource_type="domain",
            resource_id=str(domain_id),
            details={"outcome": "dns_unavailable"},
        )
        raise DomainError(503, "dns_unavailable", "DNS lookup failed; try again later") from None
    if not answer.records:
        return _audited(conn, call, VerificationOutcome.PENDING)
    expected = bytes(challenge.value_hash)
    if not any(
        hmac.compare_digest(value_hash(tenant_id, domain_id, record), expected)
        for record in answer.records
    ):
        return _audited(conn, call, VerificationOutcome.MISMATCH)
    conn.execute(
        text("UPDATE domains SET status = 'verified', verified_at = now() WHERE id = :d"),
        {"d": domain_id},
    )
    conn.execute(
        text("UPDATE domain_challenges SET consumed_at = now() WHERE domain_id = :d"),
        {"d": domain_id},
    )
    return _audited(conn, call, VerificationOutcome.VERIFIED)


def _audited(
    conn: Connection, call: VerifyCall, outcome: VerificationOutcome
) -> VerificationResult:
    audit.record(
        conn,
        action="domain.verification",
        outcome="success" if outcome == VerificationOutcome.VERIFIED else "failed",
        actor_type="account",
        actor_id=call.actor,
        tenant_id=call.tenant_id,
        resource_type="domain",
        resource_id=str(call.domain_id),
        details={"outcome": outcome.value},
    )
    return _result(conn, outcome, call.domain_id)


def _result(
    conn: Connection, outcome: VerificationOutcome, domain_id: uuid.UUID
) -> VerificationResult:
    checked_at: datetime = conn.execute(text("SELECT now()")).scalar_one()
    return VerificationResult(
        outcome=outcome, domain=get_domain(conn, domain_id), checked_at=checked_at
    )
