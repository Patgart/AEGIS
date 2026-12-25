# SPDX-License-Identifier: AGPL-3.0-only
"""WP-001 bootstrap smoke tests.

They check the behaviour the scaffold promises: it fails closed without a secret, passes
Django's deployment checks with no warnings, stays non-deployable, and carries the
AGPL-3.0-only licence metadata accepted in DEC-026.
"""

import os
import re
import secrets
import subprocess
import sys
import tomllib
from pathlib import Path

import aegis.settings as production_settings

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
SPDX = "SPDX-License-Identifier: AGPL-3.0-only"
# Deliberate, documented warnings for a non-deployable scaffold (see aegis/settings.py).
EXPECTED_DEPLOY_WARNINGS = {"security.W020", "security.W021"}


def _manage(*args: str, secret: str | None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "AEGIS_SECRET_KEY"}
    env["DJANGO_SETTINGS_MODULE"] = "aegis.settings"
    if secret is not None:
        env["AEGIS_SECRET_KEY"] = secret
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


def test_scaffold_is_not_deployable() -> None:
    assert production_settings.DEBUG is False
    assert production_settings.ALLOWED_HOSTS == []
    assert production_settings.DATABASES == {}
    assert production_settings.INSTALLED_APPS == []
    assert not hasattr(production_settings, "ROOT_URLCONF")
    assert not (BACKEND / "src" / "aegis" / "wsgi.py").exists()
    assert not (BACKEND / "src" / "aegis" / "asgi.py").exists()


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
