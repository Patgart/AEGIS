# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable F-095 proof profile (COORD-20261225-PO-006 item 1): ``apidev.identity_settings``
with the digest-indexed session store of ``identity_sessionproof``. NOT ADOPTED: test
profile only; the product settings and the identity migration chain are unchanged.
``django.contrib.sessions`` stays installed so that the identity package's existing
references (revocation statement, key ring reset) keep working against an empty table.
"""

from apidev.identity_settings import *  # noqa: F403
from apidev.identity_settings import INSTALLED_APPS

INSTALLED_APPS = [*INSTALLED_APPS, "identity_sessionproof"]
SESSION_ENGINE = "identity_sessionproof.store"
