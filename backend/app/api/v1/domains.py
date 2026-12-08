"""Domain inventory and TXT verification (/api/v1/tenants/{tenant_id}/domains, WP-004).

Paths, models and codes are the frozen Phase 1 contract (contracts/phase1/openapi.json,
docs/api/DOMAINS.md). Reads need domains:read; writes need domains:manage plus CSRF.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.api.deps import ConnDep, SettingsDep, TenantDep, require_capability
from app.api.errors import ApiError, ErrorResponse, error_response
from app.api.openapi import CSRF_HEADER, RETRY_AFTER
from app.domains import service
from app.domains.resolver import resolver_for
from app.domains.schemas import Challenge, Domain, DomainCreate, DomainPage, VerificationResult
from app.identity.capabilities import Capability

router = APIRouter(prefix="/tenants/{tenant_id}/domains", tags=["domains"])

_E401 = {"model": ErrorResponse, "description": "unauthenticated"}
_E403 = {"model": ErrorResponse, "description": "forbidden (missing domains:manage) or csrf_failed"}
_E404 = {
    "model": ErrorResponse,
    "description": "not_found: unknown tenant, non-member tenant or foreign domain id",
}


def _http(exc: service.DomainError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, exc.headers)


@router.get(
    "",
    response_model=DomainPage,
    operation_id="listDomains",
    summary="List the tenant's domains by normalized name (capability domains:read)",
    responses={
        401: _E401,
        404: _E404,
        422: {"model": ErrorResponse, "description": "invalid_input (bad cursor)"},
    },
)
def list_domains(
    access: TenantDep,
    conn: ConnDep,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=400)] = None,
) -> DomainPage:
    require_capability(access, Capability.DOMAINS_READ, request, "domain.list")
    try:
        items, next_cursor = service.list_domains(conn, limit, cursor)
    except service.DomainError as exc:
        raise _http(exc) from None
    return DomainPage(items=items, next_cursor=next_cursor)


@router.post(
    "",
    response_model=Domain,
    status_code=201,
    operation_id="createDomain",
    openapi_extra=CSRF_HEADER,
    summary="Add a pending domain (capability domains:manage)",
    responses={
        401: _E401,
        403: _E403,
        404: _E404,
        409: {
            "model": ErrorResponse,
            "description": "domain_exists: same normalized name already in this tenant",
        },
        422: {"model": ErrorResponse, "description": "invalid_domain_name"},
    },
)
def create_domain(body: DomainCreate, access: TenantDep, conn: ConnDep, request: Request) -> Domain:
    require_capability(access, Capability.DOMAINS_MANAGE, request, "domain.created")
    try:
        return service.create_domain(conn, access.tenant_id, access.account_id, body.name)
    except service.DomainError as exc:
        raise _http(exc) from None


@router.get(
    "/{domain_id}",
    response_model=Domain,
    operation_id="getDomain",
    summary="Read one domain (capability domains:read)",
    responses={401: _E401, 404: _E404},
)
def get_domain(domain_id: uuid.UUID, access: TenantDep, conn: ConnDep, request: Request) -> Domain:
    require_capability(access, Capability.DOMAINS_READ, request, "domain.read")
    try:
        return service.get_domain(conn, domain_id)
    except service.DomainError as exc:
        raise _http(exc) from None


@router.post(
    "/{domain_id}/challenge",
    response_model=Challenge,
    status_code=201,
    operation_id="issueDomainChallenge",
    openapi_extra=CSRF_HEADER,
    summary="Issue a new TXT challenge, invalidating any previous one (domains:manage)",
    responses={
        401: _E401,
        403: _E403,
        404: _E404,
        409: {"model": ErrorResponse, "description": "already_verified"},
    },
)
def issue_challenge(
    domain_id: uuid.UUID,
    access: TenantDep,
    conn: ConnDep,
    settings: SettingsDep,
    request: Request,
) -> Challenge:
    require_capability(access, Capability.DOMAINS_MANAGE, request, "domain.challenge_issued")
    try:
        return service.issue_challenge(
            conn, settings, access.tenant_id, access.account_id, domain_id
        )
    except service.DomainError as exc:
        raise _http(exc) from None


@router.post(
    "/{domain_id}/verify",
    response_model=VerificationResult,
    operation_id="verifyDomain",
    openapi_extra=CSRF_HEADER,
    summary="Look up the TXT record once and report the outcome (domains:manage)",
    responses={
        401: _E401,
        403: _E403,
        404: _E404,
        409: {"model": ErrorResponse, "description": "no_active_challenge"},
        429: {
            "model": ErrorResponse,
            "description": "rate_limited: wait Retry-After seconds",
            "headers": RETRY_AFTER,
        },
        503: {
            "model": ErrorResponse,
            "description": "dns_unavailable: resolver failed or timed out; retryable",
        },
    },
)
def verify_domain(
    domain_id: uuid.UUID,
    access: TenantDep,
    conn: ConnDep,
    settings: SettingsDep,
    request: Request,
) -> VerificationResult | JSONResponse:
    require_capability(access, Capability.DOMAINS_MANAGE, request, "domain.verification")
    call = service.VerifyCall(access.tenant_id, access.account_id, domain_id)
    try:
        return service.verify(conn, settings, resolver_for(settings), call)
    except service.DomainError as exc:
        if exc.status == 404:
            raise _http(exc) from None
        # Returned, not raised: the request transaction commits, so the rate-limit
        # ledger and the audit record of a failed lookup persist.
        response = error_response(exc.status, exc.code, exc.message)
        response.headers.update(exc.headers)
        return response
