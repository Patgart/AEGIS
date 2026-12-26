"""HTTP semantics of the WP-005 admin fragment (0.2.0-draft), on the accepted store (PO-040).

The adapter resolves the caller and passes it in with narrow ports only (the CSRF result and the
age of the fresh second factor). Every operation is listed once in OPERATIONS with its method and
whether it changes state. Each request passes the same checks in the same order, before any store
call: authentication, then for a bearer token 403 (service accounts never reach administration),
then for a state change CSRF and a fresh second factor. Refusals before the store and unknown
operations are audited (authz.http.refused) and never carry a token value. Nothing here registers
a URL.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from authz import reads, store
from authz.audit import AuditSink, DraftAuditSink

FRESH_SECOND_FACTOR_SECONDS = 15 * 60
NO_STORE = {"Cache-Control": "no-store"}
VERSION_MAX = 2**31 - 1

# Refusals that name a missing identifier, or an object the editor may not see: one answer.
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
    query: dict[str, str] = field(default_factory=dict)
    if_match: str | None = None


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)
    audited: bool = False  # True when the store has already written the refusal (writes only)


_TITLES = {
    401: "Not authenticated",
    403: "Refused",
    404: "Not found",
    409: "Version changed",
    422: "Refused change",
    428: "Precondition required",
    501: "Not implemented",
}


def problem(status: int, code: str) -> Response:
    return Response(
        status,
        {
            "type": "about:blank",
            "title": _TITLES.get(status, "Error"),
            "status": status,
            "code": code,
        },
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


def _write_refusal(reason: str) -> Response:
    """A refusal of a change: the store has audited it under the change's action (DEC-096)."""
    return replace(_refusal_response(reason), audited=True)


def fresh_second_factor(age: float | None) -> bool:
    """F-158: a missing, NaN, infinite or negative age is not fresh."""
    return age is not None and math.isfinite(age) and 0 <= age <= FRESH_SECOND_FACTOR_SECONDS


def _authenticate(conn: Any, req: Request) -> Response | uuid.UUID:
    caller = req.caller
    if caller.bearer is not None:
        if store.authenticate_token(conn, caller.bearer) is None:
            return problem(401, "not-authenticated")
        return problem(403, "service-account-not-permitted")
    if caller.user_id is None:
        return problem(401, "not-authenticated")
    return caller.user_id


def _guard(conn: Any, req: Request, write: bool) -> Response | uuid.UUID:
    editor = _authenticate(conn, req)
    if isinstance(editor, Response) or not write:
        return editor
    if not req.caller.csrf_ok:
        return problem(403, "csrf-failed")
    if not fresh_second_factor(req.caller.second_factor_age):
        return problem(403, "second-factor-stale")
    return editor


# --- edge validation (F-157): every field is checked once, here ----------------------------------


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _path_id(req: Request, key: str) -> uuid.UUID | None:
    """A malformed path identifier is answered like an unknown one (404)."""
    return _uuid_or_none(req.path.get(key))


def _body_name(body: dict[str, Any]) -> str | None:
    name = body.get("name")
    return name if store._name_ok(name) else None


def _if_match_version(raw: str | None) -> int | Response:
    if raw is None:
        return problem(428, "if-match-required")
    value = raw.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        value = value[1:-1]
    if not (value.isascii() and value.isdigit() and len(value) <= 10):
        return problem(422, "invalid-if-match")
    number = int(value)
    if not 1 <= number <= VERSION_MAX:
        return problem(422, "invalid-if-match")
    return number


def _limit_and_after(req: Request) -> tuple[int | None, str | None] | Response:
    raw = req.query.get("limit")
    limit: int | None = None
    if raw is not None:
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 3 and 1 <= int(raw) <= 100):
            return problem(422, "invalid-limit")
        limit = int(raw)
    after = req.query.get("after")
    if after is not None and not store._name_ok(after):
        return problem(422, "invalid-cursor")
    return limit, after


def _page(items: list[dict[str, Any]], limit: int | None, key: str = "name") -> Response:
    """A bounded page. nextAfter is the cursor of the last row when the page is full (F-169)."""
    size = limit or reads.PAGE_DEFAULT
    next_after = str(items[-1][key]) if len(items) == size and items else None
    return Response(200, {"items": items, "nextAfter": next_after}, NO_STORE)


# --- operations ----------------------------------------------------------------------------------


