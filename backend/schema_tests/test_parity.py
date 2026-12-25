# SPDX-License-Identifier: AGPL-3.0-only
"""Served-operation parity: the schema drf-spectacular generates for the operations that
``apidev.urls`` serves must equal the reviewed contract for those operations.

Compared per served operation: path, method, operationId, tags, effective security,
response statuses, media types, response headers, and the response schemas after
resolving references (type, required, properties, items, enum, pattern, format, bounds).
Descriptions and examples are documentation and are not compared.

Run with the development settings: ``pytest schema_tests --ds=apidev.schema_settings``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from drf_spectacular.generators import SchemaGenerator
from openapi_spec_validator import validate

from tests.api.contract import spec

SHAPE_KEYS = ("type", "format", "pattern", "enum", "minimum", "maximum", "const")
SERVED = {("/api/v1/meta", "get")}
HTTP_METHODS = {"get", "put", "post", "delete", "patch", "head", "options", "trace"}


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    generator = SchemaGenerator(urlconf="apidev.urls")  # type: ignore[no-untyped-call]
    schema: dict[str, Any] = generator.get_schema(request=None, public=True)  # type: ignore[no-untyped-call]
    return schema


def resolve(root: dict[str, Any], node: Any) -> Any:
    while isinstance(node, dict) and "$ref" in node:
        target: Any = root
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        node = target
    return node


def shape(root: dict[str, Any], node: Any) -> Any:
    node = resolve(root, node)
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {k: node[k] for k in SHAPE_KEYS if k in node}
    if "required" in node:
        out["required"] = sorted(node["required"])
    if "properties" in node:
        out["properties"] = {k: shape(root, v) for k, v in node["properties"].items()}
    if "items" in node:
        out["items"] = shape(root, node["items"])
    for combo in ("anyOf", "oneOf", "allOf"):
        if combo in node:
            out[combo] = [shape(root, v) for v in node[combo]]
    return out


def operation_view(root: dict[str, Any], path: str, method: str) -> dict[str, Any]:
    op = root["paths"][path][method]
    security = op.get("security", root.get("security", []))
    responses = {}
    for status, raw in op["responses"].items():
        response = resolve(root, raw)
        responses[status] = {
            "headers": {
                name: shape(root, resolve(root, h).get("schema"))
                for name, h in response.get("headers", {}).items()
            },
            "content": {
                media: shape(root, body.get("schema"))
                for media, body in response.get("content", {}).items()
            },
        }
    return {
        "operationId": op["operationId"],
        "tags": op.get("tags", []),
        "security": [s for s in security if s],  # [{}] and [] both mean "no requirement"
        "parameters": sorted(
            (p["in"], p["name"]) for p in (resolve(root, x) for x in op.get("parameters", []))
        ),
        "responses": responses,
    }


def served_operations(root: dict[str, Any]) -> set[tuple[str, str]]:
    return {(p, m) for p, item in root["paths"].items() for m in item if m in HTTP_METHODS}


def test_generated_schema_is_valid_openapi_31(generated: dict[str, Any]) -> None:
    validate(generated)


def test_only_the_authorised_operations_are_served(generated: dict[str, Any]) -> None:
    assert served_operations(generated) == SERVED
    assert served_operations(spec()) >= SERVED


@pytest.mark.parametrize(("path", "method"), sorted(SERVED))
def test_served_operation_matches_the_contract(
    generated: dict[str, Any], path: str, method: str
) -> None:
    assert operation_view(generated, path, method) == operation_view(spec(), path, method)


def test_parity_check_detects_a_drift(generated: dict[str, Any]) -> None:
    """Self-test: a changed pattern in the generated schema must be reported."""
    import copy

    drifted = copy.deepcopy(generated)
    drifted["components"]["schemas"]["ApiMeta"]["properties"]["api_version"]["pattern"] = ".*"
    assert operation_view(drifted, "/api/v1/meta", "get") != operation_view(
        spec(), "/api/v1/meta", "get"
    )


def test_runtime_views_carry_no_schema_declarations() -> None:
    """The description comes from the extension in apidev.schema, not the view module."""
    import aegis.api.views as views

    assert not hasattr(views.ApiMetaView.get, "kwargs")  # drf-spectacular decorator marker
    source = Path(views.__file__).read_text()
    assert "drf_spectacular" not in source
