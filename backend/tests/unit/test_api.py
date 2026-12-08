from __future__ import annotations

import time
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    # Port 1 on loopback refuses connections immediately: a database that is down.
    settings = Settings(db_host="127.0.0.1", db_port=1, db_connect_timeout_seconds=1)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_liveness_is_independent_of_database(client: TestClient) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_fails_closed_and_generically_when_database_is_down(client: TestClient) -> None:
    started = time.monotonic()
    response = client.get("/health/ready")
    assert time.monotonic() - started < 5
    assert response.status_code == 503
    # No hostnames, driver errors or revisions are disclosed to the caller.
    assert response.json() == {"status": "not_ready"}


def test_request_id_is_generated_when_absent(client: TestClient) -> None:
    response = client.get("/health/live")
    assert uuid.UUID(response.headers["X-Request-ID"])


def test_safe_request_id_is_propagated(client: TestClient) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "corr-1234abcd"})
    assert response.headers["X-Request-ID"] == "corr-1234abcd"


@pytest.mark.parametrize("bad", ["short", "has space in it", "x" * 65, "evil\u2028line-break-1"])
def test_unsafe_request_id_is_replaced(client: TestClient, bad: str) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": bad.encode("utf-8")})
    assert response.headers["X-Request-ID"] != bad
    assert uuid.UUID(response.headers["X-Request-ID"])


def test_unknown_route_uses_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "corr-1234abcd"})
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "request_id": "corr-1234abcd"}
    }


def test_method_not_allowed_uses_error_envelope(client: TestClient) -> None:
    response = client.post("/health/live")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_openapi_is_served_under_v1_and_docs_ui_is_off(client: TestClient) -> None:
    assert client.get("/api/v1/openapi.json").status_code == 200
    assert client.get("/api/v1/docs").status_code == 404
    assert client.get("/docs").status_code == 404
