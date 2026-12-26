# SPDX-License-Identifier: AGPL-3.0-only
"""Checks for the contract revision 6 DRAFT (COORD-20261220-PO-010, DR-15). Not product code.

1. OpenAPI 3.1 validity of the draft.
2. Additivity: every revision 5 path operation, component and tag is present and unchanged in
   the draft (deep equality). The only permitted change inside a revision 5 object is new keys
   in components.x-aegis-csrf-policy; info.version must change.
3. The repository's revision 5 convention rules (backend/tests/contract_rules.py) on the draft,
   with the revision 6 pre-authentication operations declared public and the self-service
   TOTP operations declared self operations, as revision 6 proposes for contract_rules.py;
   the rule "every operation documents 429" is replaced by 4b for the new operations.
4. Revision 6 rules for pre-authentication operations: every one is marked x-aegis-pre-auth;
   unsafe ones need X-CSRFToken, the CSRF policy and a 403 that documents csrf-failed;
   200/201 send Cache-Control: no-store; request bodies are closed; no recovery operation
   exists (ADR-034 D9 r3).
4b. 429 only where a limiter applies (DEC-029 on DEV-045 (a)): the operations that verify a
   token, password or code (D6 admission) document 429 as TooManyAttempts; the new
   operations without a limiter document no 429. getCurrentSession keeps its revision 5 429
   (revision 5 is locked; see the I2 corrections evidence).
4c. DEC-074 D-1/D-2 (COORD-20261225-PO-006): every unsafe identity operation documents 415
   as UnsupportedMediaType (problem code unsupported-media-type, X-Request-ID, no-store,
   example); the step value is spelled enrol_totp everywhere (no enrol-totp).
5. Each new rule catches the defect it targets (mutations).

Run from backend/: uv run --locked python -I ../docs/architecture/wp-004-evidence/contract-rev6/check-rev6.py [<revision 6 file>]
(default: the draft next to this script; DEC-085 also runs it on the staged product copy)
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[3] / "backend"
sys.path.insert(0, str(BACKEND / "tests"))

import contract_rules as rules  # noqa: E402

ADMISSION = frozenset(
    {
        "verifySetupToken",
        "completeSetup",
        "createSession",
        "verifySessionSecondFactor",
        "confirmTotpEnrolment",
    }
)
NO_LIMITER = frozenset({"getAuthCsrf", "getSetupState", "startTotpEnrolment", "deleteSession"})
ATTEMPTS_REF = "#/components/responses/TooManyAttempts"

DRAFT = HERE / "aegis-api-v1.rev6-draft.yaml"
# DEC-085: the staged product copy (backend/contracts/openapi/staged) is checked by passing its path.
if len(sys.argv) > 1:
    DRAFT = Path(sys.argv[1]).resolve()
PRE_AUTH = frozenset(
    {
        "getApiMeta",
        "getAuthCsrf",
        "getSetupState",
        "verifySetupToken",
        "completeSetup",
        "createSession",
        "verifySessionSecondFactor",
        "deleteSession",
    }
)
SELF = frozenset({"getCurrentSession", "startTotpEnrolment", "confirmTotpEnrolment"})
fails = 0


def check(name: str, problems: list[str]) -> None:
    global fails
    fails += bool(problems)
    print(
        ("PASS " if not problems else "FAIL ")
        + name
        + ("" if not problems else ": " + "; ".join(problems[:8]))
    )


def additivity(rev5: dict, rev6: dict) -> list[str]:
    out = []
    if rev5["info"]["version"] == rev6["info"]["version"]:
        out.append("info.version unchanged")
    for path, item in rev5["paths"].items():
        for method, op in item.items():
            if rev6["paths"].get(path, {}).get(method) != op:
                out.append(f"{method.upper()} {path} changed or missing")
    for section, members in rev5["components"].items():
        if section == "x-aegis-csrf-policy":
            new = rev6["components"].get(section, {})
            if any(new.get(k) != v for k, v in members.items()):
                out.append("x-aegis-csrf-policy: a revision 5 key changed")
            continue
        for name, value in members.items():
            if rev6["components"].get(section, {}).get(name) != value:
                out.append(f"components.{section}.{name} changed or missing")
    for key in ("openapi", "jsonSchemaDialect", "servers", "security"):
        if rev5.get(key) != rev6.get(key):
            out.append(f"{key} changed")
    if not all(t in rev6["tags"] for t in rev5["tags"]):
        out.append("a revision 5 tag changed or is missing")
    return out


def rev5_rules(spec: dict) -> list[str]:
    saved = rules.PUBLIC_OPERATIONS, rules.SELF_OPERATIONS
    rules.PUBLIC_OPERATIONS, rules.SELF_OPERATIONS = PRE_AUTH, SELF
    try:
        found = rules.all_violations(spec)
    finally:
        rules.PUBLIC_OPERATIONS, rules.SELF_OPERATIONS = saved
    # Revision 6 replaces exactly one revision 5 rule for marked pre-authentication operations:
    # "unauthenticated operations must be safe methods" becomes the CSRF rule set below.
    # It also replaces "every operation documents 429" for the new operations without a
    # limiter (DEC-029): limiter_rules forbids a 429 there and requires TooManyAttempts on the
    # admission operations instead.
    allowed = set()
    for path, method, op in rules.operations(spec):
        if op.get("x-aegis-pre-auth") and method in rules.UNSAFE:
            allowed.add(f"{method.upper()} {path}: unauthenticated operations must be safe methods")
        if op.get("operationId") in NO_LIMITER:
            allowed.add(f"{method.upper()} {path}: 429 rate limiting must be documented")
    return [v for v in found if v not in allowed]


def pre_auth_rules(spec: dict) -> list[str]:
    out = []
    for path, method, op in rules.operations(spec):
        where = f"{method.upper()} {path}"
        op_id = op.get("operationId", "")
        public = rules.is_public(spec, op)
        if public and op_id not in PRE_AUTH:
            out.append(f"{where}: public but not a declared pre-authentication operation")
        if public and op_id != "getApiMeta" and not op.get("x-aegis-pre-auth"):
            out.append(f"{where}: public operation must be marked x-aegis-pre-auth")
        if not (public and op.get("x-aegis-pre-auth")):
            continue
        responses = op.get("responses", {})
        for status in ("200", "201"):
            if status in responses and "Cache-Control" not in rules.resolve(
                spec, responses[status]
            ).get("headers", {}):
                out.append(f"{where}: {status} must send Cache-Control: no-store")
        if method in rules.UNSAFE:
            names = {(p["in"], p["name"]) for p in rules.parameters(spec, path, op)}
            if ("header", "X-CSRFToken") not in names:
                out.append(f"{where}: pre-auth unsafe operation needs X-CSRFToken")
            out.extend(
                f"{where}: {v}"
                for v in rules.csrf_policy_violations(rules.resolve(spec, op.get("x-aegis-csrf")))
            )
            if "csrf-failed" not in rules.problem_codes(spec, responses.get("403", {})):
                out.append(f"{where}: 403 must document csrf-failed")
        body = (
            op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        )
        if body is not None and rules.resolve(spec, body).get("additionalProperties") is not False:
            out.append(f"{where}: request body must be closed")
    out.extend(limiter_rules(spec))
    for path in spec["paths"]:
        if "recover" in path:
            out.append(f"{path}: emergency recovery must not be an API operation (ADR-034 D9 r3)")
    return out


def limiter_rules(spec: dict) -> list[str]:
    out = []
    seen = set()
    for path, method, op in rules.operations(spec):
        where = f"{method.upper()} {path}"
        op_id = op.get("operationId", "")
        seen.add(op_id)
        answer = op.get("responses", {}).get("429")
        if op_id in ADMISSION and (answer or {}).get("$ref") != ATTEMPTS_REF:
            out.append(f"{where}: admission operation must document 429 TooManyAttempts")
        if op_id in NO_LIMITER and answer is not None:
            out.append(f"{where}: no limiter applies, so no 429 may be documented")
    out.extend(f"{name}: operation missing" for name in sorted((ADMISSION | NO_LIMITER) - seen))
    return out


UNSAFE_IDENTITY = frozenset(
    {
        "verifySetupToken",
        "completeSetup",
        "createSession",
        "verifySessionSecondFactor",
        "startTotpEnrolment",
        "confirmTotpEnrolment",
        "deleteSession",
    }
)
MEDIA_REF = "#/components/responses/UnsupportedMediaType"


def media_rules(spec: dict) -> list[str]:
    out = []
    seen = set()
    for path, method, op in rules.operations(spec):
        op_id = op.get("operationId", "")
        if op_id in UNSAFE_IDENTITY:
            seen.add(op_id)
            if (op.get("responses", {}).get("415") or {}).get("$ref") != MEDIA_REF:
                out.append(
                    f"{method.upper()} {path}: unsafe identity operation must document 415 {MEDIA_REF}"
                )
    out.extend(f"{name}: operation missing" for name in sorted(UNSAFE_IDENTITY - seen))
    media = spec.get("components", {}).get("responses", {}).get("UnsupportedMediaType", {})
    body = media.get("content", {}).get("application/problem+json", {})
    example = body.get("example") or next(iter(body.get("examples", {}).values()), {}).get(
        "value", {}
    )
    if (example or {}).get("code") != "unsupported-media-type":
        out.append("UnsupportedMediaType: example must carry code unsupported-media-type")
    for header in ("X-Request-ID", "Cache-Control"):
        if header not in media.get("headers", {}):
            out.append(f"UnsupportedMediaType: header {header} missing")
    if "enrol-totp" in repr(spec):
        out.append("the step value must be enrol_totp (DEC-074 D-2), enrol-totp found")
    return out


def mutation(name: str, spec: dict, fn, rule) -> None:
    m = copy.deepcopy(spec)
    fn(m)
    caught = rule(m)
    check(f"mutation caught: {name}", [] if caught else ["not detected"])


def main() -> int:
    rev5 = rules.load_contract(BACKEND / "contracts" / "openapi" / "compat" / "aegis-api-v1.rev5.yaml")
    rev6 = rules.load_contract(DRAFT)
    print(
        f"draft {DRAFT.name}: version {rev6['info']['version']}; {sum(1 for _ in rules.operations(rev6))} operations "
        f"(revision 5: {sum(1 for _ in rules.operations(rev5))})"
    )
    check("OpenAPI 3.1 validity", rules.spec_errors(rev6))
    check("revision 5 unchanged (additive only)", additivity(rev5, rev6))
    check("revision 5 conventions on the draft (pre-auth and self sets declared)", rev5_rules(rev6))
    check("revision 6 pre-authentication rules", pre_auth_rules(rev6))
    check("DEC-074 D-1/D-2: 415 on every unsafe identity operation, enrol_totp", media_rules(rev6))
    check("revision 5 itself still passes its own rules", rules.all_violations(rev5))

    def op(s, path, method):
        return s["paths"][path][method]

    mutation(
        "rev 5 operation edited",
        rev6,
        lambda s: op(s, "/api/v1/session", "get").update(summary="x"),
        lambda s: additivity(rev5, s),
    )
    mutation(
        "pre-auth POST without CSRF header",
        rev6,
        lambda s: op(s, "/api/v1/session", "post").__setitem__("parameters", []),
        pre_auth_rules,
    )
    mutation(
        "pre-auth POST without csrf-failed 403",
        rev6,
        lambda s: op(s, "/api/v1/session", "post")["responses"].pop("403"),
        pre_auth_rules,
    )
    mutation(
        "open request body",
        rev6,
        lambda s: s["components"]["schemas"]["CreateSessionRequest"].pop("additionalProperties"),
        pre_auth_rules,
    )
    mutation(
        "unmarked public operation",
        rev6,
        lambda s: op(s, "/api/v1/setup", "get").pop("x-aegis-pre-auth"),
        pre_auth_rules,
    )
    mutation(
        "recovery operation reintroduced",
        rev6,
        lambda s: s["paths"].__setitem__(
            "/api/v1/recovery", {"post": copy.deepcopy(op(s, "/api/v1/session", "post"))}
        ),
        pre_auth_rules,
    )
    mutation(
        "pre-auth 200 cacheable",
        rev6,
        lambda s: op(s, "/api/v1/auth/csrf", "get")["responses"]["200"]["headers"].pop(
            "Cache-Control"
        ),
        pre_auth_rules,
    )
    mutation(
        "429 on an operation without a limiter",
        rev6,
        lambda s: op(s, "/api/v1/auth/csrf", "get")["responses"].__setitem__(
            "429", {"$ref": "#/components/responses/TooManyRequests"}
        ),
        pre_auth_rules,
    )
    mutation(
        "admission operation without 429",
        rev6,
        lambda s: op(s, "/api/v1/session/totp/confirm", "post")["responses"].pop("429"),
        pre_auth_rules,
    )
    mutation(
        "admission 429 as generic rate-limited",
        rev6,
        lambda s: op(s, "/api/v1/session", "post")["responses"].__setitem__(
            "429", {"$ref": "#/components/responses/TooManyRequests"}
        ),
        pre_auth_rules,
    )
    mutation(
        "unsafe identity operation without 415 (DELETE)",
        rev6,
        lambda s: op(s, "/api/v1/session", "delete")["responses"].pop("415"),
        media_rules,
    )
    mutation(
        "enrol-totp spelling",
        rev6,
        lambda s: op(s, "/api/v1/session/second_factor", "post").__setitem__(
            "description", "next: enrol-totp"
        ),
        media_rules,
    )
    print("contract revision 6 draft check: " + ("PASS" if not fails else "FAIL"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
