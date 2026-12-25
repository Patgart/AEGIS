# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI: the production settings with the API v1 URL configuration.

Nothing else differs from ``aegis.settings``: the same middleware, security settings and
``REST_FRAMEWORK``. A random per-process secret and the test host are supplied only when
the caller sets none; no secret is stored in the repository.
"""

import os
import secrets

os.environ.setdefault("AEGIS_SECRET_KEY", secrets.token_urlsafe(64))
os.environ.setdefault("AEGIS_ALLOWED_HOSTS", "aegis.example.test")

from aegis.settings import *  # noqa: F403

ROOT_URLCONF = "apidev.urls"
