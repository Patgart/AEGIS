# SPDX-License-Identifier: AGPL-3.0-only
"""Problem responses: RFC 9457 shape, stable codes, request IDs, no internals."""

from __future__ import annotations

import json
from typing import Any

import pytest
from django.http import HttpResponse
from django.http.response import HttpResponseBase
from django.test import Client

from tests.contract import problem_errors

HOST = "aegis.example.test"


@pytest.fixture
def client() -> Client:
    return Client(HTTP_HOST=HOST, raise_request_exception=False)


def check_problem(response: HttpResponseBase, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response["Content-Type"] == "application/problem+json"
    assert isinstance(response, HttpResponse)
    body: dict[str, Any] = json.loads(response.content)
    assert problem_errors(body) == []
    assert body["type"] == f"urn:aegis:problem:{code}"
    assert (body["status"], body["code"]) == (status, code)
    assert body["request_id"] == response["X-Request-ID"]
    return body


def test_unauthenticated_gets_401_with_the_private_challenge(client: Client) -> None:
    response = client.get("/__harness__/protected")
    check_problem(response, 401, "unauthenticated")
    assert response["WWW-Authenticate"] == 'AEGIS-Session realm="aegis"'


def test_unknown_url_is_a_problem_not_html(client: Client) -> None:
    check_problem(client.get("/api/v1/nothing-here"), 404, "not-found")


def test_method_not_allowed_names_the_allowed_methods(client: Client) -> None:
    response = client.post("/api/v1/meta", data="{}", content_type="application/json")
    check_problem(response, 405, "method-not-allowed")
    assert "GET" in response["Allow"]


def test_not_acceptable(client: Client) -> None:
    check_problem(client.get("/api/v1/meta", HTTP_ACCEPT="text/html"), 406, "not-acceptable")


def test_server_errors_carry_no_internals(client: Client) -> None:
    response = client.get("/__harness__/boom")
    body = check_problem(response, 500, "internal-error")
    text = response.content.decode()
    for leak in ("RuntimeError", "secret-path", "Traceback", "synthetic failure"):
        assert leak not in text
    assert set(body) == {"type", "title", "status", "code", "request_id"}


def test_request_ids_are_server_generated_and_unique(client: Client) -> None:
    ids = {client.get("/api/v1/meta", HTTP_X_REQUEST_ID="forged")["X-Request-ID"] for _ in range(5)}
    assert len(ids) == 5 and "forged" not in ids
    assert all(len(i) == 32 for i in ids)
