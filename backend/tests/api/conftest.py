# SPDX-License-Identifier: AGPL-3.0-only
"""API tests run on the production settings (``tests.settings``) with the test URL
configuration, the test host, and HTTPS as Caddy reports it (``X-Forwarded-Proto``)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from django.core.cache import cache
from django.test import Client

HOST = "aegis.example.test"
SESSION_MIDDLEWARE = "django.contrib.sessions.middleware.SessionMiddleware"


@pytest.fixture(autouse=True)
def api_settings(settings: Any) -> Iterator[Any]:
    settings.ROOT_URLCONF = "tests.api.urls"
    settings.ALLOWED_HOSTS = [HOST]
    # The synthetic boundary world (``boundary_fixtures``) resolves its own fixed session values
    # from the session cookie. Since DEC-085 the product settings also run identity's session
    # middleware, which treats such a value as an unknown session and expires the cookie; the
    # boundary tests exercise ADR-014's order of checks, not identity's sessions, so they run
    # without it (identity's sessions are tested in identity_tests and section 88).
    settings.MIDDLEWARE = [m for m in settings.MIDDLEWARE if m != SESSION_MIDDLEWARE]
    cache.clear()  # throttle history
    yield settings
    cache.clear()


def https_client(**extra: str | bool) -> Client:
    return Client(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https", **extra)  # type: ignore[arg-type]


@pytest.fixture
def client() -> Client:
    return https_client(raise_request_exception=False)
