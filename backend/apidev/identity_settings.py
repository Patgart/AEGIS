# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI settings of WP-004 increments I1 and I2 (COORD-20261221-PO-001, PO-004).

``apidev.settings`` plus the identity apps of ADR-034 D2, database sessions (D5) and the
internal URL configuration. The product settings (``aegis.settings``) are unchanged: the image
installs no identity app and no session middleware. Its runtime closure contains the K1 wheel
since COORD-20261222-PO-014; nothing in ``aegis`` imports it yet.

Key ring (D4, K1): ``AEGIS_IDENTITY_KEYRING_DIR`` names the directory; unset, every operation
that needs a sealed secret fails closed with 503 ``identity-unavailable``. Sealing needs
``cryptography`` 51.0.1 (product lock since COORD-20261222-PO-014; the identity test
environment is built by ``identity_tests/k1-env.sh``).

Database: the product variables (``AEGIS_DB_USER`` and the others, ADR-005) when set;
otherwise ``AEGIS_TEST_PG_DSN`` (a libpq DSN of a disposable PostgreSQL, as in CI); otherwise
none, and the database tests skip (they fail instead when ``AEGIS_TEST_PG_REQUIRED=1``).
"""

import os

from psycopg.conninfo import conninfo_to_dict

from apidev.settings import *  # noqa: F403
from apidev.settings import DATABASES, INSTALLED_APPS, MIDDLEWARE

INSTALLED_APPS = [
    *INSTALLED_APPS,
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "identity",
]
AUTH_USER_MODEL = "identity.Account"
ROOT_URLCONF = "apidev.identity_urls"

# ADR-034 D5 / ADR-014: server-side database sessions in ``__Host-aegis_session`` (Secure,
# HttpOnly, SameSite=Lax, Path=/, no Domain). The registry (``SessionRecord``) enforces idle
# (30 min) and absolute (12 h) expiry; the Django session lives at most the absolute limit.
MIDDLEWARE = [
    *MIDDLEWARE[:2],
    "django.contrib.sessions.middleware.SessionMiddleware",
    *MIDDLEWARE[2:],
]
# DEC-075 P-1: the digest-keyed engine (``identity.sessionstore``): rows keyed by the SHA-256 of
# the session key, never the key itself. ``identity.sessions.mode`` refuses any other engine
# unless a settings module declares itself the legacy control (apidev.identity_legacy_settings).
SESSION_ENGINE = "identity.sessionstore"
IDENTITY_LEGACY_SESSION_CONTROL = False
SESSION_COOKIE_NAME = "__Host-aegis_session"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_PATH = "/"
SESSION_COOKIE_DOMAIN = None
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_SERIALIZER = "django.contrib.sessions.serializers.JSONSerializer"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]

AEGIS_IDENTITY_KEYRING_DIR = os.environ.get("AEGIS_IDENTITY_KEYRING_DIR") or None

# ADR-034 D7/D8 (I3b, ``identity.boundary``): no defaults. Integrated mode needs
# ``AEGIS_CLIENT_ADDRESS=peer``; relay mode needs ``relay-trusted`` with valid
# ``AEGIS_RELAY_TRUSTED_CIDRS`` or identity is unavailable; ``AEGIS_ADMIN_SOURCE_CIDRS`` unset
# means no source policy. Invalid values refuse start-up (``apidev.identity_wsgi``, the
# ``identity`` system check). The identity tests set these per test (``conftest.py``).
AEGIS_PROXY_MODE = os.environ.get("AEGIS_PROXY_MODE") or None
AEGIS_CLIENT_ADDRESS = os.environ.get("AEGIS_CLIENT_ADDRESS") or None
AEGIS_RELAY_TRUSTED_CIDRS = os.environ.get("AEGIS_RELAY_TRUSTED_CIDRS")
AEGIS_ADMIN_SOURCE_CIDRS = os.environ.get("AEGIS_ADMIN_SOURCE_CIDRS")
# D7 peer verification (COORD-20261222-PO-021, ``identity.edge``): Caddy's exact address per
# enabled family and the edge subnets. Unset: identity unavailable (fail closed).
AEGIS_PROXY_PEERS = os.environ.get("AEGIS_PROXY_PEERS") or None
AEGIS_PROXY_EDGE_SUBNETS = os.environ.get("AEGIS_PROXY_EDGE_SUBNETS") or None
# D6 r3: new-key budget per kind and window (tests lower it to show the exact bound).
AEGIS_IDENTITY_KEY_BUDGET = int(os.environ.get("AEGIS_IDENTITY_KEY_BUDGET", "10000"))

# ADR-034 D3: minimum 12 characters (maximum 256 in the service), Django's common-password
# and similarity validators, no composition rules.
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("username", "display_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

_dsn = os.environ.get("AEGIS_TEST_PG_DSN")
if not DATABASES and _dsn:
    _params = conninfo_to_dict(_dsn)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": _params.get("host", "127.0.0.1"),
            "PORT": _params.get("port", "5432"),
            "NAME": _params.get("dbname", "postgres"),
            "USER": _params.get("user", "postgres"),
            "PASSWORD": _params.get("password", ""),
            "CONN_MAX_AGE": 0,
            "OPTIONS": {"gssencmode": "disable"},
            "TEST": {"NAME": "aegis_identity_test"},
        }
    }
