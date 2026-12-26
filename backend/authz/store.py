# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 draft operations on PostgreSQL (psycopg). Synthetic data only; not product code.

Each operation runs as the database role it belongs to (grants in 0002): the application role
for administration and policy reads, the host maintenance role (``authz_migration``) for the
R15 disposition and the administrator repair. Every change takes ``authz.binding_set`` FOR
UPDATE (DEC-089), so changes, membership, tokens, dispositions and the repair serialise.
A refusal writes its audit record and commits that record only; the change is not made.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, NoReturn

from . import registry
from .audit import AuditSink, DraftAuditSink

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
RULE = "R15/1"
TOKEN_PREFIX = "aegis_sa_"  # noqa: S105 (a public prefix, not a secret)
ADMIN_ROLE = "platform_administrator"
MAX_LIFETIME_DAYS = 365
MIN_TOKEN_DAYS = 1


class RefusedError(Exception):
    """A refusal with a reason class (no secret or personal data)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


NAME_MAX = 80


def _name_ok(name: object) -> bool:
    """F-157, F-171: text of 1 to 80 characters, no NUL, and encodable as UTF-8 (a lone surrogate
    cannot be sent to PostgreSQL)."""
    if not isinstance(name, str) or not 1 <= len(name) <= NAME_MAX or "\x00" in name:
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _refuse(reason: str) -> NoReturn:
    raise RefusedError(reason)


# --- setup -------------------------------------------------------------------------------------


def apply_migration(conn: Any, name: str) -> None:
    conn.execute((MIGRATIONS / name).read_text(encoding="utf-8"))


def builtin_role_id(key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, "aegis:" + key)


def seed_registry(conn: Any) -> None:
    """Registry rows and the seven built-in roles (idempotent). Host maintenance step."""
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
                (builtin_role_id(key), key, key),
            )
            for perm in sorted(perms):
                cur.execute(
                    "INSERT INTO authz.role_permission (role_id, permission_key)"
                    " VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (builtin_role_id(key), perm),
                )


# --- policy ------------------------------------------------------------------------------------


# List, search and aggregate form of object_visible (one scope evaluation per query).
# Parameters: principal kind, principal id, permission, then the query's own parameters.
LIST_VISIBLE_SQL = """
WITH s AS MATERIALIZED (SELECT * FROM authz.visibility_scope(%s, %s, %s)),
dom AS MATERIALIZED (SELECT unnest(domains) AS domain_id FROM s)
SELECT o.id FROM authz.test_object o CROSS JOIN s
WHERE s.principal_ok
  AND NOT EXISTS (
      SELECT 1 FROM unnest(o.anchors) a
      WHERE a IS NULL OR (NOT s.all_objects AND a NOT IN (SELECT domain_id FROM dom)))
  AND (s.all_objects OR cardinality(o.anchors) > 0)
