# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 draft operations on PostgreSQL (psycopg). Synthetic data only; not product code.

Every binding change takes ``authz.binding_set`` FOR UPDATE, so changes and the administrator
repair serialise. Refusals return a reason class; the refusal audit is written and committed
without the refused change.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import registry
from .audit import AuditSink, DraftAuditSink

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
RULE = "R15/1"
TOKEN_PREFIX = "aegis_sa_"  # noqa: S105 (a public prefix, not a secret)
ADMIN_ROLE = "platform_administrator"
DISPOSITION_CONDITIONS = ("proven", "missing", "ambiguous", "superseded")


class RefusedError(Exception):
    """A refusal with a reason class (no secret or personal data)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- setup -------------------------------------------------------------------------------------


def apply_migration(conn: Any, name: str) -> None:
    conn.execute((MIGRATIONS / name).read_text(encoding="utf-8"))


def seed_registry(conn: Any) -> None:
    """Registry rows and the seven built-in roles (idempotent)."""
    with conn.transaction(), conn.cursor() as cur:
        for key in sorted(registry.ALL):
            cur.execute(
                "INSERT INTO authz.permission (key, scope, service_allowed)"
                " VALUES (%s, %s, %s) ON CONFLICT (key) DO NOTHING",
                (key, registry.scope_of(key), key in registry.SERVICE_ACCOUNT_PERMISSIONS),
            )
        for key, perms in registry.BUILTIN_ROLES.items():
            cur.execute(
                "INSERT INTO authz.role (id, name, builtin_key) VALUES (%s, %s, %s)"
                " ON CONFLICT (builtin_key) DO NOTHING",
                (uuid.uuid5(uuid.NAMESPACE_URL, "aegis:" + key), key, key),
            )
            for perm in sorted(perms):
                cur.execute(
                    "INSERT INTO authz.role_permission (role_id, permission_key)"
                    " VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (uuid.uuid5(uuid.NAMESPACE_URL, "aegis:" + key), perm),
                )


def builtin_role_id(key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, "aegis:" + key)


# --- policy ------------------------------------------------------------------------------------


def check_detail(
    conn: Any, *, kind: str, principal: uuid.UUID, perm: str, anchors: list[uuid.UUID]
) -> str:
    """Capability (403) before visibility (404), as in revision 5 (ADR-014)."""
    row = conn.execute(
        "SELECT authz.has_capability(%s, %s, %s)", (kind, principal, perm)
    ).fetchone()
    if not row or not row[0]:
        return "permission-denied"
    row = conn.execute(
        "SELECT authz.object_visible(%s, %s, %s, %s::uuid[])",
        (kind, principal, perm, anchors),
    ).fetchone()
    if not row or not row[0]:
        return "not-found"
    return "ok"


# --- bindings (serialised, delegation bounded by the issuer's own bindings) ---------------------


def _lock_binding_set(cur: Any) -> int:
    cur.execute("SELECT version FROM authz.binding_set WHERE id = 1 FOR UPDATE")
    return int(cur.fetchone()[0])


def _bump_binding_set(cur: Any) -> None:
    cur.execute("UPDATE authz.binding_set SET version = version + 1 WHERE id = 1")


def grant_binding(
    conn: Any,
    *,
    editor: uuid.UUID,
    kind: str,
    principal: uuid.UUID,
    role_id: uuid.UUID,
    groups: list[uuid.UUID] | None,
    audit: AuditSink | None = None,
) -> uuid.UUID:
    """R4 global needs organisation scope; R10 service accounts get the subset; R11 the editor
    must hold each permission with authority over the whole scope (organisation, or the groups
    of its own bindings that grant it). An empty group list is an organisation binding."""
    audit = audit or DraftAuditSink()
    refusal = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        cur.execute(
            "SELECT p.key, p.scope, p.service_allowed FROM authz.role_permission rp"
            " JOIN authz.permission p ON p.key = rp.permission_key WHERE rp.role_id = %s",
            (role_id,),
        )
        perms = cur.fetchall()
        reason = None
        for key, scope, service_allowed in perms:
            if scope == "global" and groups:
                reason = "global-needs-organisation"
            elif kind == "service_account" and not service_allowed:
                reason = "service-account-permission"
            elif not _editor_has_authority(cur, editor, key, groups):
                reason = "no-authority"
            if reason:
                break
        if reason is None and not perms:
            reason = "empty-role"
        if reason:
            audit.write(
                cur,
                action="authz.binding.refused",
                actor=str(editor),
                subject=str(principal),
                detail=reason,
            )
            refusal = reason
        if refusal is None:
            binding_id = uuid.uuid4()
            cur.execute(
                "INSERT INTO authz.binding (id, principal_kind, principal_id, role_id, scope_kind)"
                " VALUES (%s, %s, %s, %s, %s)",
                (binding_id, kind, principal, role_id, "groups" if groups else "organisation"),
            )
            for group in groups or []:
                cur.execute(
                    "INSERT INTO authz.binding_group (binding_id, group_id) VALUES (%s, %s)",
                    (binding_id, group),
                )
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="authz.binding.added",
                actor=str(editor),
                subject=str(binding_id),
                detail="groups" if groups else "organisation",
            )
    if refusal:
        _raise(refusal)
    return binding_id


def _raise(reason: str) -> Any:
    """Raised after the refusal audit has committed (an exception would roll it back)."""
    raise RefusedError(reason)


def _editor_has_authority(
    cur: Any, editor: uuid.UUID, perm: str, groups: list[uuid.UUID] | None
) -> bool:
    cur.execute("SELECT authz.org_grant('user', %s, %s)", (editor, perm))
    if cur.fetchone()[0]:
        return True
    if not groups:
        return False
    cur.execute(
        "SELECT bg.group_id FROM authz.binding b"
        " JOIN authz.role_permission rp ON rp.role_id = b.role_id"
        " JOIN authz.binding_group bg ON bg.binding_id = b.id"
        " WHERE b.principal_kind = 'user' AND b.principal_id = %s AND b.revoked_at IS NULL"
        " AND b.scope_kind = 'groups' AND rp.permission_key = %s",
        (editor, perm),
    )
    authorised = {row[0] for row in cur.fetchall()}
    return set(groups) <= authorised


def revoke_binding(
    conn: Any, *, editor: uuid.UUID, binding_id: uuid.UUID, audit: AuditSink | None = None
) -> None:
    """H7: the last usable organisation administrator cannot be removed by ordinary means."""
    audit = audit or DraftAuditSink()
    refusal = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        cur.execute(
            "SELECT b.principal_id, b.scope_kind, r.builtin_key FROM authz.binding b"
            " JOIN authz.role r ON r.id = b.role_id WHERE b.id = %s AND b.revoked_at IS NULL",
            (binding_id,),
        )
        row = cur.fetchone()
        if row is None:
            refusal = "unknown-binding"
        else:
            principal, scope, builtin = row
            if (
                builtin == ADMIN_ROLE
                and scope == "organisation"
                and usable_admin_count(cur, exclude=principal) == 0
            ):
                audit.write(
                    cur,
                    action="authz.binding.refused",
                    actor=str(editor),
                    subject=str(binding_id),
                    detail="last-administrator",
                )
                refusal = "last-administrator"
        if refusal is None:
            cur.execute("UPDATE authz.binding SET revoked_at = now() WHERE id = %s", (binding_id,))
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="authz.binding.removed",
                actor=str(editor),
                subject=str(binding_id),
                detail="ordinary",
            )
    if refusal:
        _raise(refusal)


def usable_admin_count(cur: Any, *, exclude: uuid.UUID | None = None) -> int:
    cur.execute(
        "SELECT count(DISTINCT b.principal_id) FROM authz.binding b"
        " JOIN authz.role r ON r.id = b.role_id"
        " JOIN authz.principal_user u ON u.id = b.principal_id"
        " WHERE r.builtin_key = %s AND b.scope_kind = 'organisation' AND b.revoked_at IS NULL"
        " AND u.is_active AND NOT u.needs_reenrolment AND b.principal_id IS DISTINCT FROM %s",
        (ADMIN_ROLE, exclude),
    )
    return int(cur.fetchone()[0])


def bound_admin_count(cur: Any) -> int:
    cur.execute(
        "SELECT count(*) FROM authz.binding b JOIN authz.role r ON r.id = b.role_id"
        " WHERE r.builtin_key = %s AND b.scope_kind = 'organisation' AND b.revoked_at IS NULL",
        (ADMIN_ROLE,),
    )
    return int(cur.fetchone()[0])


# --- service accounts and tokens (digest only) ------------------------------------------------


def create_service_account(
    conn: Any, *, editor: uuid.UUID, name: str, expires_at: datetime
) -> uuid.UUID:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT authz.org_grant('user', %s, 'service_accounts.manage')", (editor,))
        if not cur.fetchone()[0]:
            raise RefusedError("permission-denied")
        sa_id = uuid.uuid4()
        cur.execute(
            "INSERT INTO authz.service_account (id, name, issuer_id, expires_at)"
            " VALUES (%s, %s, %s, %s)",
            (sa_id, name, editor, expires_at),
        )
        DraftAuditSink().write(
            cur,
            action="service_account.created",
            actor=str(editor),
            subject=str(sa_id),
            detail="created",
        )
    return sa_id


def issue_token(
    conn: Any, *, editor: uuid.UUID, service_account: uuid.UUID, expires_at: datetime
) -> str:
    """Returns the plaintext once. Stores only its SHA-256 digest."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT authz.org_grant('user', %s, 'service_accounts.manage')", (editor,))
        if not cur.fetchone()[0]:
            raise RefusedError("permission-denied")
        cur.execute(
            "SELECT expires_at FROM authz.service_account WHERE id = %s AND is_active",
            (service_account,),
        )
        row = cur.fetchone()
        if row is None:
            raise RefusedError("unknown-service-account")
        if expires_at > row[0]:
            raise RefusedError("lifetime-exceeds-account")
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        cur.execute(
            "INSERT INTO authz.service_account_token"
            " (id, service_account_id, token_digest, prefix, expires_at)"
            " VALUES (%s, %s, %s, %s, %s)",
            (uuid.uuid4(), service_account, digest_of(token), token[:12], expires_at),
        )
        DraftAuditSink().write(
            cur,
            action="service_account.token.issued",
            actor=str(editor),
            subject=str(service_account),
            detail="prefix-only",
        )
    return token


