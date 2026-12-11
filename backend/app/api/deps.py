"""Request-scoped dependencies: database transaction, session, CSRF, tenant access."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request
from sqlalchemy import Connection, Engine

from app import audit
from app.api.errors import ApiError
from app.core.config import Settings
from app.identity import service
from app.identity.capabilities import Capability, capabilities_for
from app.identity.tokens import csrf_matches

logger = logging.getLogger("aegis.api.auth")

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def cookie_name(settings: Settings) -> str:
    # The __Host- prefix makes browsers refuse the cookie unless it is Secure, host-only
    # and Path=/. It cannot be used without Secure.
    return "__Host-aegis_session" if settings.session_cookie_secure else "aegis_session"


def get_conn(request: Request) -> Iterator[Connection]:
    """One transaction per request; committed on success, rolled back on exception."""
    engine: Engine = request.app.state.engine
    with engine.connect() as conn, conn.begin():
        yield conn


# scope="function": the transaction commits (or rolls back) when the endpoint returns,
# before the response starts. With the default request scope the commit would run in
# cleanup after the response was sent, so a client acting on the response (for example
# using a new session cookie) could reach the database before the change is visible
# (PO-012). tests/integration/test_commit_ordering.py checks the ordering.
ConnDep = Annotated[Connection, Depends(get_conn, scope="function")]


_ORIGIN_SHAPE = re.compile(r"(?:https?://[A-Za-z0-9.\-\[\]:]{1,200}|null)")


def _observed_origin(value: str | None) -> str:
    """Origin header for logs: kept only when it has the shape of an origin."""
    if value is None:
        return "(absent)"
    return value if _ORIGIN_SHAPE.fullmatch(value) else "(malformed)"


def _route_template(request: Request) -> str:
    # The template, never the raw path: paths carry tenant and resource identifiers,
    # which the logging policy keeps out of logs (PO-018).
    return str(getattr(request.scope.get("route"), "path", "unmatched"))


def check_origin(request: Request, settings: Settings) -> None:
    observed = request.headers.get("origin")
    if request.method in UNSAFE_METHODS and observed != settings.public_origin:
        # Operators compare these two to diagnose a sign-in rejected for its origin
        # (for example localhost versus 127.0.0.1). Origins carry no credentials.
        logger.warning(
            "origin_rejected",
            extra={
                "fields": {
                    "route": _route_template(request),
                    "configured_origin": settings.public_origin,
                    "observed_origin": _observed_origin(observed),
                }
            },
        )
        raise ApiError(403, "csrf_failed", "Cross-site request rejected")


@dataclass(frozen=True)
class Principal:
    account_id: uuid.UUID
    session: service.Session
    token: str


def require_session(request: Request, conn: ConnDep, settings: SettingsDep) -> Principal:
    token = request.cookies.get(cookie_name(settings))
    resolved = service.resolve_session(conn, settings, token) if token else None
    if resolved is None or token is None:
        # Distinguishes "the browser sent no session cookie" (cookie refused or not
        # stored, such as a Secure cookie over plain HTTP) from an expired or
        # revoked session. Neither value reveals the token.
        logger.info(
            "session_rejected",
            extra={
                "fields": {
                    "route": _route_template(request),
                    "session_presented": token is not None,
                }
            },
        )
        raise HTTPException(status_code=401)
    if request.method in UNSAFE_METHODS:
        check_origin(request, settings)
        if not csrf_matches(token, request.headers.get("x-csrf-token")):
            raise ApiError(403, "csrf_failed", "Cross-site request rejected")
    service.set_account_context(conn, resolved.account_id)
    return Principal(resolved.account_id, resolved, token)


PrincipalDep = Annotated[Principal, Depends(require_session)]


@dataclass(frozen=True)
class TenantAccess:
    tenant_id: uuid.UUID
    account_id: uuid.UUID
    role: str
    capabilities: frozenset[Capability]


def tenant_access(
    tenant_id: Annotated[uuid.UUID, Path()], principal: PrincipalDep, conn: ConnDep
) -> TenantAccess:
    role = service.membership_role(conn, tenant_id, principal.account_id)
    if role is None:
        # Same response for unknown and foreign tenants: existence is not disclosed.
        raise HTTPException(status_code=404)
    service.set_tenant_context(conn, tenant_id)
    return TenantAccess(tenant_id, principal.account_id, role, frozenset(capabilities_for(role)))


TenantDep = Annotated[TenantAccess, Depends(tenant_access)]


def require_capability(
    access: TenantAccess, capability: Capability, request: Request, action: str
) -> None:
    if capability in access.capabilities:
        return
    _audit_denied(request, access, capability, action)
    raise HTTPException(status_code=403)


def _audit_denied(
    request: Request, access: TenantAccess, capability: Capability, action: str
) -> None:
    # The request transaction rolls back on the 403, so the denial is recorded in its
    # own short transaction with the same account and tenant context.
    engine: Engine = request.app.state.engine
    try:
        with engine.connect() as conn, conn.begin():
            service.set_account_context(conn, access.account_id)
            service.set_tenant_context(conn, access.tenant_id)
            audit.record(
                conn,
                action=action,
                outcome="denied",
                actor_type="account",
                actor_id=access.account_id,
                tenant_id=access.tenant_id,
                details={"capability": capability.value},
            )
    except Exception:
        logger.exception("audit_denied_write_failed")