"""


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


# --- shared checks -----------------------------------------------------------------------------


def _lock_binding_set(cur: Any) -> int:
    cur.execute("SELECT version FROM authz.binding_set WHERE id = 1 FOR UPDATE")
    return int(cur.fetchone()[0])


def _bump_binding_set(cur: Any) -> None:
    cur.execute("UPDATE authz.binding_set SET version = version + 1 WHERE id = 1")


def _editor_refusal(cur: Any, editor: uuid.UUID) -> str | None:
    """R2: an inactive, restricted or unknown editor changes nothing."""
    cur.execute("SELECT authz.principal_active('user', %s)", (editor,))
    return None if cur.fetchone()[0] else "editor-inactive"


def _org_holds(cur: Any, editor: uuid.UUID, perm: str) -> bool:
    cur.execute("SELECT authz.org_grant('user', %s, %s)", (editor, perm))
    return bool(cur.fetchone()[0])


def _principal_exists(cur: Any, kind: str, principal: uuid.UUID) -> bool:
    if kind == "user":
        cur.execute("SELECT 1 FROM authz.principal_user WHERE id = %s", (principal,))
    else:
        cur.execute("SELECT 1 FROM authz.service_account WHERE id = %s", (principal,))
    return cur.fetchone() is not None


def _role_permissions(cur: Any, role_id: uuid.UUID) -> list[tuple[str, str, bool]] | None:
    cur.execute("SELECT id FROM authz.role WHERE id = %s", (role_id,))
    if cur.fetchone() is None:
        return None
    cur.execute(
        "SELECT p.key, p.scope, p.service_allowed FROM authz.role_permission rp"
        " JOIN authz.permission p ON p.key = rp.permission_key WHERE rp.role_id = %s"
        " ORDER BY p.key",
        (role_id,),
    )
    return [(k, s, a) for k, s, a in cur.fetchall()]


def _editor_has_authority(
    cur: Any, editor: uuid.UUID, perm: str, groups: list[uuid.UUID] | None
) -> bool:
    """R11: authority is the editor's own bindings. Organisation scope covers everything; a
    group scope needs the editor's own group bindings granting ``perm`` on every named group.
    Current membership of a group never gives authority."""
    if _org_holds(cur, editor, perm):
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
    return set(groups) <= {row[0] for row in cur.fetchall()}


def _groups_exist(cur: Any, groups: list[uuid.UUID]) -> bool:
    cur.execute("SELECT count(*) FROM authz.domain_group WHERE id = ANY(%s)", (groups,))
    return int(cur.fetchone()[0]) == len(set(groups))


def _binding_groups(cur: Any, binding_id: uuid.UUID) -> list[uuid.UUID]:
    cur.execute("SELECT group_id FROM authz.binding_group WHERE binding_id = %s", (binding_id,))
    return [row[0] for row in cur.fetchall()]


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


# --- bindings ----------------------------------------------------------------------------------


def _org_grant_exists(cur: Any, kind: str, principal: uuid.UUID, role_id: uuid.UUID) -> bool:
    """F-145: a second active organisation grant of the same role is refused, not a raw
    UniqueViolation. The binding_set lock makes this check and the insert one step."""
    cur.execute(
        "SELECT 1 FROM authz.binding WHERE principal_kind = %s AND principal_id = %s"
        " AND role_id = %s AND scope_kind = 'organisation' AND revoked_at IS NULL",
        (kind, principal, role_id),
    )
    return cur.fetchone() is not None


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
    """``groups=None`` is the organisation scope. An empty list is refused: the scope must be
    explicit (F-121). R4, R10 and R11 apply to every grant."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    binding_id: uuid.UUID | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        perms = _role_permissions(cur, role_id) if refusal is None else None
        if refusal is None and groups is not None and not groups:
            refusal = "empty-group-set"
        elif refusal is None and kind not in ("user", "service_account"):
            refusal = "unknown-principal-kind"
        elif refusal is None and not _principal_exists(cur, kind, principal):
            refusal = "unknown-principal"
        elif refusal is None and groups and len(set(groups)) != len(groups):
            refusal = "duplicate-group"
        elif refusal is None and groups and not _groups_exist(cur, groups):
            refusal = "unknown-group"
        elif refusal is None and perms is None:
            refusal = "unknown-role"
        elif refusal is None and not perms:
            refusal = "empty-role"
        elif (
            refusal is None and groups is None and _org_grant_exists(cur, kind, principal, role_id)
        ):
            refusal = "already-bound"
        elif refusal is None and perms is not None:
            refusal = _grant_refusal(cur, editor, kind, perms, groups)
        if refusal is not None:
            audit.write(
                cur,
                action="binding-added",
                outcome="refused",
                actor=str(editor),
                subject=str(principal),
                detail=refusal,
            )
        else:
            binding_id = uuid.uuid4()
            cur.execute(
                "INSERT INTO authz.binding (id, principal_kind, principal_id, role_id, scope_kind)"
                " VALUES (%s, %s, %s, %s, %s)",
                (
                    binding_id,
                    kind,
                    principal,
                    role_id,
                    "organisation" if groups is None else "groups",
                ),
            )
            for group in groups or []:
                cur.execute(
                    "INSERT INTO authz.binding_group (binding_id, group_id) VALUES (%s, %s)",
                    (binding_id, group),
                )
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="binding-added",
                actor=str(editor),
                subject=str(binding_id),
                detail="organisation" if groups is None else "groups",
            )
    if refusal is not None:
        _refuse(refusal)
    if binding_id is None:
        raise RuntimeError("binding id missing after a granted change")
    return binding_id


def _grant_refusal(
    cur: Any,
    editor: uuid.UUID,
    kind: str,
    perms: list[tuple[str, str, bool]],
    groups: list[uuid.UUID] | None,
) -> str | None:
    for key, scope, service_allowed in perms:
        if scope == "global" and groups is not None:
            return "global-needs-organisation"
        if kind == "service_account" and not service_allowed:
            return "service-account-permission"
        if not _editor_has_authority(cur, editor, key, groups):
            return "no-authority"
    return None


