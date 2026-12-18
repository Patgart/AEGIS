# SPDX-License-Identifier: AGPL-3.0-only
"""F-023 behaviour on the real stack: 401 challenge and Django CSRF with strict Origin/Referer."""

import importlib.metadata as md

import pytest
from django.contrib.auth.models import User
from django.test import Client
from drf_spectacular.generators import SchemaGenerator
from openapi_spec_validator import OpenAPIV31SpecValidator

HOST = "aegis.example.test"
ORIGIN = f"https://{HOST}"
URL = "/api/v1/jobs/5d0c9a8e-6f1b-4f7e-8e43-2f9b6a1c0d11/cancel"


def test_versions() -> None:
    found = {p: md.version(p) for p in ("django", "djangorestframework", "drf-spectacular")}
    print(found)
    assert found == {
        "django": "6.1.4",
        "djangorestframework": "3.18.3",
        "drf-spectacular": "0.30.0",
    }


@pytest.fixture
def client(db: None) -> Client:
    client = Client(enforce_csrf_checks=True, HTTP_HOST=HOST)
    client.force_login(User.objects.create_user("probe-user"))
    return client


def token(client: Client) -> str:
    """The browser flow: GET /api/v1/session sets the CSRF cookie and returns the token."""
    response = client.get("/api/v1/session", secure=True)
    assert response.status_code == 200
    assert "csrftoken" in client.cookies
    return str(response.json()["csrf_token"])


def post(client: Client, **headers: str) -> tuple[int, dict[str, object]]:
    response = client.post(URL, secure=headers.pop("secure", "1") == "1", headers=headers)
    return response.status_code, response.json()


def test_public_meta_needs_no_session(db: None) -> None:
    response = Client(HTTP_HOST=HOST).get("/api/v1/meta", secure=True)
    assert response.status_code == 200
    assert "WWW-Authenticate" not in response


def test_unauthenticated_is_401_with_challenge(db: None) -> None:
    response = Client(HTTP_HOST=HOST).post(URL, secure=True)
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == 'AEGIS-Session realm="aegis"'
    assert response["Content-Type"] == "application/problem+json"
    assert response.json()["code"] == "unauthenticated"


def test_plain_drf_session_auth_would_answer_403(db: None, settings: object) -> None:
    """Why a challenge is needed: without authenticate_header DRF turns 401 into 403."""
    from rest_framework.authentication import SessionAuthentication

    assert SessionAuthentication().authenticate_header(None) is None  # type: ignore[arg-type]


def test_missing_token_is_csrf_failed(client: Client) -> None:
    token(client)
    status, body = post(client, Origin=ORIGIN)
    assert (status, body["code"]) == (403, "csrf-failed")
    assert "token missing" in str(body["detail"])


def test_cross_origin_is_csrf_failed(client: Client) -> None:
    status, body = post(client, X_CSRFToken=token(client), Origin="https://evil.example.net")
    assert (status, body["code"]) == (403, "csrf-failed")
    assert "Origin checking failed" in str(body["detail"])


def test_same_site_other_origin_is_csrf_failed(client: Client) -> None:
    status, body = post(client, X_CSRFToken=token(client), Origin=f"https://other.{HOST}")
    assert (status, body["code"]) == (403, "csrf-failed")
    assert "Origin checking failed" in str(body["detail"])


def test_no_origin_and_no_referer_over_https_is_csrf_failed(client: Client) -> None:
    status, body = post(client, X_CSRFToken=token(client))
    assert (status, body["code"]) == (403, "csrf-failed")
    assert "Referer checking failed - no Referer" in str(body["detail"])


def test_no_origin_with_cross_referer_is_csrf_failed(client: Client) -> None:
    status, body = post(client, X_CSRFToken=token(client), Referer="https://evil.example.net/x")
    assert (status, body["code"]) == (403, "csrf-failed")
    assert "Referer checking failed" in str(body["detail"])


def test_no_origin_with_http_referer_is_csrf_failed(client: Client) -> None:
    status, body = post(client, X_CSRFToken=token(client), Referer=f"http://{HOST}/settings")
    assert (status, body["code"]) == (403, "csrf-failed")
    assert "Referer checking failed" in str(body["detail"])


def test_same_origin_with_token_is_accepted(client: Client) -> None:
    status, body = post(client, X_CSRFToken=token(client), Origin=ORIGIN)
    assert status == 202
    assert body["href"] == URL.removesuffix("/cancel")


def test_https_referer_without_origin_is_accepted(client: Client) -> None:
    status, _ = post(client, X_CSRFToken=token(client), Referer=f"{ORIGIN}/jobs")
    assert status == 202


def test_drf_spectacular_emits_valid_openapi_3_1(db: None) -> None:
    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert schema["openapi"].startswith("3.1")
    assert [e.message for e in OpenAPIV31SpecValidator(schema).iter_errors()] == []
    assert {"/api/v1/meta", "/api/v1/jobs/{job_id}/cancel"} <= set(schema["paths"])
