# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI URL configuration: the production endpoints plus ``getApiMeta``.

Exactly the operations of ``aegis.api.urls`` are added; this is the served set that the
schema parity test compares with the locked contract. Unknown URLs, including the gated
``session``, jobs and any schema URL, are 404 problems.
"""

from aegis.api.problems import not_found, server_error
from aegis.api.urls import urlpatterns as api_urlpatterns
from aegis.urls import urlpatterns as production_urlpatterns

urlpatterns = [*production_urlpatterns, *api_urlpatterns]

handler404 = not_found
handler500 = server_error
