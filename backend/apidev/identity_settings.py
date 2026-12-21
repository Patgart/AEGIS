# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI settings of WP-004 increment I1 (COORD-20261221-PO-001).

``apidev.settings`` plus the identity apps of ADR-034 D2 and the I1 URL configuration. The
product settings (``aegis.settings``) are unchanged: the image installs no identity app.

Database: the product variables (``AEGIS_DB_USER`` and the others, ADR-005) when set;
otherwise ``AEGIS_TEST_PG_DSN`` (a libpq DSN of a disposable PostgreSQL, as in CI); otherwise
none, and the database tests skip (they fail instead when ``AEGIS_TEST_PG_REQUIRED=1``).
"""

import os

from psycopg.conninfo import conninfo_to_dict

from apidev.settings import *  # noqa: F403
from apidev.settings import DATABASES, INSTALLED_APPS

INSTALLED_APPS = [
    *INSTALLED_APPS,
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "identity",
]
AUTH_USER_MODEL = "identity.Account"
ROOT_URLCONF = "apidev.identity_urls"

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
