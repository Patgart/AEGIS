"""Aggregate report intake (/api/v1/tenants/{tenant_id}/reports, WP-008-01).

Contract: docs/api/REPORTS.md. Submitting needs reports:submit plus CSRF; reads need
reports:read. The request body is the report file; it is read only after the
session, CSRF, tenant membership, capability and media type checks, under a
per-process bound on concurrent uploads and a size limit. No database connection is
held while the body is awaited (PO-026): access is checked in a short transaction
before reading and again in the transaction that stores the report.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import Engine

from app.api.deps import (
    ConnDep,
    SettingsDep,
    TenantAccess,
    TenantDep,
    require_capability,
    require_session,
    tenant_access,
)
from app.api.errors import ApiError, ErrorResponse
from app.api.openapi import CSRF_HEADER, RETRY_AFTER
from app.core.config import Settings
from app.core.request_context import current_request_id
from app.identity.capabilities import Capability
from app.reports import parser, processing, service
from app.reports.schemas import ReportIntake, ReportPage, ReportState, ReportSubmission

router = APIRouter(prefix="/tenants/{tenant_id}/reports", tags=["reports"])

BUSY_RETRY_AFTER_SECONDS = 5

_E401 = {"model": ErrorResponse, "description": "unauthenticated"}
_E404 = {
    "model": ErrorResponse,
    "description": "not_found: unknown tenant, non-member tenant or foreign report id",
}


def _http(exc: service.ReportError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, exc.headers)


def upload_slots(request: Request) -> asyncio.Semaphore:
    slots: asyncio.Semaphore = request.app.state.report_upload_slots
    return slots


def _authorized(request: Request, settings: Settings, tenant_id: uuid.UUID) -> TenantAccess:
    """Session, CSRF, membership and reports:submit in a short transaction of its own.

    Called before the body is read and again before the durable write, so no
    database connection is held while an upload waits for a slot or streams
    (PO-026), and a session or membership revoked meanwhile is honoured.
    """
    engine: Engine = request.app.state.engine
    with engine.connect() as conn, conn.begin():
        principal = require_session(request, conn, settings)
        access = tenant_access(tenant_id, principal, conn)
    require_capability(access, Capability.REPORTS_SUBMIT, request, "report.submitted")
    return access


def _persist(
    request: Request,
    settings: Settings,
    tenant_id: uuid.UUID,
    upload: tuple[bytes, str],
    request_id: str | None,
) -> ReportSubmission:
    """Recheck access and store in one transaction, committed before the response."""
    engine: Engine = request.app.state.engine
    body, content_type = upload
    with engine.connect() as conn, conn.begin():
        principal = require_session(request, conn, settings)
        access = tenant_access(tenant_id, principal, conn)  # also sets tenant context
        if Capability.REPORTS_SUBMIT in access.capabilities:
            return service.submit(
                conn, settings, tenant_id, access.account_id, body, content_type, request_id
            )
    # The role changed during the upload. The write connection is back in the pool
    # before the denial is audited in its own transaction (PO-027, WP-008-07), so a
    # one-connection pool can still record it.
    require_capability(access, Capability.REPORTS_SUBMIT, request, "report.submitted")
    raise AssertionError("require_capability returns only for a granted capability")


def _screen(body: bytes, settings: Settings) -> None:
    """Store nothing but valid aggregate reports (fail closed, PO-027)."""
    if not body:
        return  # service.submit answers empty_report
    try:
        parser.screen(body, processing.limits(settings))
    except parser.FailureReport:
        raise ApiError(422, "failure_report_disabled", "Failure reports are not accepted") from None
    except parser.Rejected as exc:
        raise ApiError(422, exc.code, "The file is not a valid aggregate report") from None


async def _read_body(request: Request, settings: Settings) -> bytes:
    limit = settings.report_max_upload_bytes
    chunks: list[bytes] = []
    size = 0
    try:
        async with asyncio.timeout(settings.report_upload_read_seconds):
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise ApiError(413, "report_too_large", f"Reports are limited to {limit} bytes")
                chunks.append(chunk)
    except TimeoutError:
        raise ApiError(408, "upload_timeout", "The upload took too long") from None
    return b"".join(chunks)


@router.post(
    "",
    response_model=ReportSubmission,
    status_code=201,
    operation_id="submitReport",
    openapi_extra={
        **CSRF_HEADER,
        "requestBody": {
            "required": True,
            "description": "The report file as received (XML, gzip or zip)",
            "content": {
                media: {"schema": {"type": "string", "format": "binary"}}
                for media in sorted(service.ACCEPTED_MEDIA_TYPES)
            },
        },
    },
    summary="Submit an aggregate report file (capability reports:submit)",
    responses={
        200: {
            "model": ReportSubmission,
            "description": "outcome duplicate (nothing stored) or requeued",
        },
        401: _E401,
        403: {
            "model": ErrorResponse,
            "description": "forbidden (missing reports:submit) or csrf_failed",
        },
        404: _E404,
        408: {"model": ErrorResponse, "description": "upload_timeout"},
        413: {"model": ErrorResponse, "description": "report_too_large"},
        415: {"model": ErrorResponse, "description": "unsupported_media_type"},
        422: {
            "model": ErrorResponse,
            "description": "empty_report, failure_report_disabled or a parser code "
            "(malformed_archive, nested_archive, oversize_expansion, unsafe_xml, "
            "malformed_xml, not_aggregate_report, invalid_report); nothing is stored",
        },
        429: {
            "model": ErrorResponse,
            "description": "intake_backlog_full: too many pending reports in this tenant",
            "headers": RETRY_AFTER,
        },
        503: {
            "model": ErrorResponse,
            "description": "intake_busy: too many uploads in progress",
            "headers": RETRY_AFTER,
        },
    },
)
async def submit_report(
    tenant_id: Annotated[uuid.UUID, Path()],
    request: Request,
    settings: SettingsDep,
    response: Response,
) -> ReportSubmission:
    await run_in_threadpool(_authorized, request, settings, tenant_id)
    try:
        content_type = service.media_type(request.headers.get("content-type"))
    except service.ReportError as exc:
        raise _http(exc) from None
    limit = settings.report_max_upload_bytes
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        raise ApiError(413, "report_too_large", f"Reports are limited to {limit} bytes")

    slots = upload_slots(request)
    try:
        await asyncio.wait_for(slots.acquire(), settings.report_upload_wait_seconds)
    except TimeoutError:
        raise ApiError(
            503,
            "intake_busy",
            "Too many uploads in progress; retry shortly",
            {"Retry-After": str(BUSY_RETRY_AFTER_SECONDS)},
        ) from None
    try:  # the slot bounds buffered bodies until they are stored
        body = await _read_body(request, settings)
        await run_in_threadpool(_screen, body, settings)
        result = await run_in_threadpool(
            _persist, request, settings, tenant_id, (body, content_type), current_request_id()
        )
    except service.ReportError as exc:
        raise _http(exc) from None
    finally:
        slots.release()
    if result.outcome != "new":
        response.status_code = 200
    return result


@router.get(
    "",
    response_model=ReportPage,
    operation_id="listReports",
    summary="List the tenant's report submissions, newest first (capability reports:read)",
    responses={
        401: _E401,
        404: _E404,
        422: {"model": ErrorResponse, "description": "invalid_input (bad cursor or state)"},
    },
)
def list_reports(
    access: TenantDep,
    conn: ConnDep,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=400)] = None,
    state: ReportState | None = None,
) -> ReportPage:
    require_capability(access, Capability.REPORTS_READ, request, "report.list")
    try:
        items, next_cursor = service.list_reports(conn, limit, cursor, state)
    except service.ReportError as exc:
        raise _http(exc) from None
    return ReportPage(items=items, next_cursor=next_cursor)


@router.get(
    "/{report_id}",
    response_model=ReportIntake,
    operation_id="getReport",
    summary="Read one report submission (capability reports:read)",
    responses={401: _E401, 404: _E404},
)
def get_report(
    report_id: uuid.UUID, access: TenantDep, conn: ConnDep, request: Request
) -> ReportIntake:
    require_capability(access, Capability.REPORTS_READ, request, "report.read")
    try:
        return service.get_report(conn, report_id)
    except service.ReportError as exc:
        raise _http(exc) from None
