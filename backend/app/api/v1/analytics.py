"""DMARC analytics (/api/v1/tenants/{tenant_id}/analytics, WP-009-01).

Contract: docs/api/WP009_CONSUMER_CONTRACT.md §3-§4 and docs/api/ANALYTICS.md.
Read-only; capability analytics:read (viewer and tenant admin). Present only with
report intake enabled, like the report routes.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.analytics import service
from app.analytics.schemas import AnalyticsSummary, RecordPage, SourcePage
from app.api.deps import ConnDep, TenantDep, require_capability
from app.api.errors import ApiError, ErrorResponse
from app.identity.capabilities import Capability

router = APIRouter(prefix="/tenants/{tenant_id}/analytics", tags=["analytics"])

_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "unauthenticated"},
    403: {"model": ErrorResponse, "description": "forbidden (missing analytics:read)"},
    404: {
        "model": ErrorResponse,
        "description": "not_found: unknown or non-member tenant, or a domain id that is not "
        "a verified domain of this tenant",
    },
    422: {
        "model": ErrorResponse,
        "description": "invalid_input: range over 366 days, 'to' before 'from', bad cursor or IP",
    },
}

DomainQ = Annotated[uuid.UUID, Query(description="A verified domain of this tenant")]
FromQ = Annotated[date, Query(alias="from", description="First UTC day, inclusive")]
ToQ = Annotated[date, Query(description="Last UTC day, inclusive (at most 366 days)")]
LimitQ = Annotated[int, Query(ge=1, le=200)]
CursorQ = Annotated[str | None, Query(max_length=400)]


def _http(exc: service.AnalyticsError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message)


@router.get(
    "/summary",
    response_model=AnalyticsSummary,
    operation_id="getAnalyticsSummary",
    summary="Message totals for one verified domain and UTC day range (analytics:read)",
    responses=_RESPONSES,
)
def get_summary(
    access: TenantDep,
    conn: ConnDep,
    request: Request,
    domain_id: DomainQ,
    from_: FromQ,
    to: ToQ,
) -> AnalyticsSummary:
    require_capability(access, Capability.ANALYTICS_READ, request, "analytics.read")
    try:
        return service.summary(conn, service.window(conn, domain_id, from_, to))
    except service.AnalyticsError as exc:
        raise _http(exc) from None


@router.get(
    "/sources",
    response_model=SourcePage,
    operation_id="listAnalyticsSources",
    summary="Sending sources by message count, then IP (analytics:read)",
    responses=_RESPONSES,
)
def list_sources(
    access: TenantDep,
    conn: ConnDep,
    request: Request,
    domain_id: DomainQ,
    from_: FromQ,
    to: ToQ,
    limit: LimitQ = 50,
    cursor: CursorQ = None,
) -> SourcePage:
    require_capability(access, Capability.ANALYTICS_READ, request, "analytics.read")
    try:
        w = service.window(conn, domain_id, from_, to)
        items, next_cursor = service.sources(conn, w, limit, cursor)
    except service.AnalyticsError as exc:
        raise _http(exc) from None
    return SourcePage(domain_id=domain_id, from_=from_, to=to, items=items, next_cursor=next_cursor)


@router.get(
    "/sources/{source_ip}/records",
    response_model=RecordPage,
    operation_id="listAnalyticsRecords",
    summary="Evidence records of one source, newest report first (analytics:read)",
    responses=_RESPONSES,
)
def list_records(
    source_ip: str,
    access: TenantDep,
    conn: ConnDep,
    request: Request,
    domain_id: DomainQ,
    from_: FromQ,
    to: ToQ,
    limit: LimitQ = 50,
    cursor: CursorQ = None,
) -> RecordPage:
    require_capability(access, Capability.ANALYTICS_READ, request, "analytics.read")
    try:
        w = service.window(conn, domain_id, from_, to)
        ip, items, next_cursor = service.records(conn, w, source_ip, limit, cursor)
    except service.AnalyticsError as exc:
        raise _http(exc) from None
    return RecordPage(
        domain_id=domain_id,
        from_=from_,
        to=to,
        source_ip=ip,
        items=items,
        next_cursor=next_cursor,
    )
