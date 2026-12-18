# SPDX-License-Identifier: AGPL-3.0-only
"""URL configuration. WP-002 provides only the operational endpoints; product APIs are WP-003."""

from django.urls import path

from aegis.ops import views

urlpatterns = [
    path("livez", views.livez),
    path("readyz", views.readyz),
]
