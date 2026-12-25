# SPDX-License-Identifier: AGPL-3.0-only
"""RFC 9457 problem responses with the AEGIS members (ADR-014).

Every error leaves the API as ``application/problem+json`` with ``type``, ``title``,
``status``, ``code`` and ``request_id``. ``type`` is ``urn:aegis:problem:<code>``.
Server errors carry no exception text, class names or stack traces.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from rest_framework import exceptions, status
from rest_framework.response import Response

from aegis.api.request_id import request_id_of

PROBLEM_MEDIA_TYPE = "application/problem+json"
CHALLENGE = 'AEGIS-Session realm="aegis"'

TITLES: dict[str, str] = {
    "validation-error": "The request is not valid",
    "unknown-parameter": "Unknown parameter",
    "invalid-cursor": "The cursor is not valid for this request",
    "cursor-expired": "The cursor has expired",
    "unauthenticated": "Authentication required",
    "csrf-failed": "CSRF check failed",
    "permission-denied": "Permission denied",
    "not-found": "Not found",
    "method-not-allowed": "Method not allowed",
    "not-acceptable": "Not acceptable",
    "unsupported-media-type": "Unsupported media type",
    "rate-limited": "Too many requests",
    "internal-error": "Internal error",
}


@dataclass(frozen=True)
class FieldError:
    pointer: str  # "#/query/<name>", "#/header/<name>" or a JSON Pointer into the body
    code: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"pointer": self.pointer, "code": self.code, "detail": self.detail}


class ProblemError(exceptions.APIException):
    """An API error with a stable problem code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str | None = None,
        errors: list[FieldError] | None = None,
    ) -> None:
        super().__init__(detail=detail or TITLES[code], code=code)
        self.status_code = status_code
        self.problem_code = code
        self.problem_detail = detail
        self.errors = errors or []


def problem_body(
    request: HttpRequest,
    status_code: int,
    code: str,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": f"urn:aegis:problem:{code}",
        "title": TITLES[code],
        "status": status_code,
        "code": code,
    }
    if detail:
        body["detail"] = detail
    body["request_id"] = request_id_of(request)
    if errors:
        body["errors"] = [e.as_dict() for e in errors]
    return body


def _classify(exc: exceptions.APIException) -> tuple[str, str | None, list[FieldError]]:
    """Problem code, client-safe detail and field errors of a DRF exception."""
    if isinstance(exc, ProblemError):
        return exc.problem_code, exc.problem_detail, exc.errors
    if isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        return "unauthenticated", None, []
    if isinstance(exc, exceptions.PermissionDenied):
        # DRF reports a failed CsrfViewMiddleware check as PermissionDenied("CSRF Failed: ...").
        if str(exc.detail).startswith("CSRF Failed"):
            return "csrf-failed", None, []
        return "permission-denied", None, []
    if isinstance(exc, exceptions.NotFound):
        return "not-found", None, []
    if isinstance(exc, exceptions.MethodNotAllowed):
        return "method-not-allowed", None, []
    if isinstance(exc, exceptions.NotAcceptable):
        return "not-acceptable", None, []
    if isinstance(exc, exceptions.UnsupportedMediaType):
        return "unsupported-media-type", None, []
    if isinstance(exc, exceptions.Throttled):
        return "rate-limited", None, []
    if isinstance(exc, exceptions.ValidationError | exceptions.ParseError):
        return "validation-error", "One or more parameters are not valid.", []
    return "internal-error", None, []


def problem_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """DRF ``EXCEPTION_HANDLER``. Unknown exceptions fall through to ``server_error``."""
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()
    if not isinstance(exc, exceptions.APIException):
        return None
    api_exc = exc
    request = context["request"]
    code, detail, errors = _classify(api_exc)
    status_code = api_exc.status_code
    if code == "unauthenticated":
        status_code = status.HTTP_401_UNAUTHORIZED
    headers: dict[str, str] = {}
    if status_code == status.HTTP_401_UNAUTHORIZED:
        headers["WWW-Authenticate"] = CHALLENGE
    wait = getattr(api_exc, "wait", None)
    if isinstance(api_exc, exceptions.Throttled) and wait is not None:
        headers["Retry-After"] = str(max(1, math.ceil(wait)))
    if isinstance(api_exc, exceptions.MethodNotAllowed):
        view = context.get("view")
        allowed = getattr(view, "allowed_methods", None)
        if allowed:
            headers["Allow"] = ", ".join(allowed)
    body = problem_body(request, status_code, code, detail, errors)
    response = Response(body, status=status_code, headers=headers)
    response.content_type = PROBLEM_MEDIA_TYPE
    return response


def plain_problem(request: HttpRequest, status_code: int, code: str) -> HttpResponse:
    """Problem response outside DRF views (Django's 404 and 500 handlers)."""
    return JsonResponse(
        problem_body(request, status_code, code),
        status=status_code,
        content_type=PROBLEM_MEDIA_TYPE,
    )


def not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return plain_problem(request, 404, "not-found")


def server_error(request: HttpRequest) -> HttpResponse:
    return plain_problem(request, 500, "internal-error")