def revoke_binding(
    conn: Any, *, editor: uuid.UUID, binding_id: uuid.UUID, audit: AuditSink | None = None
) -> None:
    """R2 and R11 for the removal, and H7: the last usable organisation administrator stays."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        row = None
        if refusal is None:
            cur.execute(
                "SELECT b.principal_id, b.scope_kind, b.role_id, r.builtin_key"
                " FROM authz.binding b JOIN authz.role r ON r.id = b.role_id"
                " WHERE b.id = %s AND b.revoked_at IS NULL",
                (binding_id,),
            )
            row = cur.fetchone()
            if row is None:
                refusal = "unknown-binding"
        if refusal is None and row is not None:
            principal, scope, role_id, builtin = row
            groups = None if scope == "organisation" else _binding_groups(cur, binding_id)
            perms = _role_permissions(cur, role_id) or []
            if any(not _editor_has_authority(cur, editor, k, groups) for k, _s, _a in perms):
                refusal = "no-authority"
            elif (
                builtin == ADMIN_ROLE
                and scope == "organisation"
                and usable_admin_count(cur, exclude=principal) == 0
            ):
                refusal = "last-administrator"
        if refusal is not None:
            audit.write(
                cur,
                action="binding-removed",
                outcome="refused",
                actor=str(editor),
                subject=str(binding_id),
                detail=refusal,
            )
        else:
            cur.execute("UPDATE authz.binding SET revoked_at = now() WHERE id = %s", (binding_id,))
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="binding-removed",
                actor=str(editor),
                subject=str(binding_id),
                detail="ordinary",
            )
    if refusal is not None:
        _refuse(refusal)


# --- custom roles (R12) and group membership (R11) ---------------------------------------------


def create_custom_role(
    conn: Any,
    *,
    editor: uuid.UUID,
    name: str,
    permissions: list[str],
    audit: AuditSink | None = None,
) -> uuid.UUID:
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    role_id = uuid.uuid4()
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor) or _roles_refusal(cur, editor, permissions)
        if refusal is None and not _name_ok(name):
            refusal = "name-invalid"
        if refusal is None:
            cur.execute("SELECT 1 FROM authz.role WHERE name = %s", (name,))
            if cur.fetchone() is not None:
                refusal = "duplicate-role-name"
        if refusal is None:
            cur.execute("INSERT INTO authz.role (id, name) VALUES (%s, %s)", (role_id, name))
            for perm in sorted(set(permissions)):
                cur.execute(
                    "INSERT INTO authz.role_permission (role_id, permission_key) VALUES (%s, %s)",
                    (role_id, perm),
                )
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="role-created",
                actor=str(editor),
                subject=str(role_id),
                detail="custom",
            )
        else:
            audit.write(
                cur,
                action="role-created",
                outcome="refused",
                actor=str(editor),
                subject=name,
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)
    return role_id


def _roles_refusal(
    cur: Any,
    editor: uuid.UUID,
    permissions: list[str],
    only: set[str] | None = None,
    *,
    allow_empty: bool = False,
) -> str | None:
    """roles.manage at organisation scope, known permissions, and organisation authority for
    each permission checked. ``only`` limits the authority check (narrowing needs none)."""
    if not _org_holds(cur, editor, "roles.manage"):
        return "permission-denied"
    if (not permissions and not allow_empty) or any(p not in registry.ALL for p in permissions):
        return "unknown-permission"
    checked = set(permissions) if only is None else only
    for perm in sorted(checked):
        if not _org_holds(cur, editor, perm):
            return "no-authority"
    return None


def edit_custom_role(
    conn: Any,
    *,
    editor: uuid.UUID,
    role_id: uuid.UUID,
    permissions: list[str],
    audit: AuditSink | None = None,
    expected_version: int | None = None,
) -> None:
    """R12: added permissions need the editor's organisation authority; every existing binding
    of the role is revalidated in the same transaction. Any failure changes nothing.
    ``expected_version`` is the precondition of the API (If-Match): a different version refuses."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None:
            cur.execute("SELECT builtin_key, version FROM authz.role WHERE id = %s", (role_id,))
            row = cur.fetchone()
            if row is None:
                refusal = "unknown-role"
            elif row[0] is not None:
                refusal = "builtin-immutable"
            elif expected_version is not None and row[1] != expected_version:
                refusal = "version-changed"
        new = set(permissions)
        if refusal is None:
            cur.execute(
                "SELECT permission_key FROM authz.role_permission WHERE role_id = %s", (role_id,)
            )
            old = {r[0] for r in cur.fetchall()}
            # R12: narrowing needs roles.manage only; only added permissions need authority.
            # VAL-17: narrowing to no permission is accepted; the role then grants nothing.
            refusal = _roles_refusal(cur, editor, permissions, only=new - old, allow_empty=True)
        if refusal is None:
            refusal = _revalidate_role_bindings(cur, role_id, new)
        if refusal is not None:
            audit.write(
                cur,
                action="role-changed",
                outcome="refused",
                actor=str(editor),
                subject=str(role_id),
                detail=refusal,
            )
        else:
            cur.execute("DELETE FROM authz.role_permission WHERE role_id = %s", (role_id,))
            for perm in sorted(new):
                cur.execute(
                    "INSERT INTO authz.role_permission (role_id, permission_key) VALUES (%s, %s)",
                    (role_id, perm),
                )
            cur.execute("UPDATE authz.role SET version = version + 1 WHERE id = %s", (role_id,))
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="role-changed",
                actor=str(editor),
                subject=str(role_id),
                detail="revalidated",
            )
    if refusal is not None:
        _refuse(refusal)


