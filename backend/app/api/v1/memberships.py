"""Tenant membership administration (/api/v1/tenants/{tenant_id}/memberships).

Tenant admins list members, change roles and remove members. Adding a member is an
operator action (``python -m app.cli add-member``), decided 2026-12-08: an API that
looks up logins would let any tenant admin probe which accounts exist on the instance.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import ConnDep, TenantDep, require_capability
from app.api.errors import ApiError, ErrorResponse, error_response
from app.api.openapi import CSRF_HEADER
from app.identity import service
from app.identity.capabilities import Capability, TenantRole

router = APIRouter(prefix="/tenants/{tenant_id}/memberships", tags=["memberships"])


class MemberOut(BaseModel):
    account_id: uuid.UUID
    login: str
    role: TenantRole


class MemberPage(BaseModel):
    items: list[MemberOut]
    next_cursor: str | None = Field(description="Pass as ?cursor= for the next page")


class MemberUpdate(BaseModel):
    role: TenantRole


def _out(row: service.MemberRow) -> MemberOut:
    return MemberOut(account_id=row.account_id, login=row.login, role=TenantRole(row.role))


_E401 = {"model": ErrorResponse, "description": "unauthenticated"}
_E403 = {"model": ErrorResponse, "description": "forbidden (capability) or csrf_failed"}
_E404 = {"model": ErrorResponse, "description": "not_found: unknown or non-member tenant"}
_E409 = {"model": ErrorResponse, "description": "last_admin"}
_E422 = {"model": ErrorResponse, "description": "invalid_input"}


@router.get(
    "", response_model=MemberPage, responses={401: _E401, 403: _E403, 404: _E404, 422: _E422}
)
def list_memberships(
    access: TenantDep,
    conn: ConnDep,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=400)] = None,
) -> MemberPage | Response:
    require_capability(access, Capability.MEMBERSHIPS_READ, request, "membership.list")
    try:
        items, next_cursor = service.list_members(conn, access.tenant_id, limit, cursor)
    except service.IdentityError as exc:
        return error_response(exc.status, exc.code, exc.message)
    return MemberPage(items=[_out(r) for r in items], next_cursor=next_cursor)


@router.patch(
    "/{account_id}",
    response_model=MemberOut,
    responses={401: _E401, 403: _E403, 404: _E404, 409: _E409, 422: _E422},
    openapi_extra=CSRF_HEADER,
)
def update_membership(
    account_id: uuid.UUID, body: MemberUpdate, access: TenantDep, conn: ConnDep, request: Request
) -> MemberOut | Response:
    require_capability(access, Capability.MEMBERSHIPS_MANAGE, request, "membership.role_changed")
    try:
        return _out(
            service.change_member_role(
                conn, access.tenant_id, access.account_id, account_id, body.role
            )
        )
    except service.IdentityError as exc:
        return _refusal(exc)


@router.delete(
    "/{account_id}",
    status_code=204,
    responses={401: _E401, 403: _E403, 404: _E404, 409: _E409},
    openapi_extra=CSRF_HEADER,
)
def delete_membership(
    account_id: uuid.UUID, access: TenantDep, conn: ConnDep, request: Request
) -> Response:
    require_capability(access, Capability.MEMBERSHIPS_MANAGE, request, "membership.removed")
    try:
        service.remove_member(conn, access.tenant_id, access.account_id, account_id)
    except service.IdentityError as exc:
        return _refusal(exc)
    return Response(status_code=204)


def _refusal(exc: service.IdentityError) -> Response:
    if exc.code == "last_admin":
        # A returned error response commits the request transaction, which keeps the
        # refusal's audit record; nothing else was written before the check.
        return error_response(exc.status, exc.code, exc.message)
    raise _http(exc) from None


def _http(exc: Exception) -> ApiError:
    if isinstance(exc, service.IdentityError):
        return ApiError(exc.status, exc.code, exc.message)
    return ApiError(422, "invalid_input", str(exc))
