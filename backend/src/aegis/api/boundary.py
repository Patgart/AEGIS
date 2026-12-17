# SPDX-License-Identifier: AGPL-3.0-only
"""Same-origin authentication boundary building blocks (ADR-014). Not registered.

Shipped in the image but used by no registered operation and by no setting: session
issuance, expiry and revocation are WP-004 (DEC-029) and the protected operations are
gated. What is here is the part ADR-014 fixes for every protected operation:

- ``SessionBoundaryAuthentication``: the authentication step. Without a valid session the
  request is 401 ``unauthenticated`` with ``WWW-Authenticate: AEGIS-Session realm="aegis"``.
  With one, an unsafe method must pass ``enforce_unsafe_request`` and then
  ``enforce_json_body`` before any permission check runs (order: authentication, csrf,
  body media type, permission, visibility). How a
  session cookie maps to a principal is abstract (``resolve_session``) and belongs to WP-004.
- ``enforce_unsafe_request``: Django's ``CsrfViewMiddleware`` checks (Origin, or without
  Origin an HTTPS Referer on the trusted origin, then the token) with the ``X-CSRFToken``
  header as the only token source (a ``csrfmiddlewaretoken`` form field is never used),
  plus Fetch Metadata as an additional check only: ``Sec-Fetch-Site`` other than
  ``same-origin`` is refused, its absence is not a failure. Every failure is 403
  ``csrf-failed``; only a bounded reason code and the request ID are logged.
- ``enforce_json_body``: after CSRF and before permissions, an unsafe request with a
  non-empty body that is not ``application/json`` is 415 ``unsupported-media-type``,
  decided from the headers whether or not the handler reads the body.
- ``ProtectedAPIView``: ``Cache-Control: no-store`` on every response of a protected
  operation, errors included.

Requests that are not HTTPS never reach a view: ``SECURE_SSL_REDIRECT`` redirects them
first, so the Referer rule "without Origin the request must be HTTPS" holds.
"""

from __future__ import annotations

import copy
import logging
from typing import Any

from django.conf import settings
from django.http import HttpRequest, QueryDict
from django.middleware.csrf import CsrfViewMiddleware
from django.utils.datastructures import MultiValueDict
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
    """Django's checks, returning the failure reason instead of a 403 page (and without
    Django's own log line, which would carry the reason text)."""

    def _reject(self, request: HttpRequest, reason: str) -> Any:
        return reason


def _unused_response(request: HttpRequest) -> Any:  # pragma: no cover - never called
    return None


# Bounded reason codes for the log (F-034). Django's reason text can carry the rejected
# Origin or the full Referer, so only these codes are ever logged, with the request ID.
_DJANGO_REASONS: tuple[tuple[str, str], ...] = (
    ("Origin checking failed", "origin-mismatch"),
    ("Referer checking failed - no Referer", "referer-missing"),
    ("Referer checking failed - Referer is malformed", "referer-malformed"),
    ("Referer checking failed - Referer is insecure", "referer-insecure"),
    ("Referer checking failed", "referer-mismatch"),
    ("CSRF cookie not set", "cookie-missing"),
    ("CSRF cookie", "cookie-invalid"),
    ("CSRF token missing", "token-missing"),
    ("CSRF token", "token-invalid"),
)
REASON_CODES = frozenset(
    {code for _, code in _DJANGO_REASONS}
    | {"token-header-missing", "fetch-site-not-same-origin", "other"}
)


def reason_code(django_reason: str) -> str:
    return next(
        (code for prefix, code in _DJANGO_REASONS if django_reason.startswith(prefix)), "other"
    )


def _csrf_failed(request: Request, code: str) -> ProblemError:
    logger.warning("csrf-failed reason=%s request_id=%s", code, request_id_of(request._request))
    return ProblemError(403, "csrf-failed", CSRF_DETAIL)


def _header_only_view(request: HttpRequest) -> HttpRequest:
    """A shallow copy of the request whose form data is empty, so that Django's token
    check can only use the ``X-CSRFToken`` header (F-033). Django prefers a POST form field
    ``csrfmiddlewaretoken`` over the header; ADR-014 allows only the header. The original
    request and its unread body are untouched."""
    view = copy.copy(request)
    view._post = QueryDict()  # type: ignore[attr-defined]
    view._files = MultiValueDict()  # type: ignore[attr-defined]
    return view


def enforce_unsafe_request(request: Request) -> None:
    """Raise 403 ``csrf-failed`` unless an unsafe request passes every ADR-014 condition:
    the ``X-CSRFToken`` header (the only token source) matching the CSRF cookie, a trusted
    Origin or, without Origin, an HTTPS Referer on the trusted origin, and, if sent,
    ``Sec-Fetch-Site: same-origin``."""
    if request.method in SAFE_METHODS:
        return
    django_request: HttpRequest = request._request
    if not django_request.META.get(settings.CSRF_HEADER_NAME):
        raise _csrf_failed(request, "token-header-missing")
    view = _header_only_view(django_request)
    check = _CsrfCheck(_unused_response)
    check.process_request(view)  # reads the CSRF cookie into META
    rejected = check.process_view(view, _unused_response, (), {})
    if rejected is not None:
        raise _csrf_failed(request, reason_code(str(rejected)))
    site = django_request.META.get("HTTP_SEC_FETCH_SITE")
    if site is not None and site != "same-origin":
        raise _csrf_failed(request, "fetch-site-not-same-origin")


JSON_MEDIA_TYPE = "application/json"


def _body_is_empty(request: HttpRequest) -> bool:
    """Decided from the headers alone, before and without any parser: a body is present
    when ``Content-Length`` is not zero or a transfer coding is announced."""
    if request.META.get("HTTP_TRANSFER_ENCODING"):
        return False
    length = request.META.get("CONTENT_LENGTH") or "0"
    return length.strip() in ("", "0")


def enforce_json_body(request: Request) -> None:
    """Raise 415 ``unsupported-media-type`` for an unsafe request with a non-empty body
    that is not ``application/json`` (ADR-014: plain HTML forms cannot reach the API).
    Checked for every protected unsafe request, also when the handler never reads the body,
    because DRF selects a parser only when ``request.data`` is accessed. Empty bodies pass
    whatever their declared type."""
    if request.method in SAFE_METHODS:
        return
    django_request: HttpRequest = request._request
    if _body_is_empty(django_request):
        return
    media_type = django_request.META.get("CONTENT_TYPE", "").split(";")[0].strip().lower()
    if media_type != JSON_MEDIA_TYPE:
        raise ProblemError(415, "unsupported-media-type")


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
        enforce_unsafe_request(request)  # csrf, before any permission check
        enforce_json_body(request)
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
