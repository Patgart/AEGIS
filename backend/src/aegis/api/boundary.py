# SPDX-License-Identifier: AGPL-3.0-only
"""Same-origin authentication boundary building blocks (ADR-014). Not registered.

Shipped in the image but used by no registered operation and by no setting: session
issuance, expiry and revocation are WP-004 (DEC-029) and the protected operations are
gated. What is here is the part ADR-014 fixes for every protected operation:

- ``SessionBoundaryAuthentication``: the authentication step. Without a valid session the
  request is 401 ``unauthenticated`` with ``WWW-Authenticate: AEGIS-Session realm="aegis"``.
  With one, an unsafe method must pass ``enforce_unsafe_request`` before any permission
  check runs (evaluation order: authentication, csrf, permission, visibility). How a
  session cookie maps to a principal is abstract (``resolve_session``) and belongs to WP-004.
- ``enforce_unsafe_request``: Django's ``CsrfViewMiddleware`` checks (token, then Origin, or
  without Origin an HTTPS Referer on the trusted origin) plus Fetch Metadata as an
  additional check only: ``Sec-Fetch-Site`` other than ``same-origin`` is refused, its
  absence is not a failure. Every failure is 403 ``csrf-failed``; the reason is logged,
  never returned.
- ``ProtectedAPIView``: ``Cache-Control: no-store`` on every response of a protected
  operation, errors included.

Requests that are not HTTPS never reach a view: ``SECURE_SSL_REDIRECT`` redirects them
first, so the Referer rule "without Origin the request must be HTTPS" holds.
"""

from __future__ import annotations

import logging
from typing import Any

from django.http import HttpRequest
from django.middleware.csrf import CsrfViewMiddleware
from rest_framework.authentication import BaseAuthentication
from rest_framework.request import Request
from rest_framework.response import Response

from aegis.api.problems import CHALLENGE, ProblemError
from aegis.api.request_id import request_id_of
from aegis.api.views import StrictAPIView

logger = logging.getLogger(__name__)

SESSION_COOKIE = "__Host-aegis_session"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
CSRF_DETAIL = "Reload the page and try again."


class _CsrfCheck(CsrfViewMiddleware):
    """Django's checks, returning the failure reason instead of a 403 page."""

    def _reject(self, request: HttpRequest, reason: str) -> Any:
        return reason


def _unused_response(request: HttpRequest) -> Any:  # pragma: no cover - never called
    return None


def enforce_unsafe_request(request: Request) -> None:
    """Raise 403 ``csrf-failed`` unless an unsafe request passes every ADR-014 condition."""
    if request.method in SAFE_METHODS:
        return
    django_request: HttpRequest = request._request
    check = _CsrfCheck(_unused_response)
    check.process_request(django_request)  # reads the CSRF cookie into META
    rejected = check.process_view(django_request, _unused_response, (), {})
    reason = None if rejected is None else str(rejected)
    if reason is None:
        site = django_request.META.get("HTTP_SEC_FETCH_SITE")
        if site is not None and site != "same-origin":
            reason = f"Sec-Fetch-Site is {site!r}"
    if reason is not None:
        logger.warning("csrf-failed request_id=%s: %s", request_id_of(django_request), reason)
        raise ProblemError(403, "csrf-failed", CSRF_DETAIL)


class SessionBoundaryAuthentication(BaseAuthentication):
    """The session step of every protected operation. WP-004 supplies ``resolve_session``."""

    def resolve_session(self, request: Request) -> Any | None:
        """The authenticated principal for the session cookie, or None. The principal
        object must have ``is_authenticated = True``."""
        raise NotImplementedError("session handling belongs to WP-004 (DEC-029)")

    def authenticate(self, request: Request) -> tuple[Any, None] | None:
        principal = self.resolve_session(request)
        if principal is None:
            return None  # IsAuthenticated then answers 401 with the challenge
        enforce_unsafe_request(request)
        return principal, None

    def authenticate_header(self, request: Request) -> str:
        return CHALLENGE


class ProtectedAPIView(StrictAPIView):
    """Base of protected operations: authenticated responses are never stored."""

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response