def _revalidate_role_bindings(cur: Any, role_id: uuid.UUID, new: set[str]) -> str | None:
    cur.execute(
        "SELECT b.id, b.principal_kind, b.scope_kind FROM authz.binding b"
        " WHERE b.role_id = %s AND b.revoked_at IS NULL",
        (role_id,),
    )
    for binding_id, kind, scope in cur.fetchall():
        groups = None if scope == "organisation" else _binding_groups(cur, binding_id)
        for perm in sorted(new):
            cur.execute(
                "SELECT scope, service_allowed FROM authz.permission WHERE key = %s", (perm,)
            )
            p_scope, p_service = cur.fetchone()
            if p_scope == "global" and groups is not None:
                return "global-needs-organisation"
            if kind == "service_account" and not p_service:
                return "service-account-permission"
    return None


def set_group_member(
    conn: Any,
    *,
    editor: uuid.UUID,
    group: uuid.UUID,
    domain: uuid.UUID,
    present: bool,
    audit: AuditSink | None = None,
) -> None:
    """Membership changes need domains.manage authority over that group (R11), and for an
    addition also over every group that already holds the domain, or organisation scope.
    The change applies to the next request."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None:
            cur.execute("SELECT 1 FROM authz.domain_group WHERE id = %s", (group,))
            if cur.fetchone() is None:
                refusal = "unknown-group"
            elif not _editor_has_authority(cur, editor, "domains.manage", [group]):
                refusal = "no-authority"
            elif present and not _org_holds(cur, editor, "domains.manage"):
                # Design 3.3 (VAL-09, VAL-10, VAL-23): a domain already held by another group
                # can be added only with authority over every such group.
                cur.execute(
                    "SELECT group_id FROM authz.domain_group_member"
                    " WHERE domain_id = %s AND group_id <> %s",
                    (domain, group),
                )
                holders = [row[0] for row in cur.fetchall()]
                # An ungrouped domain needs organisation scope; a held one needs authority over
                # at least one holding group (design 3.3, PO-023).
                if not holders or not any(
                    _editor_has_authority(cur, editor, "domains.manage", [h]) for h in holders
                ):
                    refusal = "no-authority-over-holder"
        if refusal is None:
            if present:
                cur.execute(
                    "INSERT INTO authz.domain_group_member (group_id, domain_id)"
                    " VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (group, domain),
                )
            else:
                cur.execute(
                    "DELETE FROM authz.domain_group_member WHERE group_id = %s AND domain_id = %s",
                    (group, domain),
                )
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="group-membership-changed",
                actor=str(editor),
                subject=str(group),
                detail="added" if present else "removed",
            )
        else:
            audit.write(
                cur,
                action="group-membership-changed",
                outcome="refused",
                actor=str(editor),
                subject=str(group),
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)


# --- service accounts and tokens (R14, digest only) --------------------------------------------


def create_service_account(
    conn: Any, *, editor: uuid.UUID, name: str, expires_at: datetime
) -> uuid.UUID:
    refusal: str | None = None
    sa_id = uuid.uuid4()
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None and not _org_holds(cur, editor, "service_accounts.manage"):
            refusal = "permission-denied"
        if refusal is None and not _name_ok(name):
            refusal = "name-invalid"
        if refusal is None:
            cur.execute("SELECT 1 FROM authz.service_account WHERE name = %s", (name,))
            if cur.fetchone() is not None:
                refusal = "duplicate-service-account-name"
        if refusal is None:
            cur.execute(
                "SELECT now(), %s::timestamptz - now() <= interval '365 days'"
                " AND %s::timestamptz > now()",
                (expires_at, expires_at),
            )
            _, in_range = cur.fetchone()
            if not in_range:
                refusal = "lifetime-out-of-range"
        if refusal is None:
            cur.execute(
                "INSERT INTO authz.service_account (id, name, issuer_id, expires_at)"
                " VALUES (%s, %s, %s, %s)",
                (sa_id, name, editor, expires_at),
            )
            DraftAuditSink().write(
                cur,
                action="service-account-created",
                actor=str(editor),
                subject=str(sa_id),
                detail="created",
            )
        else:
            DraftAuditSink().write(
                cur,
                action="service-account-created",
                outcome="refused",
                actor=str(editor),
                subject=name,
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)
    return sa_id


def deactivate_service_account(
    conn: Any, *, editor: uuid.UUID, service_account: uuid.UUID, audit: AuditSink | None = None
) -> None:
    """Organisation service_accounts.manage. Its tokens stop authenticating at the next request."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None and not _org_holds(cur, editor, "service_accounts.manage"):
            refusal = "permission-denied"
        if refusal is None:
            cur.execute(
                "UPDATE authz.service_account SET is_active = false"
                " WHERE id = %s AND is_active RETURNING id",
                (service_account,),
            )
            if cur.fetchone() is None:
                refusal = "unknown-service-account"
        if refusal is None:
            _bump_binding_set(cur)
            audit.write(
                cur,
                action="service-account-deactivated",
                actor=str(editor),
                subject=str(service_account),
                detail="ordinary",
            )
        else:
            audit.write(
                cur,
                action="service-account-deactivated",
                outcome="refused",
                actor=str(editor),
                subject=str(service_account),
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)


