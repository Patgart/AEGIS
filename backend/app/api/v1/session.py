"""Browser session endpoints: sign in, current identity, sign out."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from app import audit
from app.api.deps import ConnDep, PrincipalDep, SettingsDep, check_origin, cookie_name
from app.api.errors import ErrorResponse, error_response
from app.api.openapi import CSRF_HEADER
from app.identity import service
from app.identity.capabilities import Capability
from app.identity.credentials import password_service
from app.identity.tokens import csrf_token_for

router = APIRouter(prefix="/session", tags=["session"])


class SessionCreate(BaseModel):
    login: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=1024)


class AccountOut(BaseModel):
    id: uuid.UUID
    login: str
    is_instance_admin: bool


class MembershipOut(BaseModel):
    tenant_id: uuid.UUID
    tenant_name: str
    role: str
    capabilities: list[Capability]


class SessionOut(BaseModel):
    account: AccountOut
    memberships: list[MembershipOut]
    csrf_token: str = Field(description="Send as X-CSRF-Token on POST/PUT/PATCH/DELETE")
    expires_at: datetime


def _session_out(
    conn: ConnDep, account_id: uuid.UUID, token: str, expires_at: datetime
) -> SessionOut:
    account = service.account_view(conn, account_id)
    return SessionOut(
        account=AccountOut(
            id=account.id, login=account.login, is_instance_admin=account.is_instance_admin
        ),
        memberships=[
            MembershipOut(
                tenant_id=m.tenant_id,
                tenant_name=m.tenant_name,
                role=m.role,
                capabilities=m.capabilities,
            )
            for m in service.own_memberships(conn)
        ],
        csrf_token=csrf_token_for(token),
        expires_at=expires_at,
    )


@router.post(
    "",
    response_model=SessionOut,
    responses={
        401: {"model": ErrorResponse, "description": "invalid_credentials"},
        403: {"model": ErrorResponse, "description": "csrf_failed"},
    },
)
def sign_in(
    body: SessionCreate, request: Request, conn: ConnDep, settings: SettingsDep
) -> Response:
    # Login CSRF: only the application's own origin may create a session.
    check_origin(request, settings)
    source = request.client.host if request.client else "unknown"
    account_id = service.authenticate(
        conn,
        settings,
        password_service(settings),
        body.login,
        body.password.get_secret_value(),
        source,
    )
    if account_id is None:
        # Returned (not raised) so the failure counter and audit event are committed.
        return error_response(401, "invalid_credentials", "Invalid login or password")
    token, expires_at = service.create_session(conn, settings, account_id)
    service.set_account_context(conn, account_id)
    out = _session_out(conn, account_id, token, expires_at)
    response = JSONResponse(out.model_dump(mode="json"))
    response.set_cookie(
        cookie_name(settings),
        token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
        max_age=settings.session_absolute_seconds,
    )
    return response


@router.get(
    "",
    response_model=SessionOut,
    responses={401: {"model": ErrorResponse, "description": "unauthenticated"}},
)
def current(principal: PrincipalDep, conn: ConnDep) -> SessionOut:
    return _session_out(conn, principal.account_id, principal.token, principal.session.expires_at)


@router.delete(
    "",
    status_code=204,
    openapi_extra=CSRF_HEADER,
    responses={
        401: {"model": ErrorResponse, "description": "unauthenticated"},
        403: {"model": ErrorResponse, "description": "csrf_failed"},
    },
)
def sign_out(principal: PrincipalDep, conn: ConnDep, settings: SettingsDep) -> Response:
    service.revoke_session(conn, principal.token)
    audit.record(
        conn,
        action="session.logout",
        outcome="success",
        actor_type="account",
        actor_id=principal.account_id,
    )
    response = Response(status_code=204)
    response.delete_cookie(
        cookie_name(settings),
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return response
