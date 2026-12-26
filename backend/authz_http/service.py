"""HTTP semantics of the WP-005 admin fragment, on the accepted store (COORD-20261226-PO-031).

The adapter resolves the caller (session or bearer token) and passes it in with narrow ports only:
the CSRF result and the age of the fresh second factor. This module refuses before any store call
for: no caller (401), a bearer token (403 service-account-not-permitted), CSRF (403), a stale second
factor (403). It maps store refusal classes to statuses. Out-of-scope and unknown object identifiers
get the same 404 body. Nothing here registers a URL or touches the product.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from authz import store

FRESH_SECOND_FACTOR_SECONDS = 15 * 60
NO_STORE = {"Cache-Control": "no-store"}

# Refusals that name a missing identifier, or an object the editor may not see: one answer (F-145
# and PO-031: equal answers for unknown and out-of-scope objects).
_NOT_FOUND = {
    "unknown-service-account",
    "unknown-token",
    "unknown-group",
    "unknown-principal",
    "unknown-role",
    "unknown-binding",
    "no-authority",
    "no-authority-over-holder",
}
_FORBIDDEN = {"permission-denied", "service-account-permission"}


@dataclass(frozen=True)
class Caller:
    user_id: uuid.UUID | None = None
    bearer: str | None = None
    csrf_ok: bool = False
    second_factor_age: float | None = None


@dataclass(frozen=True)
class Request:
    caller: Caller
    body: dict[str, Any] = field(default_factory=dict)
    path: dict[str, str] = field(default_factory=dict)
    if_match: str | None = None


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)


def problem(status: int, code: str) -> Response:
    title = {
        401: "Not authenticated",
        403: "Refused",
        404: "Not found",
        409: "Version changed",
        422: "Refused change",
        428: "Precondition required",
        501: "Not implemented",
    }.get(status, "Error")
    return Response(
        status,
        {"type": "about:blank", "title": title, "status": status, "code": code},
    )


NOT_FOUND = problem(404, "not-found")


def _refusal_response(reason: str) -> Response:
    if reason in _NOT_FOUND:
        return NOT_FOUND
    if reason in _FORBIDDEN:
        return problem(403, reason)
    if reason == "editor-inactive":
        return problem(401, "not-authenticated")
    if reason == "version-changed":
        return problem(409, reason)
    return problem(422, reason)


def _guard(conn: Any, req: Request) -> Response | uuid.UUID:
    """Checks that run before any store call. Returns the editor (a user) or a refusal."""
    caller = req.caller
    if caller.bearer is not None:
        if store.authenticate_token(conn, caller.bearer) is None:
            return problem(401, "not-authenticated")
        return problem(403, "service-account-not-permitted")
    if caller.user_id is None:
        return problem(401, "not-authenticated")
    if not caller.csrf_ok:
        return problem(403, "csrf-failed")
    age = caller.second_factor_age
    if age is None or age > FRESH_SECOND_FACTOR_SECONDS:
        return problem(403, "second-factor-stale")
    return caller.user_id


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _invalid(code: str = "invalid-body") -> Response:
    return problem(422, code)


def _create_role(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    name = req.body.get("name")
    perms = req.body.get("permissions")
    if not isinstance(name, str) or not name or len(name) > 80:
        return _invalid()
    if not isinstance(perms, list) or not perms or not all(isinstance(p, str) for p in perms):
        return _invalid()
    try:
        role = store.create_custom_role(conn, editor=editor, name=name, permissions=perms)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(201, {"id": str(role)})


def _edit_role(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    if req.if_match is None:
        return problem(428, "if-match-required")
    raw = req.if_match.strip().strip('"')
    if not raw.isdecimal():
        return _invalid("invalid-if-match")
    perms = req.body.get("permissions")
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        return _invalid()
    try:
        store.edit_custom_role(
            conn,
            editor=editor,
            role_id=uuid.UUID(req.path["roleId"]),
            permissions=perms,
            expected_version=int(raw),
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(204)


def _grant(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    b = req.body
    groups = b.get("groupIds")
    if groups is not None:
        if not isinstance(groups, list):
            return _invalid()
        groups = [uuid.UUID(str(g)) for g in groups]
    try:
        binding = store.grant_binding(
            conn,
            editor=editor,
            kind=str(b.get("principalKind")),
            principal=uuid.UUID(str(b.get("principalId"))),
            role_id=uuid.UUID(str(b.get("roleId"))),
            groups=groups,
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(201, {"id": str(binding)})


def _revoke_binding(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    try:
        store.revoke_binding(conn, editor=editor, binding_id=uuid.UUID(req.path["bindingId"]))
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(204)


def _group_member(conn: Any, editor: uuid.UUID, req: Request, present: bool) -> Response:
    try:
        store.set_group_member(
            conn,
            editor=editor,
            group=uuid.UUID(req.path["groupId"]),
            domain=uuid.UUID(req.path["domainId"]),
            present=present,
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(204)


def _create_account(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    name = req.body.get("name")
    expires = _parse_time(req.body.get("expiresAt"))
    if not isinstance(name, str) or not name or expires is None:
        return _invalid()
    try:
        sa = store.create_service_account(conn, editor=editor, name=name, expires_at=expires)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(201, {"id": str(sa)})


def _deactivate_account(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    try:
        store.deactivate_service_account(
            conn, editor=editor, service_account=uuid.UUID(req.path["serviceAccountId"])
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(204)


def _issue(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    expires = _parse_time(req.body.get("expiresAt"))
    if expires is None:
        return _invalid()
    try:
        token = store.issue_token(
            conn,
            editor=editor,
            service_account=uuid.UUID(req.path["serviceAccountId"]),
            expires_at=expires,
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    # The prefix is the first 12 characters, as stored. The id is not returned by the store yet.
    return Response(
        201,
        {"token": token, "prefix": token[:12], "expiresAt": expires.isoformat()},
        NO_STORE,
    )


def _list_tokens(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    try:
        rows = store.list_tokens(
            conn, editor=editor, service_account=uuid.UUID(req.path["serviceAccountId"])
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    items = [
        {
            "id": str(r["id"]),
            "prefix": r["prefix"],
            "createdAt": r["created_at"].isoformat(),
            "expiresAt": r["expires_at"].isoformat(),
            "state": r["state"],
        }
        for r in rows
    ]
    return Response(200, {"items": items}, NO_STORE)


def _revoke_token_id(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    try:
        store.revoke_token_by_id(conn, editor=editor, token_id=uuid.UUID(req.path["tokenId"]))
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(204)


def _revoke_token_value(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    token = req.body.get("token")
    if not isinstance(token, str) or not token:
        return _invalid()
    try:
        store.revoke_token(conn, editor=editor, token=token)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(204)


_ADMIN_OPERATIONS: dict[str, Any] = {
    "createCustomRole": _create_role,
    "editCustomRole": _edit_role,
    "grantBinding": _grant,
    "revokeBinding": _revoke_binding,
    "addDomainToGroup": lambda c, e, r: _group_member(c, e, r, True),
    "removeDomainFromGroup": lambda c, e, r: _group_member(c, e, r, False),
    "createServiceAccount": _create_account,
    "deactivateServiceAccount": _deactivate_account,
    "issueToken": _issue,
    "listTokens": _list_tokens,
    "revokeTokenById": _revoke_token_id,
    "revokeTokenByValue": _revoke_token_value,
}

# Declared in the fragment but not yet supported by the accepted store: getRole, listRoles,
# listBindings, listDomainGroups, createDomainGroup, listServiceAccounts.


def handle(conn: Any, operation: str, req: Request) -> Response:
    handler = _ADMIN_OPERATIONS.get(operation)
    if handler is None:
        return problem(501, "not-implemented-in-store")
    checked = _guard(conn, req)
    if isinstance(checked, Response):
        return checked
    return handler(conn, checked, req)  # type: ignore[no-any-return]
