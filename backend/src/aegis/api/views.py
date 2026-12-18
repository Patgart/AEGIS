# SPDX-License-Identifier: AGPL-3.0-only
"""Base view and the version-only ``getApiMeta`` operation (ADR-014).

Runtime code: it imports Django and DRF only. The OpenAPI description of these views lives
in ``apidev.schema`` (development and CI only, F-028).
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from aegis.api.meta_policy import APP_LIMITER_SETTING, app_limiter_enabled
from aegis.api.query import QueryParam, parse_query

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


class ApiMetaThrottle(AnonRateThrottle):
    """Per client address; the rate is ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["api-meta"]``.

    Over the rate the answer is 429 ``rate-limited`` with ``Retry-After`` (ADR-014).
    """

    scope = "api-meta"


class ApiMetaView(StrictAPIView):
    """Discloses the API versions and nothing about the installation."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ApiMetaThrottle,)

    def get_throttles(self) -> list[Any]:
        # ADR-014 option C: only an explicit False (relay mode, ``aegis.api.meta_policy``)
        # removes the app-side limiter. ``aegis.settings`` does not set it: limiter on.
        if not app_limiter_enabled(getattr(settings, APP_LIMITER_SETTING, True)):
            return []
        return list(super().get_throttles())

    def get(self, request: Request) -> Response:
        meta = {
            "api_version": API_VERSION,
            "supported_versions": list(SUPPORTED_VERSIONS),
            "deprecated_versions": list(DEPRECATED_VERSIONS),
        }
        return Response(ApiMetaSerializer(meta).data)
