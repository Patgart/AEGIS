# SPDX-License-Identifier: AGPL-3.0-only
"""Test settings: the production settings with a random per-process secret.

No secret is stored in the repository. A fresh value is generated for each test or type
check process unless the caller supplies one.
"""

import os
import secrets

os.environ.setdefault("AEGIS_SECRET_KEY", secrets.token_urlsafe(64))

from aegis.settings import *  # noqa: F403
