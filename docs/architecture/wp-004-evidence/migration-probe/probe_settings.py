# SPDX-License-Identifier: AGPL-3.0-only
"""Settings for the disposable F-047 migration-graph probe. PROBE_STAGE=baseline mirrors the
current product (only aegis.ops); PROBE_STAGE=identity adds the proposed apps."""

import os

SECRET_KEY = "probe-only-not-a-secret-" + "x" * 40
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
INSTALLED_APPS = ["aegis.ops"]
if os.environ["PROBE_STAGE"] == "identity":
    INSTALLED_APPS += [
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "django.contrib.sessions",
        "identity_probe",
    ]
    AUTH_USER_MODEL = "identity.Account"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": "127.0.0.1",
        "PORT": os.environ.get("PROBE_PG_PORT", "55433"),
        "NAME": os.environ["PROBE_DB"],
        "USER": "aegis_migrator",
        "PASSWORD": "probe-only",
    }
}
