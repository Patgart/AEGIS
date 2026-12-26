"""Read operations and domain-group creation of the WP-005 fragment (PO-040).

Reads take the organisation permission named in the fragment and never the caller's word for scope:
the visibility of a group is computed in SQL from the caller's covered domains. Lists are bounded
keyset pages (at most 100 rows, ordered by a unique key). Reads are not audited (fragment x-audit:
none); the creation of a group is audited like the other administrative changes.
"""

from __future__ import annotations

import uuid
from typing import Any

from authz import store
from authz.audit import AuditSink, DraftAuditSink

PAGE_MAX = 100
PAGE_DEFAULT = 50


def _page(limit: int | None) -> int:
    if limit is None:
        return PAGE_DEFAULT
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= PAGE_MAX:
        store._refuse("invalid-limit")
    return limit


def _org_reader(cur: Any, editor: uuid.UUID, perm: str) -> None:
    refusal = store._editor_refusal(cur, editor)
    if refusal is None and not store._org_holds(cur, editor, perm):
        refusal = "permission-denied"
    if refusal is not None:
        store._refuse(refusal)


def list_roles(
    conn: Any, *, editor: uuid.UUID, after: str | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    size = _page(limit)
    with conn.transaction(), conn.cursor() as cur:
        _org_reader(cur, editor, "roles.manage")
        cur.execute(
            "SELECT r.id, r.name, r.builtin_key IS NOT NULL, r.version,"
            " COALESCE(array_agg(rp.permission_key ORDER BY rp.permission_key)"
            " FILTER (WHERE rp.permission_key IS NOT NULL), '{}')"
            " FROM authz.role r LEFT JOIN authz.role_permission rp ON rp.role_id = r.id"
            " WHERE %s::text IS NULL OR r.name > %s"
            " GROUP BY r.id ORDER BY r.name LIMIT %s",
            (after, after, size),
        )
        return [
            {"id": i, "name": n, "builtin": b, "version": v, "permissions": list(p)}
            for i, n, b, v, p in cur.fetchall()
        ]


def get_role(conn: Any, *, editor: uuid.UUID, role_id: uuid.UUID) -> dict[str, Any]:
    with conn.transaction(), conn.cursor() as cur:
        _org_reader(cur, editor, "roles.manage")
        cur.execute(
            "SELECT r.name, r.builtin_key IS NOT NULL, r.version,"
            " COALESCE(array_agg(rp.permission_key ORDER BY rp.permission_key)"
            " FILTER (WHERE rp.permission_key IS NOT NULL), '{}')"
            " FROM authz.role r LEFT JOIN authz.role_permission rp ON rp.role_id = r.id"
            " WHERE r.id = %s GROUP BY r.id",
            (role_id,),
        )
        row = cur.fetchone()
    if row is None:
        store._refuse("unknown-role")
    name, builtin, version, perms = row
    return {
        "id": role_id,
        "name": name,
        "builtin": builtin,
        "version": version,
        "permissions": list(perms),
    }


def list_bindings(
    conn: Any,
    *,
    editor: uuid.UUID,
    principal_kind: str,
    principal_id: uuid.UUID,
    after: uuid.UUID | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    size = _page(limit)
    if principal_kind not in ("user", "service_account"):
        store._refuse("unknown-principal-kind")
    with conn.transaction(), conn.cursor() as cur:
        _org_reader(cur, editor, "roles.manage")
        cur.execute(
            "SELECT b.id, b.role_id, b.scope_kind, b.revoked_at IS NOT NULL,"
            " COALESCE(array_agg(bg.group_id ORDER BY bg.group_id)"
            " FILTER (WHERE bg.group_id IS NOT NULL), '{}')"
            " FROM authz.binding b LEFT JOIN authz.binding_group bg ON bg.binding_id = b.id"
            " WHERE b.principal_kind = %s AND b.principal_id = %s"
            " AND (%s::uuid IS NULL OR b.id > %s)"
            " GROUP BY b.id ORDER BY b.id LIMIT %s",
            (principal_kind, principal_id, after, after, size),
        )
        return [
            {
                "id": i,
                "principalKind": principal_kind,
                "principalId": principal_id,
                "roleId": r,
                "scope": scope,
                "revoked": rev,
                "groups": list(g),
            }
            for i, r, scope, rev, g in cur.fetchall()
        ]


def list_domain_groups(
    conn: Any, *, editor: uuid.UUID, after: str | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    """Organisation domains.view sees every group. Otherwise a group is visible when one of its
    member domains is covered for the caller (SQL, through authz.covered_domains)."""
    size = _page(limit)
    with conn.transaction(), conn.cursor() as cur:
        refusal = store._editor_refusal(cur, editor)
        if refusal is not None:
            store._refuse(refusal)
        org = store._org_holds(cur, editor, "domains.view")
        cur.execute("SELECT authz.covered_domains('user', %s, 'domains.view')", (editor,))
        covered = [row[0] for row in cur.fetchall()]
        if not org and not covered:
            return []
        # domainCount counts only the member domains the caller may see (F-171).
        cur.execute(
            "SELECT g.id, g.name,"
            " count(m.domain_id) FILTER (WHERE %s OR m.domain_id = ANY(%s::uuid[]))"
            " FROM authz.domain_group g"
            " LEFT JOIN authz.domain_group_member m ON m.group_id = g.id"
            " WHERE (%s OR EXISTS (SELECT 1 FROM authz.domain_group_member x"
            "   WHERE x.group_id = g.id AND x.domain_id = ANY(%s::uuid[])))"
            " AND (%s::text IS NULL OR g.name > %s)"
            " GROUP BY g.id ORDER BY g.name LIMIT %s",
            (org, covered, org, covered, after, after, size),
        )
        return [{"id": i, "name": n, "domainCount": c} for i, n, c in cur.fetchall()]


def create_domain_group(
    conn: Any, *, editor: uuid.UUID, name: str, audit: AuditSink | None = None
) -> uuid.UUID:
    """Organisation domains.manage only (VAL-25): a group-scoped manager is refused."""
    audit = audit or DraftAuditSink()
    refusal: str | None = None
    group_id = uuid.uuid4()
    with conn.transaction(), conn.cursor() as cur:
        store._lock_binding_set(cur)
        refusal = store._editor_refusal(cur, editor)
        if refusal is None and not store._org_holds(cur, editor, "domains.manage"):
            refusal = "permission-denied"
        if refusal is None and not store._name_ok(name):
            refusal = "name-invalid"
        if refusal is None:
            cur.execute("SELECT 1 FROM authz.domain_group WHERE name = %s", (name,))
            if cur.fetchone() is not None:
                refusal = "duplicate-group-name"
        if refusal is None:
            cur.execute(
                "INSERT INTO authz.domain_group (id, name) VALUES (%s, %s)", (group_id, name)
            )
            audit.write(
                cur,
                action="domain-group-created",
                actor=str(editor),
                subject=str(group_id),
                detail="created",
            )
        else:
            audit.write(
                cur,
                action="domain-group-created",
                outcome="refused",
                actor=str(editor),
                subject=name if isinstance(name, str) else "",
                detail=refusal,
            )
    if refusal is not None:
        store._refuse(refusal)
    return group_id


def list_service_accounts(
    conn: Any, *, editor: uuid.UUID, after: str | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    size = _page(limit)
    with conn.transaction(), conn.cursor() as cur:
        _org_reader(cur, editor, "service_accounts.manage")
        cur.execute(
            "SELECT id, name, expires_at, is_active FROM authz.service_account"
            " WHERE %s::text IS NULL OR name > %s ORDER BY name LIMIT %s",
            (after, after, size),
        )
        return [{"id": i, "name": n, "expiresAt": e, "active": a} for i, n, e, a in cur.fetchall()]
