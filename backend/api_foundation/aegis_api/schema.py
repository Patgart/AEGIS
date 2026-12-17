# SPDX-License-Identifier: AGPL-3.0-only
"""Schema declarations shared by the foundation operations (drf-spectacular)."""

from __future__ import annotations

from typing import Any

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema_field
from rest_framework import serializers

from aegis_api.problems import PROBLEM_MEDIA_TYPE

_CODE = r"^[a-z][a-z0-9-]*$"


@extend_schema_field(
    {"type": "string", "format": "uri", "pattern": r"^urn:aegis:problem:[a-z][a-z0-9-]*$"}
)
class ProblemTypeField(serializers.CharField):
    pass


@extend_schema_field({"type": "string", "format": "uri-reference"})
class UriReferenceField(serializers.CharField):
    pass


class FieldErrorSerializer(serializers.Serializer[dict[str, Any]]):
    pointer = serializers.CharField()
    code = serializers.RegexField(_CODE)
    detail = serializers.CharField()


class ProblemSerializer(serializers.Serializer[dict[str, Any]]):
    type = ProblemTypeField()
    title = serializers.CharField()
    status = serializers.IntegerField(min_value=400, max_value=599)
    detail = serializers.CharField(required=False)
    instance = UriReferenceField(required=False)  # type: ignore[assignment]  # RFC 9457 member
    code = serializers.RegexField(_CODE)
    request_id = serializers.CharField(required=False)
    errors = FieldErrorSerializer(many=True, required=False)  # type: ignore[assignment]

    class Meta:
        ref_name = "Problem"


REQUEST_ID_HEADER = OpenApiParameter(
    "X-Request-ID",
    OpenApiTypes.STR,
    OpenApiParameter.HEADER,
    response=True,
    description="Identifier of this request, also in the problem body and server logs.",
)


RETRY_AFTER_HEADER = OpenApiParameter(
    "Retry-After",
    {"type": "integer", "minimum": 1},
    OpenApiParameter.HEADER,
    response=[429],
    description="Seconds to wait before retrying.",
)


def problem(description: str) -> OpenApiResponse:
    return OpenApiResponse(response=ProblemSerializer, description=description)


def problem_responses(*statuses: int | str) -> dict[Any, Any]:
    return {(s, PROBLEM_MEDIA_TYPE): problem("Problem details") for s in statuses}
