# SPDX-License-Identifier: AGPL-3.0-only
"""Test URL configuration: the foundation operations plus test-only views.

Test-only views live under /__harness__/ and are never part of the parity candidate.
"""

from django.urls import include, path

from aegis_api.problems import not_found, server_error
from harness import views

urlpatterns = [
    path("", include("aegis_api.urls")),
    path("__harness__/list-jobs-query", views.ListJobsQueryView.as_view()),
    path("__harness__/protected", views.ProtectedView.as_view()),
    path("__harness__/boom", views.BoomView.as_view()),
]

handler404 = not_found
handler500 = server_error
