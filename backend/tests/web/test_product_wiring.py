# SPDX-License-Identifier: AGPL-3.0-only
"""Default route configuration of the development candidate (COORD-20261219-PO-002).

Runs the production settings (``aegis.settings``) and URL configuration (``aegis.urls``) in a
fresh interpreter, as the app image does, so module-level wiring is exercised exactly once per
environment: the shell when ``AEGIS_FRONTEND_DIR`` is set, ``getApiMeta`` always, protected
operations never, and the metadata limiter chosen by ``AEGIS_PROXY_MODE``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.web.test_shell import write_bundle

BACKEND = Path(__file__).resolve().parents[2]
SECRET = "wiring-test-" + "k3y-" * 12  # synthetic, >= 50 characters

PROBE = r"""
import json
import django
from django.conf import settings
django.setup()
from django.test import Client
from django.urls import get_resolver
c = Client(HTTP_HOST="aegis.example.test", HTTP_X_FORWARDED_PROTO="https",
           raise_request_exception=False)
out = {"limiter": settings.AEGIS_API_META_APP_LIMITER,
       "routes": sorted(str(p.pattern) for p in get_resolver().url_patterns)}
for path in ("/", "/settings", "/appearance-init.js", "/api/v1/meta", "/api/v1/session",
             "/api/v1/jobs", "/api/v1/nope", "/assets/missing.js"):
    r = c.get(path)
    out[path] = [r.status_code, r.get("Content-Type"), r.get("Content-Security-Policy")]
out["/livez"] = Client(HTTP_HOST="aegis.example.test").get("/livez").status_code
print(json.dumps(out))
"""


def probe(extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("AEGIS_", "DJANGO_SETTINGS_MODULE"))
    }
    env |= {
        "DJANGO_SETTINGS_MODULE": "aegis.settings",
        "AEGIS_SECRET_KEY": SECRET,
        "AEGIS_ALLOWED_HOSTS": "aegis.example.test",
        "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND)]),
        # DEC-085: what the installer always renders for the app (identity's inputs).
        "AEGIS_PROXY_MODE": "integrated",
        "AEGIS_CLIENT_TRUST": "none",
        **extra,
    }
    return subprocess.run(
        [sys.executable, "-c", PROBE],
        capture_output=True,
        text=True,
        env=env,
        cwd=BACKEND,
        timeout=120,
        check=False,
    )


def result(extra: dict[str, str]) -> dict[str, Any]:
    done = probe(extra)
    assert done.returncode == 0, done.stderr
    data: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return data


def test_packaged_shell_meta_and_health(tmp_path: Path) -> None:
    out = result({"AEGIS_FRONTEND_DIR": str(write_bundle(tmp_path / "frontend"))})
    assert out["limiter"] is True  # integrated
    for path in ("/", "/settings"):
        status, ctype, csp = out[path]
        assert (status, ctype) == (200, "text/html; charset=utf-8")
        assert csp and "default-src 'none'" in csp
    assert out["/appearance-init.js"][0] == 200
    assert out["/api/v1/meta"][:2] == [200, "application/json"]
    # DEC-085: identity's getCurrentSession is served (401 without a session); jobs are not.
    assert out["/api/v1/session"][:2] == [401, "application/problem+json"]
    for path in ("/api/v1/jobs", "/api/v1/nope", "/assets/missing.js"):
        assert out[path][:2] == [404, "application/problem+json"], path
    assert out["/livez"] == 200


def test_without_frontend_dir_only_health_meta_and_identity_are_served() -> None:
    out = result({})
    assert out["routes"] == [
        "api/v1/auth/csrf",
        "api/v1/meta",
        "api/v1/session",
        "api/v1/session/second_factor",
        "api/v1/session/totp",
        "api/v1/session/totp/confirm",
        "api/v1/setup",
        "api/v1/setup/complete",
        "api/v1/setup/token",
        "livez",
        "readyz",
    ]
    assert out["/"][0] == 404
    assert out["/api/v1/meta"][0] == 200


@pytest.mark.parametrize(("mode", "limiter"), [("integrated", True), ("relay", False)])
def test_proxy_mode_selects_the_meta_limiter(mode: str, limiter: bool) -> None:
    assert result({"AEGIS_PROXY_MODE": mode})["limiter"] is limiter


@pytest.mark.parametrize("mode", ["", "Relay", "bogus"])
def test_invalid_proxy_mode_refuses_start(mode: str) -> None:
    # Empty counts as invalid, not absent: Compose always passes the installation's mode.
    done = probe({"AEGIS_PROXY_MODE": mode})
    assert done.returncode != 0
    assert "ImproperlyConfigured" in done.stderr


def test_missing_frontend_dir_refuses_start(tmp_path: Path) -> None:
    done = probe({"AEGIS_FRONTEND_DIR": str(tmp_path / "absent")})
    assert done.returncode != 0
    assert "ImproperlyConfigured" in done.stderr


def test_system_checks_load_the_bundle_before_serving(tmp_path: Path) -> None:
    """``aegis-serve`` runs ``manage.py serve_check`` before gunicorn; Django's system checks
    import the URL configuration, so a missing or unsafe bundle stops the container start."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AEGIS_", "DJANGO_"))}
    env |= {
        "DJANGO_SETTINGS_MODULE": "aegis.settings",
        "AEGIS_SECRET_KEY": SECRET,
        "AEGIS_FRONTEND_DIR": str(tmp_path / "absent"),
    }
    done = subprocess.run(
        [sys.executable, str(BACKEND / "manage.py"), "check"],
        capture_output=True,
        text=True,
        env=env,
        cwd=BACKEND,
        timeout=120,
        check=False,
    )
    assert done.returncode != 0
    assert "AEGIS_FRONTEND_DIR is not a directory" in done.stderr
    env["AEGIS_FRONTEND_DIR"] = str(write_bundle(tmp_path / "frontend"))
    ok = subprocess.run(
        [sys.executable, str(BACKEND / "manage.py"), "check"],
        capture_output=True,
        text=True,
        env=env,
        cwd=BACKEND,
        timeout=120,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
