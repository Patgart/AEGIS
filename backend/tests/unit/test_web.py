"""The built frontend is served at the API origin without shadowing API routes."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

INDEX = "<!doctype html><title>AEGIS</title><div id=root></div>"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(INDEX)
    (root / "assets" / "index-Ab12Cd34.js").write_text("console.log(1)")
    (root / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside dist")
    return root


@pytest.fixture
def client(dist: Path) -> Iterator[TestClient]:
    settings = Settings(
        db_host="127.0.0.1", db_port=1, db_connect_timeout_seconds=1, frontend_dist_dir=dist
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_root_serves_index_with_revalidation_and_csp(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert r.text == INDEX
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-cache"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_fingerprinted_assets_are_immutable(client: TestClient) -> None:
    r = client.get("/assets/index-Ab12Cd34.js")
    assert r.status_code == 200
    assert "immutable" in r.headers["cache-control"]
    assert client.get("/favicon.svg").headers["cache-control"] == "no-cache"


def test_client_routes_get_the_shell_but_missing_files_are_404(client: TestClient) -> None:
    assert client.get("/tenants/abc/domains").text == INDEX
    assert client.get("/assets/missing-0000.js").status_code == 404


@pytest.mark.parametrize("path", ["/api/v1/unknown", "/api", "/health/unknown", "/api/v1/"])
def test_api_and_health_paths_never_fall_back_to_the_ui(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_api_routes_take_precedence(client: TestClient) -> None:
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/api/v1/session").status_code in (401, 503)
    assert client.get("/api/v1/openapi.json").json()["info"]["title"] == "AEGIS API"


@pytest.mark.parametrize(
    "path", ["/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"]
)
def test_paths_cannot_escape_the_build_directory(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert "outside dist" not in r.text


def test_ui_routes_are_not_in_the_openapi_contract(client: TestClient) -> None:
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    assert "/" not in paths and "/{path}" not in paths


def test_no_ui_without_a_build_directory() -> None:
    settings = Settings(db_host="127.0.0.1", db_port=1, db_connect_timeout_seconds=1)
    with TestClient(create_app(settings)) as c:
        assert c.get("/").status_code == 404


def test_missing_build_directory_fails_at_startup(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_app(Settings(frontend_dist_dir=tmp_path / "nope"))
