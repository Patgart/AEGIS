# SPDX-License-Identifier: AGPL-3.0-only
"""The operations this foundation serves: the candidate set for schema parity.

Only ``getApiMeta``. Protected operations (session, jobs) stay unserved until the PO
locks the contract (COORD-20261217-PO-002).
"""

from django.urls import path

from aegis_api.problems import not_found, server_error
from aegis_api.views import ApiMetaView

urlpatterns = [
    path("api/v1/meta", ApiMetaView.as_view(), name="api-meta"),
]

handler404 = not_found
handler500 = server_error
