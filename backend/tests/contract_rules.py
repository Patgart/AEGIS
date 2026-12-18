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
CHALLENGE = 'AEGIS-Session realm="aegis"'
OPEN_ENUM_REF = "#/components/schemas/OpenEnumValue"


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
        if "401" in responses:
            challenge = resolve(spec, responses["401"]).get("headers", {}).get("WWW-Authenticate")
            header = resolve(spec, challenge) if challenge else {}
            if not header.get("required") or header.get("schema", {}).get("const") != CHALLENGE:
                out.append(f"{where}: 401 must send the required challenge {CHALLENGE}")
        if method in UNSAFE:
            names = {(p["in"], p["name"]) for p in parameters(spec, path, op)}
            if ("header", "X-CSRFToken") not in names:
                out.append(f"{where}: unsafe cookie-authenticated operation needs X-CSRFToken")
            out.extend(
                f"{where}: {v}"
                for v in csrf_policy_violations(resolve(spec, op.get("x-aegis-csrf")))
            )
            codes = problem_codes(spec, responses.get("403", {}))
            if "csrf-failed" not in codes:
                out.append(f"{where}: 403 must document the csrf-failed problem")
        for status, response in responses.items():
            if status.startswith("2"):
                headers = resolve(spec, response).get("headers", {})
                if status == "200" and "Cache-Control" not in headers:
                    out.append(f"{where}: protected 200 must send Cache-Control: no-store")
    return out


def csrf_policy_violations(policy: Any) -> list[str]:
    """The CSRF rule of DEC-029 / F-023: Django token plus strict Origin or HTTPS Referer."""
    if not isinstance(policy, dict):
        return ["unsafe operation must reference x-aegis-csrf-policy"]
    out: list[str] = []
    if policy.get("token_header") != "X-CSRFToken":
        out.append("CSRF policy must use Django's token in X-CSRFToken")
    origin = str(policy.get("origin", ""))
    if not ("Origin" in origin and "HTTPS" in origin and "Referer" in origin):
        out.append("CSRF policy must require Origin, or an HTTPS Referer when Origin is absent")
    if not str(policy.get("fetch_metadata", "")).startswith("Additional only"):
        out.append("CSRF policy may use Fetch Metadata only as an additional check")
    return out


def media_examples(body: dict[str, Any]) -> list[tuple[str, Any]]:
    if "example" in body:
        return [("example", body["example"])]
    return [(name, ex.get("value")) for name, ex in body.get("examples", {}).items()]


def problem_codes(spec: Spec, response: Any) -> set[str]:
    body = resolve(spec, response).get("content", {}).get(PROBLEM_MEDIA, {})
    return {str(value.get("code")) for _, value in media_examples(body) if isinstance(value, dict)}


def _walk_response_schema(
    spec: Spec, node: Any, where: str, out: list[str], seen: set[str], open_enum: bool = False
) -> None:
    if isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if ref in seen:
            return
        seen = seen | {ref}
        node = resolve(spec, node)
    if not isinstance(node, dict):
        return
    if node.get("additionalProperties") is False:
        out.append(f"{where}: response objects must stay open (no additionalProperties: false)")
    if "enum" in node and not open_enum:
        out.append(f"{where}: response enumerations must be open (x-aegis-open-enum)")
    is_open = node.get("x-aegis-open-enum") is True
    if is_open and OPEN_ENUM_REF not in [b.get("$ref") for b in node.get("anyOf", [])]:
        out.append(f"{where}: an open enumeration must accept OpenEnumValue")
    for key in ("anyOf", "oneOf", "allOf"):
        for branch in node.get(key, []):
            _walk_response_schema(spec, branch, where, out, seen, is_open and key == "anyOf")
    for child in node.get("properties", {}).values():
        _walk_response_schema(spec, child, where, out, seen)
    if "items" in node:
        _walk_response_schema(spec, node["items"], where, out, seen)


def compatibility_violations(spec: Spec) -> list[str]:
    """F-024: responses are extensible, requests are strict."""
    out: list[str] = []
    for path, method, op in operations(spec):
        where = f"{method.upper()} {path}"
        for status, raw in op.get("responses", {}).items():
            for body in resolve(spec, raw).get("content", {}).values():
                _walk_response_schema(spec, body.get("schema"), f"{where} {status}", out, set())
        for param in parameters(spec, path, op):
            if OPEN_ENUM_REF in yaml.safe_dump(_expand(spec, param.get("schema", {}), set())):
                out.append(f"{where}: request parameter {param['name']} must use a closed enum")
        for schema in (
            op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema"),
        ):
            if (
                schema is not None
                and resolve(spec, schema).get("additionalProperties") is not False
            ):
                out.append(f"{where}: request bodies must be closed (additionalProperties: false)")
    return out


