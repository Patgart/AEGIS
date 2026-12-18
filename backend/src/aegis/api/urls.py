# SPDX-License-Identifier: AGPL-3.0-only
"""API v1 operations available for registration: exactly ``getApiMeta``.

Protected operations (``session``, jobs) are gated (DEC-029/WP-004, WP-008/015) and are
not defined here.
"""

from django.urls import path

from aegis.api.views import ApiMetaView

urlpatterns = [
    path("api/v1/meta", ApiMetaView.as_view(), name="api-meta"),
]
