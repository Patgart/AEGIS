# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI settings of the identity tests (WP-004 I1 to I3c, DEC-085).

Since DEC-085 identity is part of the product settings (``aegis.settings``: identity apps,
digest-keyed sessions, key ring, attestation, source policy, password validators). This module
is ``apidev.settings`` plus what only development and the tests need:

- an explicit ``AEGIS_CLIENT_ADDRESS`` from the environment, as the identity tests and their
  gunicorn and Caddy fixtures set it (the product derives it from the installer's rendering and
  refuses an explicit value that differs, ``identity.attestation``), and the source policy read
  as I3b specified it (an empty value is invalid);
- the database of a disposable PostgreSQL from ``AEGIS_TEST_PG_DSN`` when no product database
  principal is configured (otherwise none, and the database tests skip, or fail when
  ``AEGIS_TEST_PG_REQUIRED=1``).

Sealing needs ``cryptography`` 51.0.1 (product lock since COORD-20261222-PO-014; the identity
test environment is built by ``identity_tests/k1-env.sh``).
"""

import os

from psycopg.conninfo import conninfo_to_dict

_EXPLICIT_CLIENT_ADDRESS = os.environ.pop("AEGIS_CLIENT_ADDRESS", None)
try:
    from apidev.settings import *  # noqa: F403
    from apidev.settings import DATABASES
finally:
    if _EXPLICIT_CLIENT_ADDRESS is not None:
        os.environ["AEGIS_CLIENT_ADDRESS"] = _EXPLICIT_CLIENT_ADDRESS

ROOT_URLCONF = "apidev.identity_urls"
AEGIS_CLIENT_ADDRESS = _EXPLICIT_CLIENT_ADDRESS or None
# I3b semantics of the identity tests: an empty source policy is invalid (unset means none). The
# product bundle always passes the variable and an empty rendering means none there, as aegisctl
# validated it (``aegis.settings``, DEC-083 candidate).
AEGIS_ADMIN_SOURCE_CIDRS = os.environ.get("AEGIS_ADMIN_SOURCE_CIDRS")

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
