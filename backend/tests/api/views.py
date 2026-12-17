# SPDX-License-Identifier: AGPL-3.0-only
"""Test-only views that exercise the API base classes without serving protected operations."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from rest_framework.authentication import BaseAuthentication
from rest_framework.request import Request
from rest_framework.response import Response

from aegis.api.problems import CHALLENGE
from aegis.api.query import QueryParam
from aegis.api.views import StrictAPIView

JOB_STATES = ("queued", "running", "succeeded", "failed", "cancelling", "cancelled")

# The query declaration of the contract's listJobs operation (checked against the
# contract by tests/test_query.py). The jobs runtime itself is gated (WP-003 integration).
LIST_JOBS_QUERY = (
    QueryParam("limit", "integer", minimum=1, maximum=200, default=50),
    QueryParam("cursor", "string", min_length=1, max_length=512, pattern=r"[A-Za-z0-9_-]+"),
    QueryParam("status", "enum-list", choices=JOB_STATES),
    QueryParam("kind", "string", max_length=100, pattern=r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+"),
    QueryParam("created_after", "date-time"),
    QueryParam("created_before", "date-time"),
    QueryParam(
        "sort",
        "enum",
        choices=("created_at", "-created_at", "updated_at", "-updated_at"),
        default="-created_at",
    ),
)


def _json(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    return list(value) if isinstance(value, tuple) else value


class ListJobsQueryView(StrictAPIView):
    """Echoes the parsed listJobs query. Unauthenticated because it is test-only."""

    authentication_classes = ()
    permission_classes = ()
    query_parameters = LIST_JOBS_QUERY

    def get(self, request: Request) -> Response:
        return Response({k: _json(v) for k, v in self.query.items()})


class NoSessionAuthentication(BaseAuthentication):
    """Test-only: never authenticates (no session issuance in this slice)."""

    def authenticate(self, request: Request) -> None:
        return None

    def authenticate_header(self, request: Request) -> str:
        return CHALLENGE


class ProtectedView(StrictAPIView):
    """IsAuthenticated (the default) without any session: always 401."""

    authentication_classes = (NoSessionAuthentication,)

    def get(self, request: Request) -> Response:
        return Response({})  # pragma: no cover - never reached


class BoomView(StrictAPIView):
    authentication_classes = ()
    permission_classes = ()

    def get(self, request: Request) -> Response:
        raise RuntimeError("synthetic failure with internal detail /srv/secret-path")