def _create_role(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    name = _body_name(req.body)
    perms = req.body.get("permissions")
    if name is None or not isinstance(perms, list) or not perms:
        return problem(422, "invalid-body")
    if not all(isinstance(p, str) for p in perms):
        return problem(422, "invalid-body")
    try:
        role = store.create_custom_role(conn, editor=editor, name=name, permissions=perms)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(201, {"id": str(role)})


def _edit_role(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    version = _if_match_version(req.if_match)
    if isinstance(version, Response):
        return version
    role_id = _path_id(req, "roleId")
    if role_id is None:
        return NOT_FOUND
    perms = req.body.get("permissions")
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        return problem(422, "invalid-body")
    try:
        store.edit_custom_role(
            conn, editor=editor, role_id=role_id, permissions=perms, expected_version=version
        )
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(204)


def _read_role(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    role_id = _path_id(req, "roleId")
    if role_id is None:
        return NOT_FOUND
    try:
        role = reads.get_role(conn, editor=editor, role_id=role_id)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return Response(200, {**role, "id": str(role_id)}, NO_STORE)


def _list_roles(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    parsed = _limit_and_after(req)
    if isinstance(parsed, Response):
        return parsed
    limit, after = parsed
    try:
        items = reads.list_roles(conn, editor=editor, after=after, limit=limit)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return _page(items, limit)


def _list_bindings(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    principal = _uuid_or_none(req.query.get("principalId"))
    kind = req.query.get("principalKind", "user")
    if principal is None or kind not in ("user", "service_account"):
        return problem(422, "invalid-query")
    parsed = _limit_and_after(req)
    if isinstance(parsed, Response):
        return parsed
    limit, _ = parsed
    after = _uuid_or_none(req.query.get("after"))
    if req.query.get("after") is not None and after is None:
        return problem(422, "invalid-cursor")
    try:
        items = reads.list_bindings(
            conn,
            editor=editor,
            principal_kind=kind,
            principal_id=principal,
            after=after,
            limit=limit,
        )
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return _page(items, limit, key="id")


def _stringify(row: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in row.items()}


def _list_groups(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    parsed = _limit_and_after(req)
    if isinstance(parsed, Response):
        return parsed
    limit, after = parsed
    try:
        items = reads.list_domain_groups(conn, editor=editor, after=after, limit=limit)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return _page([_stringify(i) for i in items], limit)


def _create_group(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    name = _body_name(req.body)
    if name is None:
        return problem(422, "invalid-body")
    try:
        group = reads.create_domain_group(conn, editor=editor, name=name)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(201, {"id": str(group)})


def _list_accounts(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    parsed = _limit_and_after(req)
    if isinstance(parsed, Response):
        return parsed
    limit, after = parsed
    try:
        items = reads.list_service_accounts(conn, editor=editor, after=after, limit=limit)
    except store.RefusedError as exc:
        return _refusal_response(exc.reason)
    return _page([_stringify(i) for i in items], limit)


def _grant(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    b = req.body
    groups_raw = b.get("groupIds")
    groups: list[uuid.UUID] | None = None
    if groups_raw is not None:
        if not isinstance(groups_raw, list):
            return problem(422, "invalid-body")
        parsed_groups = [_uuid_or_none(g) for g in groups_raw]
        if any(g is None for g in parsed_groups):
            return problem(422, "invalid-body")
        groups = [g for g in parsed_groups if g is not None]
    kind = b.get("principalKind")
    principal = _uuid_or_none(b.get("principalId"))
    role = _uuid_or_none(b.get("roleId"))
    if not isinstance(kind, str) or principal is None or role is None:
        return problem(422, "invalid-body")
    try:
        binding = store.grant_binding(
            conn, editor=editor, kind=kind, principal=principal, role_id=role, groups=groups
        )
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(201, {"id": str(binding)})


def _revoke_binding(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    binding = _path_id(req, "bindingId")
    if binding is None:
        return NOT_FOUND
    try:
        store.revoke_binding(conn, editor=editor, binding_id=binding)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(204)


def _group_member(conn: Any, editor: uuid.UUID, req: Request, present: bool) -> Response:
    group = _path_id(req, "groupId")
    domain = _path_id(req, "domainId")
    if group is None or domain is None:
        return NOT_FOUND
    try:
        store.set_group_member(conn, editor=editor, group=group, domain=domain, present=present)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(204)


def _create_account(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    name = _body_name(req.body)
    expires = _parse_time(req.body.get("expiresAt"))
    if name is None or expires is None:
        return problem(422, "invalid-body")
    try:
        sa = store.create_service_account(conn, editor=editor, name=name, expires_at=expires)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(201, {"id": str(sa)})


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _deactivate_account(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    sa = _path_id(req, "serviceAccountId")
    if sa is None:
        return NOT_FOUND
    try:
        store.deactivate_service_account(conn, editor=editor, service_account=sa)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(204)


def _issue(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    sa = _path_id(req, "serviceAccountId")
    if sa is None:
        return NOT_FOUND
    expires = _parse_time(req.body.get("expiresAt"))
    if expires is None:
        return problem(422, "invalid-body")
    try:
        token_id, token = store.issue_token_record(
            conn, editor=editor, service_account=sa, expires_at=expires
        )
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(
        201,
        {
            "id": str(token_id),
            "token": token,
            "prefix": token[:12],
            "expiresAt": expires.isoformat(),
        },
        NO_STORE,
    )


def _list_tokens(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    sa = _path_id(req, "serviceAccountId")
    if sa is None:
        return NOT_FOUND
    try:
        rows = store.list_tokens(conn, editor=editor, service_account=sa)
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
    token = _path_id(req, "tokenId")
    if token is None:
        return NOT_FOUND
    try:
        store.revoke_token_by_id(conn, editor=editor, token_id=token)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(204)


def _revoke_token_value(conn: Any, editor: uuid.UUID, req: Request) -> Response:
    token = req.body.get("token")
    if not isinstance(token, str) or not token or len(token) > 200 or not token.isascii():
        return problem(422, "invalid-body")
    try:
        store.revoke_token(conn, editor=editor, token=token)
    except store.RefusedError as exc:
        return _write_refusal(exc.reason)
    return Response(204)


Handler = Callable[[Any, uuid.UUID, Request], Response]


@dataclass(frozen=True)
class Operation:
    method: str
    write: bool
    handler: Handler


# Every operation of the fragment (18), with its method and whether it changes state. The test
# suite checks this table against the fragment file (docs/architecture/wp-005-evidence/openapi).
OPERATIONS: dict[str, Operation] = {
    "listRoles": Operation("GET", False, _list_roles),
    "createCustomRole": Operation("POST", True, _create_role),
    "getRole": Operation("GET", False, _read_role),
    "editCustomRole": Operation("PUT", True, _edit_role),
    "listBindings": Operation("GET", False, _list_bindings),
    "grantBinding": Operation("POST", True, _grant),
    "revokeBinding": Operation("DELETE", True, _revoke_binding),
    "listDomainGroups": Operation("GET", False, _list_groups),
    "createDomainGroup": Operation("POST", True, _create_group),
    "addDomainToGroup": Operation("PUT", True, lambda c, e, r: _group_member(c, e, r, True)),
    "removeDomainFromGroup": Operation(
        "DELETE", True, lambda c, e, r: _group_member(c, e, r, False)
    ),
    "listServiceAccounts": Operation("GET", False, _list_accounts),
    "createServiceAccount": Operation("POST", True, _create_account),
    "deactivateServiceAccount": Operation("DELETE", True, _deactivate_account),
    "listTokens": Operation("GET", False, _list_tokens),
    "issueToken": Operation("POST", True, _issue),
    "revokeTokenById": Operation("DELETE", True, _revoke_token_id),
    "revokeTokenByValue": Operation("POST", True, _revoke_token_value),
}


def _audit_refusal(
    conn: Any, audit: AuditSink, operation: str, req: Request, resp: Response
) -> Response:
    """access-refused (DEC-096): a refused read or a refusal before a change reaches the store."""
    if req.caller.user_id is None and (req.caller.bearer is None or resp.status == 401):
        return resp  # anonymous, or a bearer that names no known token (F-175)
    actor = str(req.caller.user_id) if req.caller.user_id else "bearer"
    code = (resp.body or {}).get("code", "refused")
    with conn.transaction(), conn.cursor() as cur:
        audit.write(
            cur,
            action="access-refused",
            outcome="refused",
            actor=actor,
            subject=operation,
            detail=str(code),
        )
    return resp


def _jsonable(value: Any) -> Any:
    """F-170: UUIDs and datetimes become text, so every body is JSON."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def handle(conn: Any, operation: str, req: Request, audit: AuditSink | None = None) -> Response:
    resp = _dispatch(conn, operation, req, audit or DraftAuditSink())
    if resp.body is None:
        return resp
    return replace(resp, body=_jsonable(resp.body))


def _dispatch(conn: Any, operation: str, req: Request, sink: AuditSink) -> Response:
    op = OPERATIONS.get(operation)
    if op is None:
        checked = _authenticate(conn, req)
        resp = checked if isinstance(checked, Response) else problem(501, "not-implemented")
        return _audit_refusal(conn, sink, operation, req, resp) if resp.status >= 400 else resp
    checked = _guard(conn, req, op.write)
    if isinstance(checked, Response):
        return _audit_refusal(conn, sink, operation, req, checked)
    resp = op.handler(conn, checked, req)
    if resp.status >= 400 and not resp.audited:
        return _audit_refusal(conn, sink, operation, req, resp)
    return resp
