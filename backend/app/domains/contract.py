"""Domain routes as a contract only (WP-004 contract freeze).

These operations define the published Phase 1 OpenAPI document so that Developer 2 can
build WP-005 against fixtures. They are NOT mounted by ``app.main.create_app``; the
implementation replaces this module in WP-004 with the same paths, models and codes.
"""

from __future__ import annotations

import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Query

from app.api.errors import ErrorResponse
from app.api.openapi import CSRF_HEADER, RETRY_AFTER
from app.domains.schemas import Challenge, Domain, DomainCreate, DomainPage, VerificationResult

router = APIRouter(prefix="/tenants/{tenant_id}/domains", tags=["domains"])

_E401 = {"model": ErrorResponse, "description": "unauthenticated"}
_E403 = {"model": ErrorResponse, "description": "forbidden (missing domains:manage) or csrf_failed"}
_E404 = {
    "model": ErrorResponse,
    "description": "not_found: unknown tenant, non-member tenant or foreign domain id",
}


def _contract_only() -> NoReturn:
    raise NotImplementedError("contract stub; implemented in WP-004")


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
    tenant_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=400)] = None,
) -> DomainPage:
    _contract_only()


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
def create_domain(tenant_id: uuid.UUID, body: DomainCreate) -> Domain:
    _contract_only()


@router.get(
    "/{domain_id}",
    response_model=Domain,
    operation_id="getDomain",
    summary="Read one domain (capability domains:read)",
    responses={401: _E401, 404: _E404},
)
def get_domain(tenant_id: uuid.UUID, domain_id: uuid.UUID) -> Domain:
    _contract_only()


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
def issue_challenge(tenant_id: uuid.UUID, domain_id: uuid.UUID) -> Challenge:
    _contract_only()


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
def verify_domain(tenant_id: uuid.UUID, domain_id: uuid.UUID) -> VerificationResult:
    _contract_only()
