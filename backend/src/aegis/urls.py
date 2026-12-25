# SPDX-License-Identifier: AGPL-3.0-only
"""URL configuration: health (WP-002), the public API v1 operations and the frontend shell.

Development candidate integration (COORD-20261219-PO-002): exactly ``getApiMeta`` from
``aegis.api.urls``; protected operations (``session``, jobs) stay unregistered. The shell
routes (``aegis.web.shell``) come last and only when ``AEGIS_FRONTEND_DIR`` is configured;
their navigation fallback never covers ``api``, ``assets``, health, ``__*`` or dotted paths.
Unknown URLs are RFC 9457 ``not-found`` problems.
"""

from django.conf import settings
from django.urls import URLPattern, URLResolver, path

from aegis.api.problems import not_found, server_error
from aegis.api.urls import urlpatterns as api_urlpatterns
from aegis.ops import views

urlpatterns: list[URLPattern | URLResolver] = [
    path("livez", views.livez),
    path("readyz", views.readyz),
    *api_urlpatterns,
]

if getattr(settings, "AEGIS_FRONTEND_DIR", None):
    from aegis.web.shell import shell_urlpatterns

    urlpatterns += shell_urlpatterns()

handler404 = not_found
handler500 = server_error