def digest_of(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


def authenticate_token(conn: Any, token: str) -> uuid.UUID | None:
    """No cache: revocation and expiry apply to the next request."""
    row = conn.execute(
        "SELECT t.service_account_id FROM authz.service_account_token t"
        " JOIN authz.service_account s ON s.id = t.service_account_id"
        " WHERE t.token_digest = %s AND t.revoked_at IS NULL AND t.expires_at > now()"
        " AND s.is_active AND s.expires_at > now()",
        (digest_of(token),),
    ).fetchone()
    return row[0] if row else None


def revoke_token(conn: Any, *, editor: uuid.UUID, token: str) -> None:
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE authz.service_account_token SET revoked_at = now()"
            " WHERE token_digest = %s AND revoked_at IS NULL RETURNING service_account_id",
            (digest_of(token),),
        )
        row = cur.fetchone()
        if row is None:
            raise RefusedError("unknown-token")
        DraftAuditSink().write(
            cur,
            action="service_account.token.revoked",
            actor=str(editor),
            subject=str(row[0]),
            detail="prefix-only",
        )


# --- R15 evidence rule and disposition row (DEC-030/032, DEC-085) -----------------------------


@dataclass(frozen=True)
class Evaluation:
    condition: str
    evidence_event: int | None


def evaluate_r15(rows: list[dict[str, Any]]) -> Evaluation:
    """E1-E5 and E7 of WP-005 design 8.1 over the r15_evidence projection."""
    evidence = [
        r for r in rows if r["action"] == "enrolment-completed" and r["outcome"] == "success"
    ]  # E1
    if not evidence:
        return Evaluation("missing", None)
    if len(evidence) > 1:
        return Evaluation("ambiguous", None)
    event = evidence[0]
    if event["enrolment_state"] != "completed" or event["enrolment_completed_at"] is None:
        return Evaluation("superseded", event["event_id"])
    if event["target"] != f"token-version:{event['enrolment_token_version']}":
        return Evaluation("superseded", event["event_id"])
    if event["actor_id"] is None:
        return Evaluation("superseded", event["event_id"])
    same = event["account_created_at"] == event["enrolment_completed_at"] == event["occurred_at"]
    if not same:
        return Evaluation("superseded", event["event_id"])
    peers = [r for r in rows if r["account_created_at"] == event["enrolment_completed_at"]]
    if len({r["actor_id"] for r in peers}) > 1:
        return Evaluation("ambiguous", event["event_id"])
    return Evaluation("proven", event["event_id"])


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def evidence_digest(rows: list[dict[str, Any]]) -> str:
    ordered = sorted(rows, key=lambda r: (r["event_id"] or 0, str(r["actor_id"])))
    return hashlib.sha256(_canonical(ordered).encode("utf-8")).hexdigest()


