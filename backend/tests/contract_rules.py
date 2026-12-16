# SPDX-License-Identifier: AGPL-3.0-only
"""Machine-checked conventions of the AEGIS REST API contract (ADR-014, CORE-012).

Each rule returns human-readable violations so that tests can show that a rule catches the
defect it is meant to catch, not only that the current contract passes.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from openapi_schema_validator import OAS31Validator
from openapi_spec_validator import OpenAPIV31SpecValidator

CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "openapi" / "aegis-api-v1.yaml"

Spec = dict[str, Any]

METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
UNSAFE = {"post", "put", "patch", "delete"}
PUBLIC_OPERATIONS = frozenset({"getApiMeta"})
PROBLEM_REF = "#/components/schemas/Problem"
PROBLEM_MEDIA = "application/problem+json"
SESSION_COOKIE = "__Host-aegis_session"
# Operations that need a session but no further permission (they describe the caller).
SELF_OPERATIONS = frozenset({"getCurrentSession"})


def load_contract(path: Path = CONTRACT) -> Spec:
    with path.open(encoding="utf-8") as handle:
        spec = yaml.safe_load(handle)
    assert isinstance(spec, dict)
    return spec


def operations(spec: Spec) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path, item in spec.get("paths", {}).items():
        for method in METHODS:
            if method in item:
                yield path, method, item[method]


def resolve(spec: Spec, node: Any) -> Any:
    """Follows local $ref chains (#/...)."""
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise ValueError(f"non-local reference {ref!r}")
        target: Any = spec
        for part in ref[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        node = target
    return node


def parameters(spec: Spec, path: str, operation: dict[str, Any]) -> list[dict[str, Any]]:
    shared = spec["paths"][path].get("parameters", [])
    return [resolve(spec, p) for p in [*shared, *operation.get("parameters", [])]]


def is_public(spec: Spec, operation: dict[str, Any]) -> bool:
    return operation.get("security", spec.get("security")) == []


def spec_errors(spec: Spec) -> list[str]:
    return [error.message for error in OpenAPIV31SpecValidator(spec).iter_errors()]


def structure_violations(spec: Spec) -> list[str]:
    out: list[str] = []
    if spec.get("servers") != [{"url": "/", "description": spec["servers"][0].get("description")}]:
        out.append("servers: only the same-origin relative server '/' is allowed")
    if spec.get("security") != [{"session": []}]:
        out.append("security: the default must be the session scheme")
    schemes = spec.get("components", {}).get("securitySchemes", {})
    session = schemes.get("session", {})
    if session.get("in") != "cookie" or session.get("name") != SESSION_COOKIE:
        out.append(f"securitySchemes.session: must be the {SESSION_COOKIE} cookie")
    if set(schemes) != {"session"}:
        out.append(f"securitySchemes: unexpected schemes {sorted(set(schemes) - {'session'})}")
    seen: set[str] = set()
    for path, method, op in operations(spec):
        where = f"{method.upper()} {path}"
        if not re.fullmatch(r"/api/v1(/[a-z0-9_]+|/\{[a-z_]+\})+", path):
            out.append(f"{where}: path must be /api/v1/... in lower snake_case without a slash")
        op_id = op.get("operationId", "")
        if not re.fullmatch(r"[a-z][A-Za-z0-9]+", op_id) or op_id in seen:
            out.append(f"{where}: operationId missing, not camelCase or duplicated")
        seen.add(op_id)
        if not op.get("tags") or not op.get("summary"):
            out.append(f"{where}: tags and summary are required")
        for param in parameters(spec, path, op):
            if param["in"] == "query" and not re.fullmatch(r"[a-z][a-z0-9_]*", param["name"]):
                out.append(f"{where}: query parameter {param['name']!r} is not snake_case")
    return out


def security_violations(spec: Spec) -> list[str]:
    out: list[str] = []
    public = {op["operationId"] for _, _, op in operations(spec) if is_public(spec, op)}
    if public != PUBLIC_OPERATIONS:
        out.append(f"public operations {sorted(public)} differ from {sorted(PUBLIC_OPERATIONS)}")
    for path, method, op in operations(spec):
        where = f"{method.upper()} {path}"
        responses = op.get("responses", {})
        if is_public(spec, op):
            if method in UNSAFE:
                out.append(f"{where}: unauthenticated operations must be safe methods")
            continue
        for status in ("401", "403") if op["operationId"] not in SELF_OPERATIONS else ("401",):
            if status not in responses:
                out.append(f"{where}: protected operation must document {status}")
        if op["operationId"] not in SELF_OPERATIONS and not re.fullmatch(
            r"[a-z]+\.[a-z_]+", str(op.get("x-aegis-permission", ""))
        ):
            out.append(f"{where}: protected operation must name x-aegis-permission")
        if method in UNSAFE:
            names = {(p["in"], p["name"]) for p in parameters(spec, path, op)}
            if ("header", "X-CSRFToken") not in names:
                out.append(f"{where}: unsafe cookie-authenticated operation needs X-CSRFToken")
        for status, response in responses.items():
            if status.startswith("2"):
                headers = resolve(spec, response).get("headers", {})
                if status == "200" and "Cache-Control" not in headers:
                    out.append(f"{where}: protected 200 must send Cache-Control: no-store")
    return out


def response_violations(spec: Spec) -> list[str]:
    out: list[str] = []
    for path, method, op in operations(spec):
        where = f"{method.upper()} {path}"
        responses = op.get("responses", {})
        if "default" not in responses:
            out.append(f"{where}: a default problem response is required")
        query = [p for p in parameters(spec, path, op) if p["in"] in ("query", "header")]
        if any(p["in"] == "query" for p in query) and "400" not in responses:
            out.append(f"{where}: operations with query parameters must document 400")
        if "429" not in responses:
            out.append(f"{where}: 429 rate limiting must be documented")
        for status, raw in responses.items():
            response = resolve(spec, raw)
            if "X-Request-ID" not in response.get("headers", {}):
                out.append(f"{where} {status}: X-Request-ID header is required")
            content = response.get("content", {})
            if status == "default" or status[0] in "45":
                schema = content.get(PROBLEM_MEDIA, {}).get("schema", {})
                if set(content) != {PROBLEM_MEDIA} or schema.get("$ref") != PROBLEM_REF:
                    out.append(f"{where} {status}: errors must be {PROBLEM_MEDIA} Problem")
            elif status == "202":
                if raw.get("$ref") != "#/components/responses/JobAccepted":
                    out.append(f"{where} 202: must return the JobAccepted job reference")
            elif status.startswith("2") and set(content) - {"application/json"}:
                out.append(f"{where} {status}: success bodies must be application/json")
    return out


def pagination_violations(spec: Spec) -> list[str]:
    out: list[str] = []
    for path, method, op in operations(spec):
        if not op.get("operationId", "").startswith("list"):
            continue
        where = f"{method.upper()} {path}"
        names = {p["name"] for p in parameters(spec, path, op)}
        if not {"limit", "cursor"} <= names:
            out.append(f"{where}: collections need limit and cursor parameters")
        ok = resolve(spec, op["responses"].get("200", {}))
        schema = ok.get("content", {}).get("application/json", {}).get("schema", {})
        props = schema.get("properties", {})
        if props.get("page", {}).get("$ref") != "#/components/schemas/Page" or "data" not in props:
            out.append(f"{where}: collections must return the {{data, page}} envelope")
        if "Link" not in ok.get("headers", {}):
            out.append(f"{where}: collections must send RFC 8288 Link headers")
    return out


def _validator(spec: Spec, schema: Any) -> OAS31Validator:
    root = {"$ref": "#/x-aegis-check", "components": spec["components"], "x-aegis-check": schema}
    return OAS31Validator(root, format_checker=OAS31Validator.FORMAT_CHECKER)


def example_violations(spec: Spec) -> list[str]:
    """Every example must validate against its schema; problem examples must be consistent."""
    out: list[str] = []
    for path, method, op in operations(spec):
        for status, raw in op.get("responses", {}).items():
            for media, body in resolve(spec, raw).get("content", {}).items():
                where = f"{method.upper()} {path} {status} {media}"
                if "example" not in body:
                    out.append(f"{where}: an example is required")
                    continue
                example = body["example"]
                for error in _validator(spec, body["schema"]).iter_errors(example):
                    out.append(f"{where}: example invalid: {error.message}")
                if media == PROBLEM_MEDIA:
                    if example.get("type") != f"urn:aegis:problem:{example.get('code')}":
                        out.append(f"{where}: problem type must end with its code")
                    if status[0] in "45" and str(example.get("status")) != status:
                        out.append(f"{where}: problem status must equal the HTTP status")
    return out


def all_violations(spec: Spec) -> list[str]:
    return [
        *structure_violations(spec),
        *security_violations(spec),
        *response_violations(spec),
        *pagination_violations(spec),
        *example_violations(spec),
    ]


def mutated(spec: Spec) -> Spec:
    return copy.deepcopy(spec)
