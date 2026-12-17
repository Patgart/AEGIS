# SPDX-License-Identifier: AGPL-3.0-only
"""Base view and the version-only ``getApiMeta`` operation (ADR-014)."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from aegis_api.query import QueryParam, parse_query
from aegis_api.schema import REQUEST_ID_HEADER, RETRY_AFTER_HEADER, problem_responses

API_VERSION = "1"
SUPPORTED_VERSIONS = ("1",)
DEPRECATED_VERSIONS: tuple[str, ...] = ()


class StrictAPIView(APIView):
    """Every operation parses its declared query parameters strictly before it runs."""

    renderer_classes = (JSONRenderer,)
    query_parameters: tuple[QueryParam, ...] = ()

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)  # authentication, permissions, throttles
        self.query = parse_query(dict(request.query_params.lists()), self.query_parameters)


class ApiMetaSerializer(serializers.Serializer[dict[str, Any]]):
    class Meta:
        ref_name = "ApiMeta"

    api_version = serializers.RegexField(r"^[1-9][0-9]*$")
    supported_versions = serializers.ListField(child=serializers.RegexField(r"^[1-9][0-9]*$"))
    deprecated_versions = serializers.ListField(child=serializers.RegexField(r"^[1-9][0-9]*$"))


class ApiMetaView(StrictAPIView):
    """Discloses the API versions and nothing about the installation."""

    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="getApiMeta",
        tags=["meta"],
        summary="API version information",
        auth=[],
        parameters=[REQUEST_ID_HEADER, RETRY_AFTER_HEADER],
        responses={
            (200, "application/json"): ApiMetaSerializer,
            **problem_responses(406, 429, "default"),
        },
    )
    def get(self, request: Request) -> Response:
        return Response(
            {
                "api_version": API_VERSION,
                "supported_versions": list(SUPPORTED_VERSIONS),
                "deprecated_versions": list(DEPRECATED_VERSIONS),
            }
        )
