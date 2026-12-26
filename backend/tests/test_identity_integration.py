# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 product integration (DEC-085, COORD-20261226-PO-004): the product settings install
identity, the product URL configuration routes exactly the reviewed identity operations of the
staged revision 6 contract, the release manifest names exactly identity's migrations through
``identity.0005`` and the image ships ``identity`` but not the development package ``apidev``.

Until DEC-085 this module asserted the opposite (WP-004 I1 isolation, COORD-20261221-PO-001).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings as django_settings
from django.urls import Resolver404, resolve
from pytest_django import Settings as SettingsWrapper

from aegis.ops import state

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent

IDENTITY_ROUTES = {
    "/api/v1/auth/csrf": "identity-auth-csrf",
    "/api/v1/setup": "identity-setup-state",
    "/api/v1/setup/token": "identity-setup-token",
    "/api/v1/setup/complete": "identity-setup-complete",
    "/api/v1/session": "identity-session",
    "/api/v1/session/second_factor": "identity-second-factor",
    "/api/v1/session/totp": "identity-totp-start",
    "/api/v1/session/totp/confirm": "identity-totp-confirm",
}


def test_product_settings_install_identity() -> None:
    assert django_settings.INSTALLED_APPS == [
        "aegis.ops",
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.sessions",
        "identity",
    ]
    assert django_settings.AUTH_USER_MODEL == "identity.Account"
    assert apps.is_installed("identity")
    assert django_settings.SESSION_ENGINE == "identity.sessionstore"
    assert django_settings.IDENTITY_LEGACY_SESSION_CONTROL is False
    assert django_settings.SESSION_COOKIE_NAME == "__Host-aegis_session"
    assert (django_settings.SESSION_COOKIE_SECURE, django_settings.SESSION_COOKIE_HTTPONLY) == (
        True,
        True,
    )
    assert django_settings.MIDDLEWARE[:3] == [
        "aegis.api.request_id.RequestIdMiddleware",
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
    ]
    # No authentication class: protected operations stay unregistered (jobs, DEC-085).
    assert django_settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] == []


@pytest.mark.parametrize(("path", "name"), sorted(IDENTITY_ROUTES.items()))
def test_product_urls_route_the_reviewed_identity_operations(
    path: str, name: str, settings: SettingsWrapper
) -> None:
    settings.ROOT_URLCONF = "aegis.urls"
    assert resolve(path).url_name == name


@pytest.mark.parametrize("path", ["/api/v1/jobs", "/api/v1/jobs/x", "/api/v1/jobs/x/cancel"])
def test_product_urls_do_not_route_jobs(path: str, settings: SettingsWrapper) -> None:
    settings.ROOT_URLCONF = "aegis.urls"
    with pytest.raises(Resolver404):
        resolve(path)


def test_product_manifest_names_exactly_the_shipped_identity_migrations() -> None:
    manifest = state.release_manifest()
    on_disk = state.artifact_migrations()
    assert sorted(on_disk) == manifest["migrations"]
    assert len(manifest["migrations"]) == 21
    assert manifest["migrations"][-7:-1] == [
        "identity.0001_initial",
        "identity.0002_sessions_mfa_admission",
        "identity.0003_host_recovery_events",
        "identity.0004_keyring_reset_events",
        "identity.0005_digest_session_store",
        "identity.0006_audit_extend",
    ]
    assert manifest["expand_safe"] == manifest["migrations"]
    assert manifest["non_atomic"] == []
    assert manifest["release"] == "0.1.0.dev1"


def test_image_build_ships_identity_but_not_apidev() -> None:
    dockerfile = (REPO / "deploy/image/Dockerfile").read_text()
    copies = re.findall(r"^COPY .*$", dockerfile, flags=re.MULTILINE)
    assert any(line.endswith("src/aegis/ /app/src/aegis/") for line in copies)
    assert any(line.endswith("src/identity/ /app/src/identity/") for line in copies)
    assert not any(re.search(r"\bapidev\b", line) for line in copies)
    build = (REPO / "deploy/release/build-image.sh").read_text()
    assert 'cp -r "$REPO/backend/identity" "$CTX/src/identity"' in build
    assert "apidev" not in build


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
