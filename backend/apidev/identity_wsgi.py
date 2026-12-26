# SPDX-License-Identifier: AGPL-3.0-only
"""WSGI entry point of the identity tests: the product entry point (``aegis.wsgi``, which validates
the client-address and source-policy configuration before serving) with the development settings.
"""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")

from aegis.wsgi import application

__all__ = ["application"]
