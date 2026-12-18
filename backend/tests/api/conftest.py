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


@pytest.fixture(autouse=True)
def api_settings(settings: Any) -> Iterator[Any]:
    settings.ROOT_URLCONF = "tests.api.urls"
    settings.ALLOWED_HOSTS = [HOST]
    cache.clear()  # throttle history
    yield settings
    cache.clear()


def https_client(**extra: str | bool) -> Client:
    return Client(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https", **extra)  # type: ignore[arg-type]


@pytest.fixture
def client() -> Client:
    return https_client(raise_request_exception=False)
