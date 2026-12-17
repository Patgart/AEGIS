# SPDX-License-Identifier: AGPL-3.0-only
"""The version-only meta response."""

from __future__ import annotations

from django.test import Client

from tests.contract import schema_errors, spec


def test_meta_matches_the_contract_example_and_schema() -> None:
    response = Client(HTTP_HOST="aegis.example.test").get("/api/v1/meta")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert response["X-Request-ID"]
    body = response.json()
    ok = spec()["paths"]["/api/v1/meta"]["get"]["responses"]["200"]["content"]["application/json"]
    assert schema_errors(ok["schema"], body) == []
    assert body == ok["example"]


def test_meta_discloses_nothing_about_the_installation() -> None:
    response = Client(HTTP_HOST="aegis.example.test").get("/api/v1/meta")
    assert set(response.json()) == {"api_version", "supported_versions", "deprecated_versions"}
    for header in ("Server", "X-Powered-By", "Set-Cookie"):
        assert header not in response


def test_meta_needs_no_session_or_csrf() -> None:
    client = Client(HTTP_HOST="aegis.example.test", enforce_csrf_checks=True)
    assert client.get("/api/v1/meta").status_code == 200
    assert not client.cookies
