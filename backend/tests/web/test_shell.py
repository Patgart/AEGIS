# SPDX-License-Identifier: AGPL-3.0-only
"""Same-origin shell delivery (``aegis.web.shell``, COORD-20261217-PO-011): strict CSP, cache
rules, and a navigation fallback that leaves API, health, fixture and asset paths alone."""

from __future__ import annotations

import json
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import Client

from aegis.api.problems import not_found, server_error
from aegis.web.shell import CONTENT_SECURITY_POLICY, IMMUTABLE, load_bundle, shell_urlpatterns
from apidev.urls import urlpatterns as apidev_urlpatterns

HOST = "aegis.example.test"
INDEX = b'<!doctype html><html lang="en"><head><script src="/appearance-init.js"></script>'
INDEX += b'<script type="module" src="/assets/index-AbC123.js"></script></head><body></body></html>'
BUNDLE = {
    "index.html": INDEX,
    "appearance-init.js": b"(function(){})();",
    "assets/index-AbC123.js": b"console.log(1);",
    "assets/index-AbC123.css": b"body{}",
    "THIRD-PARTY-NOTICES.txt": b"react MIT\n",
    "third-party-inventory.json": b'[{"name":"react","version":"19.3.1","license":"MIT"}]',
}


def write_bundle(root: Path, files: dict[str, bytes] = BUNDLE) -> Path:
    for name, data in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root


@pytest.fixture
def shell(tmp_path: Path, settings: Any) -> Iterator[Client]:
    """``apidev.urls`` plus the shell routes from a synthetic bundle, as the preview adds them."""
    settings.AEGIS_FRONTEND_DIR = str(write_bundle(tmp_path / "frontend"))
    module = types.ModuleType("tests.web.shell_urls_dynamic")
    module.urlpatterns = [*apidev_urlpatterns, *shell_urlpatterns()]  # type: ignore[attr-defined]
    module.handler404 = not_found  # type: ignore[attr-defined]
    module.handler500 = server_error  # type: ignore[attr-defined]
    sys.modules[module.__name__] = module
    settings.ROOT_URLCONF = module.__name__
    settings.ALLOWED_HOSTS = [HOST]
    try:
        yield Client(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https", raise_request_exception=False)
    finally:
        del sys.modules[module.__name__]


def is_shell(response: Any) -> bool:
    return bool(response.status_code == 200 and response.content == INDEX)


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/settings",
        "/settings/",
        "/domains",
        "/findings",
        "/reports",
        "/no-such-section",
        "/settings/deeper/still",
        "/Overview_2",
        "/settings?tab=appearance",
    ],
)
def test_navigation_paths_answer_with_the_shell(shell: Client, path: str) -> None:
    response = shell.get(path)
    assert is_shell(response)
    assert response["Content-Type"] == "text/html; charset=utf-8"
    assert response["Content-Security-Policy"] == CONTENT_SECURITY_POLICY
    assert response["Cache-Control"] == "no-cache"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["X-Frame-Options"] == "DENY"
    assert response["Cross-Origin-Resource-Policy"] == "same-origin"
    assert response["X-Request-ID"]


def test_the_policy_is_strict() -> None:
    directives = dict(d.strip().split(" ", 1) for d in CONTENT_SECURITY_POLICY.split(";"))
    assert directives["default-src"] == "'none'"
    for name in ("script-src", "style-src", "connect-src", "img-src", "font-src"):
        assert directives[name] == "'self'"
    assert directives["base-uri"] == "'none'"
    assert directives["frame-ancestors"] == "'none'"
    assert "unsafe" not in CONTENT_SECURITY_POLICY and "*" not in CONTENT_SECURITY_POLICY
    assert "http" not in CONTENT_SECURITY_POLICY and "data:" not in CONTENT_SECURITY_POLICY


@pytest.mark.parametrize(
    ("path", "content_type", "cache"),
    [
        ("/assets/index-AbC123.js", "text/javascript; charset=utf-8", IMMUTABLE),
        ("/assets/index-AbC123.css", "text/css; charset=utf-8", IMMUTABLE),
        ("/appearance-init.js", "text/javascript; charset=utf-8", "no-cache"),
        ("/THIRD-PARTY-NOTICES.txt", "text/plain; charset=utf-8", "no-cache"),
        ("/third-party-inventory.json", "application/json", "no-cache"),
    ],
)
def test_bundle_files_are_served_with_their_type_and_cache_rule(
    shell: Client, path: str, content_type: str, cache: str
) -> None:
    response = shell.get(path)
    assert response.status_code == 200
    assert response.content == BUNDLE[path.lstrip("/")]
    assert (response["Content-Type"], response["Cache-Control"]) == (content_type, cache)
    assert response["Content-Security-Policy"] == CONTENT_SECURITY_POLICY


