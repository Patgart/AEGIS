# SPDX-License-Identifier: AGPL-3.0-only
"""WSGI entry point for gunicorn (DEC-053)."""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "aegis.settings")

application = get_wsgi_application()