def _expand(spec: Spec, node: Any, seen: set[str]) -> Any:
    """Inlines local references (cycle-safe) so a schema can be searched as text."""
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"]
            if ref in seen:
                return {"$ref": ref}
            return {"$ref": ref, "target": _expand(spec, resolve(spec, node), seen | {ref})}
        return {k: _expand(spec, v, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [_expand(spec, v, seen) for v in node]
    return node


def idempotency_violations(spec: Spec) -> list[str]:
    out: list[str] = []
    for path, method, op in operations(spec):
        names = {p["name"] for p in parameters(spec, path, op)}
        if "Idempotency-Key" not in names:
            continue
        where = f"{method.upper()} {path}"
        responses = op.get("responses", {})
        if "idempotency-key-in-use" not in problem_codes(spec, responses.get("409", {})):
            out.append(f"{where}: Idempotency-Key needs 409 idempotency-key-in-use")
        if "idempotency-key-reused" not in problem_codes(spec, responses.get("422", {})):
            out.append(f"{where}: Idempotency-Key needs 422 idempotency-key-reused")
        for status, raw in responses.items():
            if status.startswith("2") and "Idempotent-Replayed" not in resolve(spec, raw).get(
                "headers", {}
            ):
                out.append(
                    f"{where} {status}: Idempotency-Key needs the Idempotent-Replayed header"
                )
        if "Idempotent-Replayed" not in str(op.get("description", "")):
            out.append(f"{where}: describe key scope, retention and replay")
    return out


AUTHORISATION_STEPS = ("authentication", "csrf", "permission", "visibility")
REQUIRED_REPLAY_SCENARIOS = frozenset(
    {
        "allowed-replay",
        "revoked-permission",
        "changed-scope",
        "unauthenticated",
        "csrf-failed",
        "separate-principal",
        "separate-principal-denied",
        "key-reused-elsewhere",
        "restored-authorisation",
        "concurrent-repeat-committed",
        "concurrent-repeat-rolled-back",
        "concurrent-repeat-bound",
        "concurrent-other-target",
        "concurrent-other-principal",
        "concurrent-job-lock-bound",
        "concurrent-accumulated-bound",
        "expired-record",
    }
)
FIRST_REQUEST_ENDINGS = frozenset({"commits", "rolls-back", "stays-open"})
# F-027: PostgreSQL makes a same-key insert wait for the open transaction, so the contract
# must not promise an answer that ignores it.
NONWAITING_CLAIMS = ("without waiting", "immediately", "never waits for the first")
# F-027 (rev. 5): the bound is one deadline for all waits, not a timer per wait.
PER_WAIT_CLAIMS = ("each wait", "per wait", "per lock", "lock_timeout")


def replay_violations(spec: Spec) -> list[str]:
    """F-025: idempotency records are reachable only by callers authorised for the target."""
    out: list[str] = []
    for path, method, op in operations(spec):
        if "Idempotency-Key" not in {p["name"] for p in parameters(spec, path, op)}:
            continue
        where = f"{method.upper()} {path}"
        responses = op.get("responses", {})
        order = list(op.get("x-aegis-evaluation-order", []))
        if "idempotency" not in order or order[-1] != "state":
            out.append(f"{where}: evaluation order must end with idempotency, then state")
        else:
            before = order[: order.index("idempotency")]
            if set(AUTHORISATION_STEPS) - set(before):
                out.append(f"{where}: authorisation must complete before any idempotency lookup")
        idem = op.get("x-aegis-idempotency", {})
        if idem.get("namespace") != "principal":
            out.append(f"{where}: idempotency keys need a per-principal namespace")
        path_params = {p["name"] for p in parameters(spec, path, op) if p["in"] == "path"}
        if set(idem.get("binding", [])) != {"operation", *path_params}:
            out.append(f"{where}: keys must be bound to the operation and the target")
        if idem.get("stored") != [202]:
            out.append(f"{where}: only authorised 202 results may be stored")
        for field in (
            "key",
            "retention",
            "concurrency",
            "contention-bound",
            "ordering",
            "interruption",
            "atomicity",
            "other-principals",
            "authorisation-changes",
        ):
            if not idem.get(field):
                out.append(f"{where}: x-aegis-idempotency must state {field}")
        out += _contention_violations(spec, where, responses, idem)
        for status in ("401", "403", "404"):
            if "Idempotent-Replayed" in resolve(spec, responses.get(status, {})).get("headers", {}):
                out.append(f"{where} {status}: denied callers must never see Idempotent-Replayed")
        scenarios = {sc.get("name"): sc for sc in idem.get("scenarios", [])}
        missing = REQUIRED_REPLAY_SCENARIOS - set(scenarios)
        if missing:
            out.append(f"{where}: missing replay scenarios {sorted(missing)}")
        for name, sc in scenarios.items():
            status = str(sc.get("status"))
            if status not in responses:
                out.append(f"{where} scenario {name}: status {status} is not documented")
                continue
            if sc.get("replayed") and not status.startswith("2"):
                out.append(f"{where} scenario {name}: only a 202 can be replayed")
            if status in ("401", "403", "404") and sc.get("replayed") is not False:
                out.append(f"{where} scenario {name}: denied callers are never replayed")
            if "code" in sc and sc["code"] not in problem_codes(spec, responses[status]):
                out.append(
                    f"{where} scenario {name}: code {sc['code']} not in the {status} response"
                )
            ending = sc.get("first-request")
            for field in ("first-request", "other-request"):
                if sc.get(field) is not None and sc[field] not in FIRST_REQUEST_ENDINGS:
                    out.append(f"{where} scenario {name}: unknown {field} ending {sc[field]}")
            if name.startswith("concurrent-") and ending is None:
                out.append(f"{where} scenario {name}: state how the first request ends")
            if status == "409" and sc.get("code") in ("idempotency-key-in-use", "job-busy"):
                bound = idem.get("contention-bound", {})
                if sc.get("retry-after") != bound.get("retry-after"):
                    out.append(f"{where} scenario {name}: retryable 409 needs the Retry-After")
    return out


def _contention_violations(
    spec: Spec, where: str, responses: dict[str, Any], idem: dict[str, Any]
) -> list[str]:
    """F-027: observable contention behaviour that PostgreSQL can provide."""
    out: list[str] = []
    text = " ".join(
        str(idem.get(f, "")) for f in ("concurrency", "ordering", "interruption")
    ).lower()
    for claim in NONWAITING_CLAIMS:
        if claim in text:
            out.append(f"{where}: concurrency must not promise '{claim}' (F-027)")
    for needed in ("waits", "commits", "rolls back", "contention bound"):
        if needed not in text:
            out.append(f"{where}: concurrency must say what happens when it {needed}")
    bound = idem.get("contention-bound", {})
    if not isinstance(bound, dict) or not all(
        isinstance(bound.get(k), int) and bound[k] > 0 for k in ("seconds", "retry-after")
    ):
        out.append(f"{where}: contention-bound needs positive seconds and retry-after")
    else:
        applies = str(bound.get("applies-to", "")).lower()
        if "one deadline" not in applies or "successive holders" not in applies:
            out.append(f"{where}: contention-bound must be one deadline for all waits")
        for claim in PER_WAIT_CLAIMS:
            if claim in applies:
                out.append(f"{where}: contention-bound must not be a timer {claim!r}")
        if "other failure is not contention" not in applies:
            out.append(f"{where}: contention-bound must keep other failures distinct")
    conflict = resolve(spec, responses.get("409", {}))
    if "Retry-After" not in conflict.get("headers", {}):
        out.append(f"{where} 409: retryable conflicts need the Retry-After header")
    if "job-busy" not in problem_codes(spec, responses.get("409", {})):
        out.append(f"{where} 409: job-busy is needed for the job lock bound")
    if "completed_at" not in str(idem.get("retention", "")):
        out.append(f"{where}: retention must say when the 24 hours start")
    return out


PAGINATION_FIELDS = ("position", "unchanged-data", "concurrent-changes", "cursor-errors")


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
        if op.get("x-aegis-sort-tiebreaker") != "id":
            out.append(f"{where}: collections must sort deterministically with id as tie-breaker")
        paging = op.get("x-aegis-pagination", {})
        if paging.get("mode") != "live-keyset" or paging.get("tiebreaker") != "id":
            out.append(
                f"{where}: collections must declare live-keyset paging with an id tie-breaker"
            )
        for field in PAGINATION_FIELDS:
            if not paging.get(field):
                out.append(f"{where}: x-aegis-pagination must state {field}")
        changes = str(paging.get("concurrent-changes", ""))
        if not ("sort key" in changes and "filter" in changes and "never skipped" in changes):
            out.append(f"{where}: describe moved sort keys, filter membership and unchanged items")
        codes = problem_codes(spec, op["responses"].get("400", {}))
        if not {"invalid-cursor", "cursor-expired"} <= codes:
            out.append(f"{where}: 400 must document invalid-cursor and cursor-expired")
    return out


def schema_errors(spec: Spec, schema: Any, instance: Any) -> list[str]:
    return [e.message for e in _validator(spec, schema).iter_errors(instance)]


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
                examples = media_examples(body)
                if not examples:
                    out.append(f"{where}: an example is required")
                for name, example in examples:
                    for error in _validator(spec, body["schema"]).iter_errors(example):
                        out.append(f"{where} {name}: example invalid: {error.message}")
                    if media != PROBLEM_MEDIA or not isinstance(example, dict):
                        continue
                    if example.get("type") != f"urn:aegis:problem:{example.get('code')}":
                        out.append(f"{where} {name}: problem type must end with its code")
                    if status[0] in "45" and str(example.get("status")) != status:
                        out.append(f"{where} {name}: problem status must equal the HTTP status")
    return out


def all_violations(spec: Spec) -> list[str]:
    return [
        *structure_violations(spec),
        *security_violations(spec),
        *response_violations(spec),
        *pagination_violations(spec),
        *compatibility_violations(spec),
        *idempotency_violations(spec),
        *replay_violations(spec),
        *example_violations(spec),
    ]


def mutated(spec: Spec) -> Spec:
    return copy.deepcopy(spec)
