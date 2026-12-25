# SPDX-License-Identifier: AGPL-3.0-only
"""Django settings for AEGIS.

Fail closed: the secret key must come from the environment or a secret file, DEBUG is off and
cannot be enabled through configuration, and with no allowed host configured the service
answers no host. The database is configured only when a database principal is named
(``AEGIS_DB_USER``); each service names its own principal and reads its own credential file
(ADR-005: ``aegis_migrator`` for the migration job, ``aegis_app`` for the web service).

WP-002 deployment (ADR-033): the app is reachable only on an internal network where its only
peer is the AEGIS Caddy proxy. Caddy discards client-supplied forwarding headers and sets
``X-Forwarded-Proto`` itself, so trusting that header is limited to that single hop.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from aegis.ops.logs import logging_config

BASE_DIR = Path(__file__).resolve().parent

_SECRET_ENV = "AEGIS_SECRET_KEY"  # noqa: S105 - variable name, not a value
_MIN_SECRET_LENGTH = 50


def _secret(name: str) -> str | None:
    """Value of ``name`` from ``<name>_FILE`` (preferred) or ``<name>``; None if neither."""
    path = os.environ.get(f"{name}_FILE")
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ImproperlyConfigured(f"{name}_FILE cannot be read") from exc
    return os.environ.get(name)


def _secret_key() -> str:
    value = _secret(_SECRET_ENV) or ""
    if len(value) < _MIN_SECRET_LENGTH or len(set(value)) < 5:
        raise ImproperlyConfigured(
            f"{_SECRET_ENV} must be set to a random value of at least "
            f"{_MIN_SECRET_LENGTH} characters"
        )
    return value


def _hosts() -> list[str]:
    return [h.strip() for h in os.environ.get("AEGIS_ALLOWED_HOSTS", "").split(",") if h.strip()]


def _databases() -> dict[str, dict[str, object]]:
    user = os.environ.get("AEGIS_DB_USER")
    if not user:
        return {}
    password = _secret("AEGIS_DB_PASSWORD")
    if not password:
        raise ImproperlyConfigured("AEGIS_DB_PASSWORD_FILE must name the principal's credential")
    return {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": os.environ.get("AEGIS_DB_HOST", "db"),
            "PORT": os.environ.get("AEGIS_DB_PORT", "5432"),
            "NAME": os.environ.get("AEGIS_DB_NAME", "aegis"),
            "USER": user,
            "PASSWORD": password,
            "CONN_MAX_AGE": 0,
            # No Kerberos: libpq never attempts GSSAPI encryption (it would otherwise try it first).
            "OPTIONS": {"connect_timeout": 5, "application_name": "aegis", "gssencmode": "disable"},
        }
    }


SECRET_KEY = _secret_key()
DEBUG = False
ALLOWED_HOSTS: list[str] = _hosts()

INSTALLED_APPS: list[str] = ["aegis.ops"]
MIDDLEWARE = [
    "aegis.api.request_id.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "aegis.urls"
WSGI_APPLICATION = "aegis.wsgi.application"

DATABASES = _databases()

# Release manifest shipped in the image: the migrations this release knows and which of its
# new migrations are expand-safe or non-atomic (ADR-033). The release gate refuses to run if
# it differs from the migration files on disk.
AEGIS_RELEASE_MANIFEST = BASE_DIR / "release_manifest.json"

USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"
USE_I18N = True

# Transport and browser hardening. `manage.py check --deploy` reports only:
#  - security.W020 when no allowed host is configured (the service then answers no host);
#  - security.W021: HSTS preload is a hard-to-reverse operator decision and stays off.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False
USE_X_FORWARDED_PORT = False
SECURE_SSL_REDIRECT = True
# Container-local health probes reach the app directly over HTTP on loopback.
SECURE_REDIRECT_EXEMPT = [r"^livez$", r"^readyz$"]
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

# DEC-033 / F-064: one bounded JSON object per line, no request data or exception text.
LOGGING = logging_config("INFO")
