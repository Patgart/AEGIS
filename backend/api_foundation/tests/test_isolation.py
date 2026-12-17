# SPDX-License-Identifier: AGPL-3.0-only
"""The foundation stays out of the product runtime, and its own runtime code stays free
of schema tooling (F-028)."""

from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

FOUNDATION = Path(__file__).resolve().parents[1]
BACKEND = FOUNDATION.parent
RUNTIME_PACKAGES = ("aegis_api",)
SCHEMA_ONLY_MODULES = {"drf_spectacular", "schema_tools", "yaml", "jsonschema", "uritemplate"}


def imported_roots(source: Path) -> set[str]:
    tree = ast.parse(source.read_text())
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_product_lock_has_no_api_framework() -> None:
    lock = tomllib.loads((BACKEND / "uv.lock").read_text())
    names = {p["name"] for p in lock["package"]}
    assert not names & {"djangorestframework", "drf-spectacular"}


def test_product_code_does_not_import_the_foundation() -> None:
    for source in (BACKEND / "src").rglob("*.py"):
        assert not imported_roots(source) & {"aegis_api", "rest_framework", "harness"}, source


def test_runtime_code_imports_no_schema_tooling() -> None:
    for package in RUNTIME_PACKAGES:
        for source in (FOUNDATION / package).rglob("*.py"):
            assert not imported_roots(source) & SCHEMA_ONLY_MODULES, source


# DRF imports yaml, uritemplate and inflection opportunistically when they are installed
# (rest_framework.compat), so only the runtime-only install can show their absence; the
# runtime smoke check (harness.runtime_smoke) does. Here, with the dev groups installed,
# the generator and the schema declarations must still stay unloaded.
NOT_LOADED_IN_DEV = ("drf_spectacular", "schema_tools", "jsonschema")


def test_runtime_settings_do_not_load_schema_tooling() -> None:
    """Start Django with the runtime settings in a fresh interpreter, serve meta, and
    confirm the generator was not imported, although it is installed here."""
    code = (
        "import os, sys, django;"
        "os.environ['DJANGO_SETTINGS_MODULE'] = 'harness.runtime_settings';"
        "django.setup();"
        "from django.test import Client;"
        "r = Client(HTTP_HOST='aegis.example.test').get('/api/v1/meta');"
        "assert r.status_code == 200, r.status_code;"
        f"bad = sorted(m for m in sys.modules if m.split('.')[0] in {NOT_LOADED_IN_DEV!r});"
        "print(bad); assert not bad, bad"
    )
    # Fixed code and the current interpreter; no external input.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=FOUNDATION, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_foundation_settings_issue_no_sessions() -> None:
    from django.conf import settings

    assert "django.contrib.sessions" not in settings.INSTALLED_APPS
    assert not any("Session" in m for m in settings.MIDDLEWARE)
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.dummy"
    assert "drf_spectacular" not in settings.INSTALLED_APPS
