"""Uniform error envelope.

Every error response has the shape::

    {"error": {"code": "<stable_code>", "message": "<safe text>", "request_id": "<id>"}}

Codes are stable and machine-readable; messages never include internal details.
Status mapping follows docs/architecture/INTERFACES.md (401, 403, 404, 409, 422, 429, 503).
"""

from __future__ import annotations

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import current_request_id

logger = logging.getLogger("aegis.api.errors")

_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "invalid_input",
    429: "rate_limited",
    500: "internal_error",
    503: "dependency_unavailable",
}


class ApiError(Exception):
    """Raise to return an error envelope with a specific code; the request transaction
    rolls back."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None


class ErrorResponse(BaseModel):
    error: ErrorBody


def error_response(
    status_code: int, code: str | None = None, message: str | None = None
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(
            code=code or _STATUS_CODES.get(status_code, "error"),
            message=message or HTTPStatus(status_code).phrase,
            request_id=current_request_id(),
        )
    )
    return JSONResponse(status_code=status_code, content=body.model_dump())


async def _http_exception(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # pragma: no cover - registration guard
        return await _unhandled_exception(_, exc)
    response = error_response(exc.status_code)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _validation_exception(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # pragma: no cover - registration guard
        return await _unhandled_exception(_, exc)
    # Report only field locations, not submitted values, to avoid echoing input.
    fields = sorted({".".join(str(p) for p in err.get("loc", ())) for err in exc.errors()})
    return error_response(422, message="Request validation failed: " + ", ".join(fields))


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):  # pragma: no cover - registration guard
        return await _unhandled_exception(_, exc)
    response = error_response(exc.status, exc.code, exc.message)
    response.headers.update(exc.headers)
    return response


async def _database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    logger.warning("database_unavailable", extra={"fields": {"error_type": type(exc).__name__}})
    return error_response(503)


async def _unhandled_exception(_: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_exception", exc_info=exc)
    return error_response(500)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_exception)
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(OperationalError, _database_unavailable)
    app.add_exception_handler(Exception, _unhandled_exception)
