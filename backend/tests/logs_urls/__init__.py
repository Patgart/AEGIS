# SPDX-License-Identifier: AGPL-3.0-only
"""Test-only URL configuration: the product routes plus one view that raises (F-064)."""

from django.http import HttpRequest, HttpResponse
from django.urls import path

from aegis.urls import handler404, handler500  # noqa: F401
from aegis.urls import urlpatterns as product

CANARY = "f064-exception-canary-3b9d"  # synthetic


def boom(request: HttpRequest) -> HttpResponse:
    raise RuntimeError(f"synthetic failure {CANARY} {request.get_full_path()}")


urlpatterns = [path("__f064__/boom", boom), *product]