def row_digest(
    *,
    sequence: int,
    rule: str,
    installation: str,
    condition: str,
    evidence_event: int | None,
    evidence_digest_: str,
) -> str:
    return hashlib.sha256(
        _canonical(
            {
                "sequence": sequence,
                "rule": rule,
                "installation": installation,
                "condition": condition,
                "evidence_event": evidence_event,
                "evidence_digest": evidence_digest_,
            }
        ).encode("utf-8")
    ).hexdigest()


def _evidence_rows(cur: Any) -> list[dict[str, Any]]:
    cur.execute(
        "SELECT event_id, actor_id, action, outcome, target, occurred_at,"
        " account_created_at, enrolment_state, enrolment_token_version,"
        " enrolment_completed_at FROM authz.r15_evidence"
        " ORDER BY event_id NULLS LAST, actor_id"
    )
    names = [d.name for d in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    for row in rows:
        row["target"] = row["target"] or ""
    return rows  # one row per account, with its enrolment event when it has one


def record_disposition(
    conn: Any, *, installation: str, audit: AuditSink | None = None
) -> tuple[int, str]:
    """D1: run by the host migration role only (grants). Appends one row. Binds nobody."""
    audit = audit or DraftAuditSink()
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        rows = _evidence_rows(cur)
        ev = evaluate_r15(rows)
        digest = evidence_digest(rows)
        cur.execute("SELECT COALESCE(max(sequence), 0) + 1 FROM authz.r15_disposition")
        seq = int(cur.fetchone()[0])
        rd = row_digest(
            sequence=seq,
            rule=RULE,
            installation=installation,
            condition=ev.condition,
            evidence_event=ev.evidence_event,
            evidence_digest_=digest,
        )
        cur.execute(
            "INSERT INTO authz.r15_disposition (sequence, rule, installation, condition,"
            " evidence_event, evidence_digest, row_digest) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (seq, RULE, installation, ev.condition, ev.evidence_event, digest, rd),
        )
        audit.write(
            cur,
            action="authz.r15.disposition-recorded",
            actor="host-migration",
            subject=str(seq),
            detail=ev.condition,
        )
    return seq, ev.condition


def governing_disposition(cur: Any, installation: str) -> tuple[int, str] | str:
    """Returns (sequence, condition) or a refusal reason (D2-D4)."""
    cur.execute(
        "SELECT sequence, rule, installation, condition, evidence_event, evidence_digest,"
        " row_digest FROM authz.r15_disposition ORDER BY sequence DESC LIMIT 1"
    )
    row = cur.fetchone()
    if row is None:
        return "no-r15-disposition"
    seq, rule, inst, condition, event, digest, stored = row
    if stored != row_digest(
        sequence=seq,
        rule=rule,
        installation=inst,
        condition=condition,
        evidence_event=event,
        evidence_digest_=digest,
    ):
        return "r15-disposition-invalid"
    if inst != installation:
        return "r15-disposition-foreign"
    if rule != RULE:
        return "r15-disposition-stale"
    rows = _evidence_rows(cur)
    if evidence_digest(rows) != digest:
        return "r15-disposition-stale"
    if evaluate_r15(rows).condition != condition:
        return "r15-disposition-invalid"
    return seq, condition


# --- administrator repair: prepare, then one revalidated transaction (H1-H4) -------------------


@dataclass(frozen=True)
class PreparedRepair:
    target: uuid.UUID
    username: str
    installation: str
    binding_version: int
    disposition_sequence: int
    invoker: str


def prepare_repair(
    conn: Any, *, username: str, typed: str, installation: str, invoker: str
) -> PreparedRepair:
    """Checks without a grant. A refusal here is audited and raised."""
    audit = DraftAuditSink()
    refusal = None
    with conn.transaction(), conn.cursor() as cur:
        reason = _repair_preflight(cur, username=username, typed=typed, installation=installation)
        if reason is None:
            cur.execute("SELECT version FROM authz.binding_set WHERE id = 1")
            version = int(cur.fetchone()[0])
            cur.execute("SELECT id FROM authz.principal_user WHERE username = %s", (username,))
            target = cur.fetchone()[0]
            gov = governing_disposition(cur, installation)
            if isinstance(gov, str):
                reason = gov
        if reason is not None:
            audit.write(
                cur, action="administrator-repair-refused", actor=invoker, subject="", detail=reason
            )
            refusal = reason
        else:
            prepared = PreparedRepair(target, username, installation, version, gov[0], invoker)
    if refusal:
        _raise(refusal)
    return prepared


def _repair_preflight(cur: Any, *, username: str, typed: str, installation: str) -> str | None:
    if typed.strip() != installation:
        return "not-confirmed"
    if bound_admin_count(cur) > 0:
        if usable_admin_count(cur) > 0:
            return "administrator-exists"
        return "restricted-administrator"
    cur.execute(
        "SELECT is_active, needs_reenrolment FROM authz.principal_user WHERE username = %s",
        (username,),
    )
    found = cur.fetchone()
    if found is None:
        return "unknown-account"
    if not found[0]:
        return "target-inactive"
    if found[1]:
        return "target-restricted"
    return None


def commit_repair(conn: Any, prepared: PreparedRepair) -> str:
    """One transaction under the binding-set lock. Returns 'granted' or the refusal reason.

    A refusal is committed as its audit record only; the binding and the version do not change.
    """
    audit = DraftAuditSink()
    with conn.transaction(), conn.cursor() as cur:
        version = _lock_binding_set(cur)
        reason = None
        if version != prepared.binding_version:
            reason = "concurrent-change"
        if reason is None and bound_admin_count(cur) > 0:
            reason = (
                "administrator-exists" if usable_admin_count(cur) else "restricted-administrator"
            )
        if reason is None:
            cur.execute(
                "SELECT id, username, is_active, needs_reenrolment FROM authz.principal_user"
                " WHERE username = %s",
                (prepared.username,),
            )
            current = cur.fetchone()
            if current is None:
                reason = "unknown-account"
            elif current[0] != prepared.target:
                reason = "target-changed"
            elif not current[2]:
                reason = "target-inactive"
            elif current[3]:
                reason = "target-restricted"
        if reason is None:
            gov = governing_disposition(cur, prepared.installation)
            if isinstance(gov, str):
                reason = gov
            elif gov[0] != prepared.disposition_sequence:
                reason = "r15-disposition-changed"
        if reason is not None:
            audit.write(
                cur,
                action="administrator-repair-refused",
                actor=prepared.invoker,
                subject=str(prepared.target),
                detail=reason,
            )
            return reason
        cur.execute(
            "INSERT INTO authz.binding (id, principal_kind, principal_id, role_id, scope_kind)"
            " VALUES (%s, 'user', %s, %s, 'organisation')",
            (uuid.uuid4(), prepared.target, builtin_role_id(ADMIN_ROLE)),
        )
        _bump_binding_set(cur)
        audit.write(
            cur,
            action="administrator-repaired",
            actor=prepared.invoker,
            subject=str(prepared.target),
            detail=f"disposition#{prepared.disposition_sequence}",
        )
    return "granted"
