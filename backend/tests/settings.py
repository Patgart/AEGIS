# SPDX-License-Identifier: AGPL-3.0-only
"""Test settings: the production settings with a random per-process secret.

No secret is stored in the repository. A fresh value is generated for each test or type
check process unless the caller supplies one.
"""

import os
import secrets

os.environ.setdefault("AEGIS_SECRET_KEY", secrets.token_urlsafe(64))
# DEC-085: the product settings include identity, whose configuration is fail closed (no proxy
# mode: start-up refused). The tests run as the app container of an integrated installation
# runs: the installer always renders the proxy mode and the client trust (no relay ranges).
# Peers and edge subnets stay unset, so identity itself is unavailable here (it is tested with
# its own settings in identity_tests and installed in the deployment suite).
os.environ.setdefault("AEGIS_PROXY_MODE", "integrated")
os.environ.setdefault("AEGIS_CLIENT_TRUST", "none")

from aegis.settings import *  # noqa: F403
