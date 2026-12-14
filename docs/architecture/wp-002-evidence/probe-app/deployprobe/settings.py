# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code. Synthetic data only.
# PROBE_RELEASE simulates successive application releases inside one probe image; the
# releases and their migrations are listed in deployprobe/releases.py.
import os
from pathlib import Path

from deployprobe.releases import RELEASES, apps_for


def _secret(name: str) -> str:
    path = os.environ.get(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip()
    return os.environ[name]


SECRET_KEY = _secret("AEGIS_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = [h for h in os.environ.get("AEGIS_ALLOWED_HOSTS", "").split(",") if h]
RELEASE = os.environ.get("PROBE_RELEASE", "1")
if RELEASE not in RELEASES:
    raise RuntimeError(f"unknown PROBE_RELEASE {RELEASE!r}")
INSTALLED_APPS = apps_for(RELEASE)
# A corrected release ships corrected migration files; the probe keeps them in a second package.
MIGRATION_MODULES = {"probepartial": "probepartial.migrations_fixed"} if RELEASE == "partialfix" else {}
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]
ROOT_URLCONF = "deployprobe.urls"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ.get("AEGIS_DB_HOST", "db"),
        "PORT": os.environ.get("AEGIS_DB_PORT", "5432"),
        "NAME": os.environ.get("AEGIS_DB_NAME", "aegis"),
        # No default: each service names its own database principal (F-010). The migration job
        # runs as aegis_migrator and the web app as aegis_app; neither knows the other's secret.
        "USER": os.environ["AEGIS_DB_USER"],
        "PASSWORD": _secret("AEGIS_DB_PASSWORD"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {"connect_timeout": 5},
    }
}
USE_TZ = True
TIME_ZONE = "UTC"
# The app is reachable only on the internal "edge" network, where the only peer is the AEGIS
# Caddy proxy. Caddy discards client-supplied X-Forwarded-* values and sets X-Forwarded-Proto
# itself, so trusting this header is limited to that one hop (F-012). The app port is never
# published.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
LOGGING = {
    "version": 1,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