def issue_token_record(
    conn: Any, *, editor: uuid.UUID, service_account: uuid.UUID, expires_at: datetime
) -> tuple[uuid.UUID, str]:
    """Issues a token and returns its ID and the plaintext value (shown once)."""
    """R14: an organisation holder of service_accounts.manage who holds, with its own bindings,
    every permission of every binding of the account; lifetime 1 to 365 days and within the
    account's remaining life. Returns the plaintext once; stores only the digest."""
    refusal: str | None = None
    token_id = uuid.uuid4()
    token = ""
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None and not _org_holds(cur, editor, "service_accounts.manage"):
            refusal = "permission-denied"
        sa_row = None
        if refusal is None:
            cur.execute(
                "SELECT expires_at FROM authz.service_account"
                " WHERE id = %s AND is_active AND expires_at > now()",
                (service_account,),
            )
            sa_row = cur.fetchone()
            if sa_row is None:
                refusal = "unknown-service-account"
        if refusal is None:
            refusal = _token_authority(cur, editor, service_account)
        if refusal is None and sa_row is not None:
            cur.execute("SELECT %s::timestamptz - now()", (expires_at,))
            life = cur.fetchone()[0]
            day = 86400
            if not (MIN_TOKEN_DAYS * day <= life.total_seconds() <= MAX_LIFETIME_DAYS * day):
                refusal = "lifetime-out-of-range"
            elif expires_at > sa_row[0]:
                refusal = "lifetime-exceeds-account"
        if refusal is None:
            token = TOKEN_PREFIX + secrets.token_urlsafe(32)
            cur.execute(
                "INSERT INTO authz.service_account_token"
                " (id, service_account_id, token_digest, prefix, expires_at)"
                " VALUES (%s, %s, %s, %s, %s)",
                (token_id, service_account, digest_of(token), token[:12], expires_at),
            )
            DraftAuditSink().write(
                cur,
                action="token-issued",
                actor=str(editor),
                subject=str(service_account),
                detail="prefix-only",
            )
        else:
            DraftAuditSink().write(
                cur,
                action="token-issued",
                outcome="refused",
                actor=str(editor),
                subject=str(service_account),
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)
    return token_id, token


