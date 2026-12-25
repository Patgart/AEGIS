# SPDX-License-Identifier: AGPL-3.0-only
"""Django settings for the WP-001 bootstrap scaffold.

Not deployable. There is deliberately no database, URL configuration, WSGI/ASGI entry
point, installed product app or service image; those arrive with WP-002/WP-003 under
their own reviews. Defaults are secure and fail closed: the secret key must come from
the environment, DEBUG is off and cannot be enabled through configuration here.
"""

import os

from django.core.exceptions import ImproperlyConfigured

_SECRET_ENV = "AEGIS_SECRET_KEY"  # noqa: S105 - variable name, not a value
_MIN_SECRET_LENGTH = 50


def _secret_key() -> str:
    value = os.environ.get(_SECRET_ENV, "")
    if len(value) < _MIN_SECRET_LENGTH or len(set(value)) < 5:
        raise ImproperlyConfigured(
            f"{_SECRET_ENV} must be set to a random value of at least "
            f"{_MIN_SECRET_LENGTH} characters"
        )
    return value


SECRET_KEY = _secret_key()
DEBUG = False
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS: list[str] = []
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# No database until WP-002 selects and reviews one (DEC-027 D-04/D-05 deferred).
DATABASES: dict[str, dict[str, str]] = {}

USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"
USE_I18N = True

# Transport and browser hardening. `manage.py check --deploy` reports no errors and only
# two warnings, both deliberate while the scaffold is not deployable:
#  - security.W020: ALLOWED_HOSTS is empty, so the scaffold answers no host at all.
#    Real host configuration arrives with the deployment work (WP-002/WP-003).
#  - security.W021: HSTS preload is a hard-to-reverse operator decision and stays off.
# The smoke tests fail if any other warning appears.
SECURE_SSL_REDIRECT = True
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
