# SPDX-License-Identifier: AGPL-3.0-only
"""Served set and preserved WP-002 behaviour (COORD-20261217-PO-004).

``getApiMeta`` and, since DEC-085, the reviewed identity operations of the staged revision 6
contract are served; jobs and schema URLs are unavailable; health endpoints and HTTPS handling
are as in WP-002, apart from the added ``X-Request-ID`` and readiness's ``identity`` member.
"""

from __future__ import annotations

import json

import pytest
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver

from tests.api.conftest import HOST, https_client

GATED_OR_SCHEMA = (
    ("get", "/api/v1/jobs"),
    ("get", "/api/v1/jobs/0f8fad5b-d9cb-469f-a165-70867728950e"),
    ("post", "/api/v1/jobs/0f8fad5b-d9cb-469f-a165-70867728950e/cancel"),
    ("get", "/api/v1/schema"),
    ("get", "/api/v1/schema/"),
    ("get", "/api/v1/openapi.json"),
    ("get", "/api/v1/openapi.yaml"),
    ("get", "/api/schema/"),
    ("get", "/api/docs/"),
    ("get", "/api/v1/"),
    ("get", "/api/v1/meta/"),
    ("get", "/api/v2/meta"),
)


def routes(urlconf: str) -> set[str]:
    def walk(patterns: list[URLPattern | URLResolver], prefix: str) -> set[str]:
        out: set[str] = set()
        for p in patterns:
            if isinstance(p, URLResolver):
                out |= walk(p.url_patterns, prefix + str(p.pattern))
            else:
                out.add(prefix + str(p.pattern))
        return out

    return walk(get_resolver(urlconf).url_patterns, "")


SERVED = {
    "livez",
    "readyz",
    "api/v1/meta",
    # DEC-085: identity (staged revision 6)
    "api/v1/auth/csrf",
    "api/v1/setup",
    "api/v1/setup/token",
    "api/v1/setup/complete",
    "api/v1/session",
    "api/v1/session/second_factor",
    "api/v1/session/totp",
    "api/v1/session/totp/confirm",
}


def test_production_urls_register_health_meta_and_identity_only() -> None:
    # COORD-20261219-PO-002: the public metadata route is part of the default route
    # configuration; DEC-085 adds identity's operations; jobs stay unregistered. Shell routes
    # appear only when AEGIS_FRONTEND_DIR is set (tests/web/test_product_wiring.py).
    assert routes("aegis.urls") == SERVED


def test_apidev_serves_exactly_the_production_set() -> None:
    assert routes("apidev.urls") == SERVED


@pytest.mark.parametrize(("method", "path"), GATED_OR_SCHEMA)
def test_gated_and_schema_urls_are_unavailable(client: Client, method: str, path: str) -> None:
    response = getattr(client, method)(path)
    assert response.status_code == 404
    assert response["Content-Type"] == "application/problem+json"
    assert json.loads(response.content)["code"] == "not-found"


def test_meta_is_served_by_the_production_urls(settings: object) -> None:
    settings.ROOT_URLCONF = "aegis.urls"  # type: ignore[attr-defined]
    response = https_client().get("/api/v1/meta")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"


@pytest.mark.parametrize("urlconf", ["aegis.urls", "apidev.urls"])
def test_health_endpoints_are_preserved(settings: object, urlconf: str) -> None:
    settings.ROOT_URLCONF = urlconf  # type: ignore[attr-defined]
    plain = Client(HTTP_HOST=HOST)  # container-local probes use plain HTTP
    live = plain.get("/livez")
    assert (live.status_code, live.json()) == (200, {"status": "alive"})
    ready = plain.get("/readyz")
    assert ready.status_code == 503
    body = ready.json()
    assert {k: body[k] for k in ("status", "reasons")} == {
        "status": "not-ready",
        "reasons": ["no database configured"],
    }
    # DEC-085: identity's readiness member (no proxy peer configured here: unavailable)
    assert body["identity"]["state"] == "unavailable"
    assert live["Content-Type"] == ready["Content-Type"] == "application/json"
    assert len(live["X-Request-ID"]) == 32


def test_api_requests_over_plain_http_are_redirected_to_https() -> None:
    response = Client(HTTP_HOST=HOST).get("/api/v1/meta")
    assert response.status_code == 301
    assert response["Location"] == f"https://{HOST}/api/v1/meta"
    assert len(response["X-Request-ID"]) == 32


def test_unknown_hosts_are_refused() -> None:
    response = Client(HTTP_HOST="other.example", HTTP_X_FORWARDED_PROTO="https").get("/api/v1/meta")
    assert response.status_code == 400
