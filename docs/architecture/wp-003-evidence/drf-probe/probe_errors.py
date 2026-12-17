# SPDX-License-Identifier: AGPL-3.0-only
"""RFC 9457 problem responses for the probe."""

from typing import Any

from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler


def problem_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    response = exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        code = "unauthenticated"
    elif isinstance(exc, exceptions.PermissionDenied) and "CSRF" in str(exc.detail):
        code = "csrf-failed"
    else:
        code = "permission-denied"
    response.data = {
        "type": f"urn:aegis:problem:{code}",
        "title": code,
        "status": response.status_code,
        "code": code,
        "detail": str(getattr(exc, "detail", "")),
    }
    response.content_type = "application/problem+json"
    return response
