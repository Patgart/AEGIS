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
    assert not any(re.search(r"\b(identity\w*|apidev)\b", line) for line in copies)
    assert not (BACKEND / "src/aegis/identity").exists()


def _pins(text: str) -> dict[tuple[str, str], set[str]]:
    """Requirement name/version and its sha256 hashes, from a hash-locked requirements file or
    the ``[[package]]`` entries of ``uv.lock``."""
    found: dict[tuple[str, str], set[str]] = {}
    current: tuple[str, str] | None = None
    for line in text.splitlines():
        pin = re.match(r"^([a-z0-9_.-]+)==([^ ;\\]+)", line)
        if pin:
            current = (pin.group(1), pin.group(2))
            found[current] = set()
        if current is not None:
            found[current].update(re.findall(r"sha256:([0-9a-f]{64})", line))
    return found


def _lock_hashes(lock: str, name: str) -> tuple[str, set[str]]:
    block = re.search(
        rf'\[\[package\]\]\nname = "{name}"\nversion = "([^"]+)"\n(.*?)(?=\n\[\[package\]\]|\Z)',
        lock,
        flags=re.DOTALL,
    )
    assert block is not None, f"{name} not in the lock"
    return block.group(1), set(re.findall(r"sha256:([0-9a-f]{64})", block.group(2)))


def test_k1_runtime_pin_is_the_approved_wheel_set() -> None:
    """PO-014 (DEC-029, DR-19): cryptography is in the product runtime lock at exactly the
    approved version, and every artifact hash the lock admits for the K1 closure (cryptography,
    cffi, pycparser) is one of the hashes the human owner approved with the K1 probe."""
    lock = (BACKEND / "uv.lock").read_text()
    approved = _pins((BACKEND / "identity_tests/k1-requirements.txt").read_text())
    probe = (REPO / "docs/architecture/wp-004-evidence/k1-probe/requirements.txt").read_text()

    def body(text: str) -> list[str]:
        return [line for line in text.splitlines() if not line.startswith("#")]

    assert body((BACKEND / "identity_tests/k1-requirements.txt").read_text()) == body(probe)
    assert set(approved) == {("cffi", "2.1.1"), ("cryptography", "51.0.1"), ("pycparser", "3.12")}
    for (name, version), hashes in approved.items():
        locked_version, locked = _lock_hashes(lock, name)
        assert locked_version == version, (name, locked_version)
        assert locked and locked <= hashes, f"{name}: lock admits an unapproved artifact"
    pyproject = (BACKEND / "pyproject.toml").read_text()
    assert '"cryptography==51.0.1"' in pyproject
