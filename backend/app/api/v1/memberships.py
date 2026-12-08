"""Tenant membership administration (/api/v1/tenants/{tenant_id}/memberships)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import ConnDep, TenantDep, require_capability
from app.api.errors import ApiError, error_response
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


class MemberCreate(BaseModel):
    login: str = Field(min_length=1, max_length=254)
    role: TenantRole


class MemberUpdate(BaseModel):
    role: TenantRole


def _out(row: service.MemberRow) -> MemberOut:
    return MemberOut(account_id=row.account_id, login=row.login, role=TenantRole(row.role))


@router.get("", response_model=MemberPage)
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


@router.post(
    "",
    response_model=MemberOut,
    status_code=201,
    responses={404: {}, 409: {"description": "membership_exists"}},
)
def create_membership(
    body: MemberCreate, access: TenantDep, conn: ConnDep, request: Request
) -> MemberOut:
    require_capability(access, Capability.MEMBERSHIPS_MANAGE, request, "membership.created")
    try:
        return _out(
            service.add_member(conn, access.tenant_id, access.account_id, body.login, body.role)
        )
    except (service.IdentityError, ValueError) as exc:
        raise _http(exc) from None


@router.patch(
    "/{account_id}",
    response_model=MemberOut,
    responses={404: {}, 409: {"description": "last_admin"}},
)
def update_membership(
    account_id: uuid.UUID, body: MemberUpdate, access: TenantDep, conn: ConnDep, request: Request
) -> MemberOut:
    require_capability(access, Capability.MEMBERSHIPS_MANAGE, request, "membership.role_changed")
    try:
        return _out(
            service.change_member_role(
                conn, access.tenant_id, access.account_id, account_id, body.role
            )
        )
    except service.IdentityError as exc:
        raise _http(exc) from None


@router.delete(
    "/{account_id}", status_code=204, responses={404: {}, 409: {"description": "last_admin"}}
)
def delete_membership(
    account_id: uuid.UUID, access: TenantDep, conn: ConnDep, request: Request
) -> Response:
    require_capability(access, Capability.MEMBERSHIPS_MANAGE, request, "membership.removed")
    try:
        service.remove_member(conn, access.tenant_id, access.account_id, account_id)
    except service.IdentityError as exc:
        raise _http(exc) from None
    return Response(status_code=204)


def _http(exc: Exception) -> ApiError:
    if isinstance(exc, service.IdentityError):
        return ApiError(exc.status, exc.code, exc.message)
    return ApiError(422, "invalid_input", str(exc))
