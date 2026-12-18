# SPDX-License-Identifier: AGPL-3.0-only
"""Minimal views that follow ADR-014 rev. 2 for the probe only."""

from django.middleware.csrf import get_token
from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def meta(request: Request) -> Response:
    return Response({"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []})


@api_view(["GET"])
def session(request: Request) -> Response:
    return Response(
        {
            "principal": {"display_name": request.user.get_username()},
            "csrf_token": get_token(request),
        }
    )


@api_view(["POST"])
def cancel(request: Request, job_id: str) -> Response:
    ref = {
        "id": job_id,
        "kind": "example.synthetic",
        "status": "cancelling",
        "is_terminal": False,
        "href": f"/api/v1/jobs/{job_id}",
    }
    return Response(ref, status=status.HTTP_202_ACCEPTED, headers={"Location": ref["href"]})


urlpatterns = [
    path("api/v1/meta", meta),
    path("api/v1/session", session),
    path("api/v1/jobs/<uuid:job_id>/cancel", cancel),
]
