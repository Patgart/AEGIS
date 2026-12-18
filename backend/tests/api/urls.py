# SPDX-License-Identifier: AGPL-3.0-only
"""Test URL configuration: ``apidev.urls`` plus test-only views under ``/__test__/``.

The test-only views exercise the strict query parser, the 401 challenge, the 500 handler
and (``/__test__/boundary/``) the protected boundary and keyset paging with synthetic
sessions and jobs, without serving any gated operation. They are never part of the parity set.
"""

from django.urls import path

from aegis.api.problems import not_found, server_error
from apidev.urls import urlpatterns as apidev_urlpatterns
from tests.api import boundary_fixtures as boundary
from tests.api import views

urlpatterns = [
    *apidev_urlpatterns,
    path("__test__/list-jobs-query", views.ListJobsQueryView.as_view()),
    path("__test__/protected", views.ProtectedView.as_view()),
    path("__test__/boom", views.BoomView.as_view()),
    # Disposable protected-boundary fixtures (PO-009): synthetic sessions and jobs.
    path("__test__/boundary/session", boundary.FixtureSessionView.as_view()),
    path("__test__/boundary/jobs", boundary.FixtureJobsView.as_view()),
    path("__test__/boundary/jobs/<uuid:job_id>", boundary.FixtureJobView.as_view()),
    path("__test__/boundary/jobs/<uuid:job_id>/cancel", boundary.FixtureCancelView.as_view()),
]

handler404 = not_found
handler500 = server_error
