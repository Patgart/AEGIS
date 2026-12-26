# SPDX-License-Identifier: AGPL-3.0-only
"""The shipped source and the production settings stay free of schema tooling (F-028)."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SHIPPED = BACKEND / "src" / "aegis"  # the image copies this tree (deploy/image)
IDENTITY = BACKEND / "identity"  # and, since DEC-085, this one
SCHEMA_OR_DEV = {
    "drf_spectacular",
    "apidev",
    "tests",
    "yaml",
    "jsonschema",
    "uritemplate",
    "inflection",
    "pytest",
}


def imported_roots(source: Path) -> set[str]:
    tree = ast.parse(source.read_text())
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_shipped_source_imports_no_schema_or_dev_module() -> None:
    sources = [*SHIPPED.rglob("*.py"), *IDENTITY.rglob("*.py")]
    assert len(sources) > 20
    for source in sources:
        assert not imported_roots(source) & SCHEMA_OR_DEV, source


def test_production_settings_have_no_generator_and_only_identity_sessions() -> None:
    """DEC-085: identity's apps and its session middleware are the only additions; no schema
    generator, no authentication class, no other middleware."""
    # The module itself: the boundary tests' fixture (tests/api/conftest.py) removes the session
    # middleware from the live settings.
    import aegis.settings as settings

    assert settings.INSTALLED_APPS == [
        "aegis.ops",
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.sessions",
        "identity",
    ]
    assert [m for m in settings.MIDDLEWARE if "Session" in m or "Authentication" in m] == [
        "django.contrib.sessions.middleware.SessionMiddleware"
    ]
    assert settings.MIDDLEWARE[0] == "aegis.api.request_id.RequestIdMiddleware"
    assert "DEFAULT_SCHEMA_CLASS" not in settings.REST_FRAMEWORK
    assert settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] == []
    assert settings.REST_FRAMEWORK["URL_FORMAT_OVERRIDE"] is None


# DRF imports yaml, uritemplate and inflection opportunistically when they are installed
# (rest_framework.compat), so only the runtime-only install can show their absence; the
# runtime smoke check (apidev.runtime_smoke) does. Here, with the dev group installed, the
# generator and the schema declarations must still stay unloaded.
NOT_LOADED_IN_DEV = ("drf_spectacular", "jsonschema", "apidev.schema")


def test_runtime_settings_do_not_load_schema_tooling() -> None:
    """Start Django with ``apidev.settings`` in a fresh interpreter, serve meta, and confirm
    the generator was not imported, although it is installed here."""
    code = (
        "import os, sys, django;"
        "os.environ['DJANGO_SETTINGS_MODULE'] = 'apidev.settings';"
        "django.setup();"
        "from django.test import Client;"
        "r = Client(HTTP_HOST='aegis.example.test', HTTP_X_FORWARDED_PROTO='https')"
        ".get('/api/v1/meta');"
        "assert r.status_code == 200, r.status_code;"
        f"bad = sorted(m for m in sys.modules if m.startswith({NOT_LOADED_IN_DEV!r}));"
        "print(bad); assert not bad, bad"
    )
    env = {**os.environ, "PYTHONPATH": f"{BACKEND / 'src'}{os.pathsep}{BACKEND}"}
    env.pop("DJANGO_SETTINGS_MODULE", None)
    # Fixed code and the current interpreter; no external input.
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
