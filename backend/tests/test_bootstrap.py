# SPDX-License-Identifier: AGPL-3.0-only
"""Settings and project smoke tests (WP-001, extended for WP-002).

They check that the service fails closed without a secret, a database credential or an
allowed host, passes Django's deployment checks with only documented warnings, reports
not-ready without a database, and carries the AGPL-3.0-only licence metadata (DEC-026).
"""

import os
import re
import secrets
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import aegis.settings as production_settings

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
SPDX = "SPDX-License-Identifier: AGPL-3.0-only"
# Deliberate, documented warnings when no allowed host is configured (see aegis/settings.py).
EXPECTED_DEPLOY_WARNINGS = {"security.W020", "security.W021"}


def _manage(
    *args: str, secret: str | None, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AEGIS_SECRET", "AEGIS_DB"))}
    env["DJANGO_SETTINGS_MODULE"] = "aegis.settings"
    if secret is not None:
        env["AEGIS_SECRET_KEY"] = secret
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, str(BACKEND / "manage.py"), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=BACKEND,
        timeout=120,
        check=False,
    )


def test_settings_refuse_to_load_without_secret() -> None:
    result = _manage("check", secret=None)
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "AEGIS_SECRET_KEY must be set" in result.stderr


def test_settings_refuse_weak_secret() -> None:
    result = _manage("check", secret="short")  # noqa: S106 - deliberately weak test value
    assert result.returncode != 0
    assert "AEGIS_SECRET_KEY must be set" in result.stderr


def test_deploy_check_has_no_errors_and_only_documented_warnings() -> None:
    result = _manage("check", "--deploy", secret=secrets.token_urlsafe(64))
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ERRORS:" not in output
    assert set(re.findall(r"\(([a-z_]+\.[EW]\d+)\)", output)) == EXPECTED_DEPLOY_WARNINGS, output


def test_deploy_check_refuses_identity_without_the_installer_rendering() -> None:
    """DEC-085: without the proxy mode the installer renders, identity's system check is an
    error (the app refuses to start); an inconsistent client trust refuses loading the settings."""
    env = {
        k: v for k, v in os.environ.items() if k not in ("AEGIS_PROXY_MODE", "AEGIS_CLIENT_TRUST")
    }
    missing = subprocess.run(
        [sys.executable, str(BACKEND / "manage.py"), "check", "--deploy"],
        capture_output=True,
        text=True,
        env={
            **env,
            "DJANGO_SETTINGS_MODULE": "aegis.settings",
            "AEGIS_SECRET_KEY": secrets.token_urlsafe(64),
        },
        cwd=BACKEND,
        timeout=120,
        check=False,
    )
    assert missing.returncode != 0
    assert "identity.E001" in missing.stdout + missing.stderr
    wrong = _manage(
        "check",
        secret=secrets.token_urlsafe(64),
        extra_env={"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_TRUST": "relay"},
    )
    assert wrong.returncode != 0
    assert "ImproperlyConfigured" in wrong.stderr


def test_settings_fail_closed_by_default() -> None:
    assert production_settings.DEBUG is False
    # Without configuration the service answers no host and has no database.
    assert production_settings.ALLOWED_HOSTS == []
    # Django fills a dummy "default" into this dict once any request has run in the process
    # (tests/api), so check for the absence of a configured engine, not for an empty dict.
    configured = production_settings.DATABASES.get("default", {})
    assert configured.get("ENGINE", "django.db.backends.dummy") == "django.db.backends.dummy"
    # DEC-085: identity is installed; its configuration is fail closed (below and identity_tests).
    assert production_settings.INSTALLED_APPS == [
        "aegis.ops",
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.sessions",
        "identity",
    ]
    assert production_settings.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
    assert production_settings.USE_X_FORWARDED_HOST is False


def test_database_principal_requires_its_credential_file() -> None:
    env = {"AEGIS_DB_USER": "aegis_app"}
    result = _manage("check", secret=secrets.token_urlsafe(64), extra_env=env)
    assert result.returncode != 0
    assert "AEGIS_DB_PASSWORD_FILE must name" in result.stderr


def test_secret_key_can_come_from_a_file(tmp_path: Path) -> None:
    key = tmp_path / "key"
    key.write_text(secrets.token_urlsafe(64))
    result = _manage("check", secret=None, extra_env={"AEGIS_SECRET_KEY_FILE": str(key)})
    assert result.returncode == 0, result.stderr
    missing = {"AEGIS_SECRET_KEY_FILE": str(tmp_path / "absent")}
    result = _manage("check", secret=None, extra_env=missing)
    assert result.returncode != 0
    assert "AEGIS_SECRET_KEY_FILE cannot be read" in result.stderr


def test_readiness_without_database_is_not_ready(settings: Any) -> None:
    from django.test import Client

    settings.ALLOWED_HOSTS = ["aegis.test"]
    response = Client(HTTP_HOST="aegis.test").get("/readyz")
    assert response.status_code == 503
    body = response.json()
    assert (body["status"], body["reasons"]) == ("not-ready", ["no database configured"])
    assert body["identity"]["state"] == "unavailable"
    assert Client(HTTP_HOST="aegis.test").get("/livez").json() == {"status": "alive"}


def test_release_manifest_matches_shipped_migrations() -> None:
    from aegis.ops import state

    art = state.artifact()
    assert sorted(art["migrations"]) == art["manifest_migrations"]
    assert set(art["expand_safe"]) <= set(art["manifest_migrations"])
    assert set(art["non_atomic"]) <= set(art["manifest_migrations"])


def test_licence_metadata_is_agpl_3_only() -> None:
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["license"] == "AGPL-3.0-only"
    licence_text = (REPO / "LICENSE").read_text(encoding="utf-8")
    assert licence_text.lstrip().startswith("GNU AFFERO GENERAL PUBLIC LICENSE")
    assert "Version 3, 19 November 2007" in licence_text


def test_every_python_source_file_has_spdx_header() -> None:
    sources = sorted(p for d in ("src", "tests") for p in (BACKEND / d).rglob("*.py"))
    sources.append(BACKEND / "manage.py")
    missing = [str(p.relative_to(BACKEND)) for p in sources if SPDX not in p.read_text()[:300]]
    assert sources and not missing, missing
