# SPDX-License-Identifier: AGPL-3.0-only
"""The foundation stays out of the product runtime until the PO adopts it."""

from __future__ import annotations

import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def test_product_lock_has_no_api_framework() -> None:
    lock = tomllib.loads((BACKEND / "uv.lock").read_text())
    names = {p["name"] for p in lock["package"]}
    assert not names & {"djangorestframework", "drf-spectacular"}


def test_product_code_does_not_import_the_foundation() -> None:
    for source in (BACKEND / "src").rglob("*.py"):
        text = source.read_text()
        for module in ("aegis_api", "rest_framework", "drf_spectacular", "harness"):
            assert f"import {module}" not in text, source
            assert f"from {module}" not in text, source


def test_foundation_settings_issue_no_sessions() -> None:
    from django.conf import settings

    assert "django.contrib.sessions" not in settings.INSTALLED_APPS
    assert not any("Session" in m for m in settings.MIDDLEWARE)
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.dummy"
