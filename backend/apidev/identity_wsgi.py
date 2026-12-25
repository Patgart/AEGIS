# SPDX-License-Identifier: AGPL-3.0-only
"""WSGI entry point of the internal identity profile (WP-004 I3b; not in the image).

Validates the client-address and source-policy configuration (ADR-034 D7/D8) before the
application is returned, so that gunicorn refuses to start with an invalid or unknown
configuration instead of serving identity with a wrong client address.
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")

application = get_wsgi_application()

from identity import boundary  # noqa: E402 - needs the configured apps

boundary.current()  # raises BoundaryConfigurationError: start-up refused