def issue_token(
    conn: Any, *, editor: uuid.UUID, service_account: uuid.UUID, expires_at: datetime
) -> str:
    return issue_token_record(
        conn, editor=editor, service_account=service_account, expires_at=expires_at
    )[1]


def _token_authority(cur: Any, editor: uuid.UUID, service_account: uuid.UUID) -> str | None:
    cur.execute(
        "SELECT b.id, r.id FROM authz.binding b JOIN authz.role r ON r.id = b.role_id"
        " WHERE b.principal_kind = 'service_account' AND b.principal_id = %s"
        " AND b.revoked_at IS NULL",
        (service_account,),
    )
    for binding_id, role_id in cur.fetchall():
        groups = _binding_groups_or_none(cur, binding_id)
        for key, _s, _a in _role_permissions(cur, role_id) or []:
            if not _editor_has_authority(cur, editor, key, groups):
                return "editor-lacks-authority"
    return None


def _binding_groups_or_none(cur: Any, binding_id: uuid.UUID) -> list[uuid.UUID] | None:
    cur.execute("SELECT scope_kind FROM authz.binding WHERE id = %s", (binding_id,))
    if cur.fetchone()[0] == "organisation":
        return None
    return _binding_groups(cur, binding_id)


def digest_of(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def authenticate_token(conn: Any, token: str) -> uuid.UUID | None:
    """No cache: revocation and expiry apply to the next request. Any input yields a result;
    a non-ASCII bearer (including a lone surrogate) is never a token we issued."""
    if not token.isascii():
        return None
    row = conn.execute(
        "SELECT t.service_account_id FROM authz.service_account_token t"
        " JOIN authz.service_account s ON s.id = t.service_account_id"
        " WHERE t.token_digest = %s AND t.revoked_at IS NULL AND t.expires_at > now()"
        " AND s.is_active AND s.expires_at > now()",
        (digest_of(token),),
    ).fetchone()
    return row[0] if row else None


def revoke_token(conn: Any, *, editor: uuid.UUID, token: str) -> None:
    refusal: str | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None and not _org_holds(cur, editor, "service_accounts.manage"):
            refusal = "permission-denied"
        sa = None
        if refusal is None:
            cur.execute(
                "UPDATE authz.service_account_token SET revoked_at = now()"
                " WHERE token_digest = %s AND revoked_at IS NULL RETURNING service_account_id",
                (digest_of(token),),
            )
            sa = cur.fetchone()
            if sa is None:
                refusal = "unknown-token"
        if refusal is None:
            DraftAuditSink().write(
                cur,
                action="token-revoked",
                actor=str(editor),
                subject=str(sa[0]) if sa is not None else "",
                detail="prefix-only",
            )
        else:
            DraftAuditSink().write(
                cur,
                action="token-revoked",
                outcome="refused",
                actor=str(editor),
                subject="",
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)


def list_tokens(
    conn: Any, *, editor: uuid.UUID, service_account: uuid.UUID, audit: AuditSink | None = None
) -> list[dict[str, Any]]:
    """F-139: a token's ID, prefix, creation, expiry and state (active, revoked or expired). Never
    the value or the digest. Needs organisation service_accounts.manage; the read is audited."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    rows: list[dict[str, Any]] = []
    with conn.transaction(), conn.cursor() as cur:
        refusal = _editor_refusal(cur, editor)
        if refusal is None and not _org_holds(cur, editor, "service_accounts.manage"):
            refusal = "permission-denied"
        if refusal is None:
            cur.execute("SELECT 1 FROM authz.service_account WHERE id = %s", (service_account,))
            if cur.fetchone() is None:
                refusal = "unknown-service-account"
        if refusal is None:
            cur.execute(
                "SELECT id, prefix, created_at, expires_at, revoked_at, expires_at <= now()"
                " FROM authz.service_account_token WHERE service_account_id = %s"
                " ORDER BY created_at, id",
                (service_account,),
            )
            for tid, prefix, created, expires, revoked, expired in cur.fetchall():
                state = "revoked" if revoked is not None else ("expired" if expired else "active")
                rows.append(
                    {
                        "id": tid,
                        "prefix": prefix,
                        "created_at": created,
                        "expires_at": expires,
                        "state": state,
                    }
                )
        else:
            audit.write(
                cur,
                action="access-refused",
                outcome="refused",
                actor=str(editor),
                subject=str(service_account),
                detail=refusal,
            )
    if refusal is not None:
        _refuse(refusal)
    return rows


def revoke_token_by_id(
    conn: Any, *, editor: uuid.UUID, token_id: uuid.UUID, audit: AuditSink | None = None
) -> None:
    """F-139: revoke by ID, for an administrator who no longer has the value. Same authority as
    revocation by value; takes effect at the next request. A revoked token stays revoked."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    with conn.transaction(), conn.cursor() as cur:
        _lock_binding_set(cur)
        refusal = _editor_refusal(cur, editor)
        if refusal is None and not _org_holds(cur, editor, "service_accounts.manage"):
            refusal = "permission-denied"
        sa = None
        if refusal is None:
            cur.execute(
                "UPDATE authz.service_account_token SET revoked_at = now()"
                " WHERE id = %s AND revoked_at IS NULL RETURNING service_account_id, prefix",
                (token_id,),
            )
            sa = cur.fetchone()
            if sa is None:
                refusal = "unknown-token"
        if refusal is None and sa is not None:
            audit.write(
                cur,
                action="token-revoked",
                actor=str(editor),
                subject=str(sa[0]),
                detail=f"by-id {sa[1]}",
            )
        else:
            audit.write(
                cur,
                action="token-revoked",
                outcome="refused",
                actor=str(editor),
                subject=str(token_id),
                detail=refusal or "refused",
            )
    if refusal is not None:
        _refuse(refusal)


# --- R15 evidence rule and disposition row (DEC-030/032, DEC-085) ------------------------------


@dataclass(frozen=True)
class Evaluation:
    condition: str
    evidence_event: int | None


def evaluate_r15(rows: list[dict[str, Any]]) -> Evaluation:
    """E1-E5 and E7 of WP-005 design 8.1 over the r15_evidence projection."""
    evidence = [
        r for r in rows if r["action"] == "enrolment-completed" and r["outcome"] == "success"
    ]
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
    peers = {
        r["actor_id"] for r in rows if r["account_created_at"] == event["enrolment_completed_at"]
    }
    if len(peers) > 1:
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
    """D1: host maintenance role only (grants). Appends one row. Binds nobody."""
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
    """(sequence, condition), or a refusal reason (D2-D4)."""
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
    """Checks without a grant. A refusal is audited, committed and raised."""
    audit = DraftAuditSink()
    refusal: str | None = None
    prepared: PreparedRepair | None = None
    with conn.transaction(), conn.cursor() as cur:
        refusal = _repair_preflight(cur, username=username, typed=typed, installation=installation)
        if refusal is None:
            cur.execute("SELECT version FROM authz.binding_set WHERE id = 1")
            version = int(cur.fetchone()[0])
            cur.execute("SELECT id FROM authz.principal_user WHERE username = %s", (username,))
            target = cur.fetchone()[0]
            gov = governing_disposition(cur, installation)
            if isinstance(gov, str):
                refusal = gov
            else:
                prepared = PreparedRepair(target, username, installation, version, gov[0], invoker)
        if refusal is not None:
            audit.write(
                cur,
                action="administrator-repaired",
                outcome="refused",
                actor=invoker,
                subject="",
                detail=refusal,
            )
    if prepared is None:
        _refuse(refusal or "refused")
    return prepared


def _repair_preflight(cur: Any, *, username: str, typed: str, installation: str) -> str | None:
    if typed.strip() != installation:
        return "not-confirmed"
    if bound_admin_count(cur) > 0:
        return "administrator-exists" if usable_admin_count(cur) else "restricted-administrator"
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
    A refusal commits its audit record only; bindings and the version do not change."""
    audit = DraftAuditSink()
    with conn.transaction(), conn.cursor() as cur:
        version = _lock_binding_set(cur)
        reason: str | None = None
        if version != prepared.binding_version:
            reason = "concurrent-change"
        if reason is None and bound_admin_count(cur) > 0:
            reason = (
                "administrator-exists" if usable_admin_count(cur) else "restricted-administrator"
            )
        if reason is None:
            cur.execute(
                "SELECT id, is_active, needs_reenrolment FROM authz.principal_user"
                " WHERE username = %s",
                (prepared.username,),
            )
            current = cur.fetchone()
            if current is None:
                reason = "unknown-account"
            elif current[0] != prepared.target:
                reason = "target-changed"
            elif not current[1]:
                reason = "target-inactive"
            elif current[2]:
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
                action="administrator-repaired",
                outcome="refused",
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
