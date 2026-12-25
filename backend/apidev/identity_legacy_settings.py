# SPDX-License-Identifier: AGPL-3.0-only
"""F-095 legacy control (DEC-075; test only): the identity profile with Django's raw-key
database session engine, declared as the control so that ``identity.sessions.mode`` accepts it.

Exists only for the expected-failure baseline (``identity_tests/test_session_storage.py``:
the bearer key is stored in clear in ``django_session``) and to show that the rest of the
identity suite does not depend on the engine. Never used by a fixture or deployment.
"""

from apidev.identity_settings import *  # noqa: F403

SESSION_ENGINE = "django.contrib.sessions.backends.db"
IDENTITY_LEGACY_SESSION_CONTROL = True
