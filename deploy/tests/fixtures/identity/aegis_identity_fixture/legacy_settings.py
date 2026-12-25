# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261225-PO-008 item 2, DEC-075 P-2): the declared F-095 legacy
control inside a disposable installation. Selected only by a test-only Compose overlay
(``DJANGO_SETTINGS_MODULE=aegis_identity_fixture.legacy_settings``) in section 88 (V2), to stand
for an installation that ran identity on Django's raw-key database engine before the transition.
Everything else is the fixture's own settings; ``identity.sessions.mode`` accepts the raw-key
engine only with ``IDENTITY_LEGACY_SESSION_CONTROL = True`` (otherwise ``identity.E002``).
"""

from aegis_identity_fixture.settings import *  # noqa: F403

SESSION_ENGINE = "django.contrib.sessions.backends.db"
IDENTITY_LEGACY_SESSION_CONTROL = True