@pytest.mark.parametrize(
    "path",
    [
        # Unknown API paths and unregistered (gated) protected endpoints stay API problems.
        "/api",
        "/api/",
        "/api/v1",
        "/api/v1/",
        "/api/v1/jobs/x",  # DEC-085: /api/v1/session is identity's (served)
        "/api/v1/jobs",
        "/api/v1/jobs/7d8b1a52-6a4e-4f0e-9a40-1f1f8c9b2f00",
        "/api/v2/meta",
        "/api/v1/meta/",
        "/api/settings",
        "/api/schema",
        "/api/v1/schema.json",
        # Missing assets are 404, never the HTML page.
        "/assets",
        "/assets/",
        "/assets/index-Missing.js",
        "/assets/missing",
        "/assets/x/y.css",
        "/favicon.ico",
        "/robots.txt",
        "/index.html",
        "/settings.json",
        "/main.tsx",
        # Health paths with extra segments, and fixture prefixes.
        "/livez/extra",
        "/readyz/x",
        "/__test__/boundary/session",
        "/__preview__/x",
        "/__anything",
        # Odd shapes.
        "/settings/../api/v1/session",
        "/%2e%2e/etc/passwd",
        "/a%20b",
        "/.vite/manifest.json",
        "/settings/x.y",
        "/settings//x",
    ],
)
def test_the_fallback_leaves_api_asset_health_and_fixture_paths_alone(
    shell: Client, path: str
) -> None:
    response = shell.get(path)
    assert response.status_code == 404
    assert response["Content-Type"] == "application/problem+json"
    body = json.loads(response.content)
    assert body["code"] == "not-found"
    assert b"<html" not in response.content


def test_registered_api_and_health_routes_are_unchanged(shell: Client) -> None:
    meta = shell.get("/api/v1/meta")
    assert meta.status_code == 200
    assert meta["Content-Type"] == "application/json"
    assert "Content-Security-Policy" not in meta
    livez = shell.get("/livez")
    assert livez.status_code == 200
    assert b"<html" not in livez.content
    readyz = shell.get("/readyz")
    assert b"<html" not in readyz.content


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete", "options"])
@pytest.mark.parametrize("path", ["/", "/settings", "/assets/index-AbC123.js"])
def test_only_get_and_head_are_allowed(shell: Client, method: str, path: str) -> None:
    response = getattr(shell, method)(path)
    assert response.status_code == 405
    assert response["Allow"] == "GET, HEAD"
    assert response.content == b""


def test_head_has_no_body_but_the_full_length(shell: Client) -> None:
    response = shell.head("/settings")
    assert response.status_code == 200
    assert response.content == b""
    assert response["Content-Length"] == str(len(INDEX))


def test_revalidation_answers_304(shell: Client) -> None:
    first = shell.get("/")
    again = shell.get("/settings", HTTP_IF_NONE_MATCH=first["ETag"])
    assert again.status_code == 304
    assert again.content == b""
    assert shell.get("/", HTTP_IF_NONE_MATCH='"other"').status_code == 200


def test_a_shell_route_sets_no_cookie(shell: Client) -> None:
    assert not shell.get("/settings").cookies


@pytest.mark.parametrize("path", ["/", "/settings", "/assets/index-AbC123.js"])
def test_default_and_development_routing_do_not_serve_the_shell(settings: Any, path: str) -> None:
    settings.ALLOWED_HOSTS = [HOST]
    client = Client(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https", raise_request_exception=False)
    for urlconf in ("aegis.urls", "apidev.urls"):
        settings.ROOT_URLCONF = urlconf
        assert client.get(path).status_code == 404


def test_the_routes_need_the_setting(settings: Any) -> None:
    settings.AEGIS_FRONTEND_DIR = None
    with pytest.raises(ImproperlyConfigured, match="AEGIS_FRONTEND_DIR is not set"):
        shell_urlpatterns()


def test_the_bundle_is_read_once_and_never_from_the_request_path(tmp_path: Path) -> None:
    bundle = load_bundle(write_bundle(tmp_path))
    assert sorted(bundle.files) == sorted(name for name in BUNDLE if name != "index.html")
    (tmp_path / "assets" / "index-AbC123.js").write_bytes(b"changed")
    assert bundle.files["assets/index-AbC123.js"].body == b"console.log(1);"


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"assets/index-AbC123.js.map": b"{}"}, "unexpected file type"),
        ({".vite/manifest.json": b"{}"}, "unexpected"),
        ({"assets/run.sh": b"#!/bin/sh"}, "unexpected file type"),
        ({"assets/.hidden.js": b""}, "unexpected"),
        ({"assets/sp ace.js": b""}, "unexpected"),
    ],
)
def test_unexpected_bundle_entries_refuse_start_up(
    tmp_path: Path, extra: dict[str, bytes], message: str
) -> None:
    write_bundle(tmp_path, {**BUNDLE, **extra})
    with pytest.raises(ImproperlyConfigured, match=message):
        load_bundle(tmp_path)


def test_a_link_in_the_bundle_refuses_start_up(tmp_path: Path) -> None:
    write_bundle(tmp_path)
    (tmp_path / "assets" / "link.js").symlink_to(tmp_path / "appearance-init.js")
    with pytest.raises(ImproperlyConfigured, match="link"):
        load_bundle(tmp_path)


def test_a_bundle_without_index_refuses_start_up(tmp_path: Path) -> None:
    write_bundle(tmp_path, {k: v for k, v in BUNDLE.items() if k != "index.html"})
    with pytest.raises(ImproperlyConfigured, match=r"no index\.html"):
        load_bundle(tmp_path)


def test_a_missing_directory_refuses_start_up(tmp_path: Path) -> None:
    with pytest.raises(ImproperlyConfigured, match="not a directory"):
        load_bundle(tmp_path / "absent")
