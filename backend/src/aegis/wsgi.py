# SPDX-License-Identifier: AGPL-3.0-only
"""WSGI entry point for gunicorn (DEC-053).

WP-004 (DEC-085, ADR-034 D7/D8): the client-address and source-policy configuration is validated
before the application is returned, so gunicorn refuses to start with an invalid or unknown
configuration instead of serving identity with a wrong client address.
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "aegis.settings")

application = get_wsgi_application()

from identity import boundary  # noqa: E402 - needs the configured apps

boundary.current()  # raises BoundaryConfigurationError: start-up refused
