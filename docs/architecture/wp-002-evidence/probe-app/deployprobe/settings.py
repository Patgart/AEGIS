# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - not product code. Synthetic data only.
# PROBE_RELEASE simulates successive application releases inside one probe image:
#   1 = baseline schema, 2 = additive upgrade, fail = release whose migration fails.
import os
from pathlib import Path


def _secret(name: str) -> str:
    path = os.environ.get(f"{name}_FILE")
    if path:
        return Path(path).read_text(encoding="utf-8").strip()
    return os.environ[name]


SECRET_KEY = _secret("AEGIS_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = [h for h in os.environ.get("AEGIS_ALLOWED_HOSTS", "").split(",") if h]
RELEASE = os.environ.get("PROBE_RELEASE", "1")
INSTALLED_APPS = ["probecore"]
if RELEASE in ("2", "fail"):
    INSTALLED_APPS.append("probeupgrade")
if RELEASE == "fail":
    INSTALLED_APPS.append("probefail")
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
        "USER": os.environ.get("AEGIS_DB_USER", "aegis"),
        "PASSWORD": _secret("AEGIS_DB_PASSWORD"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {"connect_timeout": 5},
    }
}
USE_TZ = True
TIME_ZONE = "UTC"
# Behind a TLS-terminating proxy (integrated Caddy or an operator proxy). The proxy must
# overwrite X-Forwarded-Proto; the app port is never published beyond loopback/edge.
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
