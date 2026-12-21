# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I1 isolation (COORD-20261221-PO-001): with the product settings nothing of the
internal identity increment is installed, routed, migrated or copied into the image.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings as django_settings
from django.test import Client
from django.urls import Resolver404, resolve
from pytest_django import Settings as SettingsWrapper

from aegis.ops import state

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent


def test_product_settings_install_no_identity_app() -> None:
    assert django_settings.INSTALLED_APPS == ["aegis.ops"]
    assert django_settings.AUTH_USER_MODEL == "auth.User"  # Django's default, not identity.Account
    assert not apps.is_installed("identity")
    assert not apps.is_installed("django.contrib.auth")
    assert not apps.is_installed("django.contrib.sessions")
    assert not any("session" in m.lower() for m in django_settings.MIDDLEWARE)
    assert not hasattr(django_settings, "AEGIS_IDENTITY_KEYRING_DIR")


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/csrf",
        "/api/v1/setup",
        "/api/v1/setup/token",
        "/api/v1/setup/complete",
        "/api/v1/session",
        "/api/v1/session/second_factor",
        "/api/v1/session/totp",
        "/api/v1/session/totp/confirm",
    ],
)
def test_product_urls_do_not_route_identity_operations(
    path: str, settings: SettingsWrapper
) -> None:
    settings.ROOT_URLCONF = "aegis.urls"
    settings.ALLOWED_HOSTS = ["aegis.example.test"]
    with pytest.raises(Resolver404):
        resolve(path)
    client = Client(HTTP_HOST="aegis.example.test", HTTP_X_FORWARDED_PROTO="https")
    response = client.get(path)
    assert response.status_code == 404
    assert response.json()["code"] == "not-found"


def test_product_image_ships_no_migration_and_an_unchanged_manifest() -> None:
    assert state.artifact_migrations() == {}
    manifest = state.release_manifest()
    assert (manifest["migrations"], manifest["expand_safe"], manifest["non_atomic"]) == (
        [],
        [],
        [],
    )


def test_image_build_copies_neither_identity_nor_apidev() -> None:
    dockerfile = (REPO / "deploy/image/Dockerfile").read_text()
    copies = re.findall(r"^COPY .*$", dockerfile, flags=re.MULTILINE)
    assert any("src/aegis/" in line for line in copies)
    assert not any(re.search(r"\b(identity|apidev)\b", line) for line in copies)
    assert not (BACKEND / "src/aegis/identity").exists()


def test_k1_stays_out_of_the_product_lock() -> None:
    """I2 (COORD-20261221-PO-004): cryptography only in the separate hash-locked test
    environment, with exactly the wheels of the K1 probe the human owner approved."""
    lock = (BACKEND / "uv.lock").read_text()
    assert 'name = "cryptography"' not in lock and 'name = "cffi"' not in lock
    pins = (BACKEND / "identity_tests/k1-requirements.txt").read_text()
    probe = (REPO / "docs/architecture/wp-004-evidence/k1-probe/requirements.txt").read_text()

    def body(text: str) -> list[str]:
        return [line for line in text.splitlines() if not line.startswith("#")]

    assert body(pins) == body(probe)
    assert "cryptography==51.0.1" in pins and pins.count("--hash=sha256:") > 10
