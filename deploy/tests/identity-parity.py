# SPDX-License-Identifier: AGPL-3.0-only
"""TEST TOOL (COORD-20261225-PO-004): parity of observed identity responses with the revision 6 draft.

python identity-parity.py <observations.jsonl> <rev6-draft.yaml> <matrix.md>

Reads the private observations of identity-client.py (real HTTPS responses of a disposable
installation of the test-only release fidentity) and checks each one against the draft
operation it maps to (method and path):

- the status is declared by the operation (else it falls to ``default``: a discrepancy);
- the media type is the declared one (``application/json`` or ``application/problem+json``);
- every declared header the response must carry: ``X-Request-ID``, ``Cache-Control: no-store``,
  ``WWW-Authenticate: AEGIS-Session realm="aegis"``, ``Retry-After`` (integer >= 1);
- the body validates against the declared schema (OpenAPI 3.1 dialect, the draft's components);
- the problem ``code`` is one of the codes the declared response documents in its examples, when
  it documents any;
- the session cookie has the ADR-014 name and attributes (``__Host-aegis_session``, Secure,
  HttpOnly, SameSite=Lax, Path=/, no Domain) whenever it is set.

Writes a Markdown operation matrix (observed statuses and counts per operation, parity result,
cases) and the discrepancies. Never prints bodies or cookie values. Exit status 1 when an identity
operation of the draft was not observed, when any parity error occurred (no exemptions since
DEC-074: the draft declares 415 for every unsafe identity operation), or when an unsafe identity
operation was not observed with its 415 (COORD-20261225-PO-006 item 2).
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml
from openapi_schema_validator import OAS31Validator

JOBS = {"listJobs", "getJob", "cancelJob"}
CHALLENGE = 'AEGIS-Session realm="aegis"'
# Discrepancies between the running identity implementation and the revision 6 draft that this
# integration found, keyed (operationId, status, kind). Each is recorded for PO decision in
# docs/architecture/wp-004-evidence/po004/README.md; none is fixed here (no contract lock).
#: The unsafe identity operations that reach the shared media check (DEC-074 D-1): each must be
#: observed answering 415 unsupported-media-type to a non-empty non-JSON body.
UNSAFE = (
    "verifySetupToken",
    "completeSetup",
    "createSession",
    "verifySessionSecondFactor",
    "startTotpEnrolment",
    "confirmTotpEnrolment",
    "deleteSession",
)


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class Draft:
    def __init__(self, path: Path) -> None:
        self.doc: dict[str, Any] = yaml.safe_load(path.read_text())
        self.ops: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        for p, item in self.doc["paths"].items():
            for method, op in item.items():
                if isinstance(op, dict) and "operationId" in op:
                    self.ops[(method.upper(), p)] = (op["operationId"], op)

    def resolve(self, node: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in node:
            parts = node["$ref"].lstrip("#/").split("/")
            target: Any = self.doc
            for part in parts:
                target = target[part]
            node = target
        return node

    def errors(self, schema: dict[str, Any], instance: Any) -> list[str]:
        root = {"components": self.doc["components"], **schema}
        validator = OAS31Validator(root, format_checker=OAS31Validator.FORMAT_CHECKER)
        return sorted({e.message[:160] for e in validator.iter_errors(instance)})


def documented_codes(draft: Draft, response: dict[str, Any]) -> set[str]:
    codes: set[str] = set()
    for content in (response.get("content") or {}).values():
        examples = []
        if "example" in content:
            examples.append(content["example"])
        examples += [draft.resolve(e).get("value") for e in (content.get("examples") or {}).values()]
        codes |= {e["code"] for e in examples if isinstance(e, dict) and "code" in e}
    return codes


def check(draft: Draft, obs: dict[str, Any], op_id: str, op: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    status = obs["status"]
    responses = op["responses"]
    declared = responses.get(str(status))
    if declared is None:
        out.append(("status-undeclared", f"{status} is not declared (falls to default)"))
        declared = responses.get("default", {})
    response = draft.resolve(declared)
    headers = {k.lower(): v for k, v in obs["headers"].items()}
    for name, ref in (response.get("headers") or {}).items():
        spec = draft.resolve(ref)
        key = "cache-control" if name == "Cache-Control" else name.lower()
        if key in ("idempotent-replayed", "location", "link", "etag"):
            continue
        value = headers.get(key)
        if value is None:
            out.append(("header-missing", f"{name} missing"))
            continue
        const = (spec.get("schema") or {}).get("const")
        if const is not None and value != const:
            out.append(("header-value", f"{name} is not the declared value"))
        if key == "retry-after" and not (value.isdigit() and int(value) >= 1):
            out.append(("header-value", "Retry-After is not an integer >= 1"))
    if status == 401 and headers.get("www-authenticate") != CHALLENGE:
        out.append(("challenge", "401 without the AEGIS-Session challenge"))
    if status == 429 and not (headers.get("retry-after") or "").isdigit():
        out.append(("header-missing", "429 without Retry-After"))
    content = response.get("content") or {}
    body = obs.get("body")
    if status == 204 or obs["method"] == "HEAD":
        if body not in (None, ""):
            out.append(("body", "body on a response without content"))
    elif content:
        ((media, spec),) = content.items()
        got = (headers.get("content-type") or "").split(";")[0].strip()
        if got != media:
            out.append(("media-type", f"{got or 'none'} instead of {media}"))
        out += [("schema", e) for e in draft.errors(spec.get("schema") or {}, body)]
        codes = documented_codes(draft, response)
        code = body.get("code") if isinstance(body, dict) else None
        if codes and code not in codes:
            out.append(("problem-code", f"code {code} not among documented {sorted(codes)}"))
    for cookie in obs.get("cookies", []):
        if cookie["name"] != "__Host-aegis_session" or cookie["deleted"]:
            continue
        want = {"secure": True, "httponly": True, "path": "/", "domain": False, "samesite": "Lax"}
        bad = {k: cookie.get(k) for k, v in want.items() if cookie.get(k) != v}
        if bad:
            out.append(("cookie", f"session cookie attributes differ: {bad}"))
    return out


def main() -> int:
    observations = load(Path(sys.argv[1]))
    draft = Draft(Path(sys.argv[2]))
    by_op: dict[str, Counter[int]] = defaultdict(Counter)
    cases: dict[str, set[str]] = defaultdict(set)
    problems: dict[tuple[str, int, str], set[str]] = defaultdict(set)
    unmapped: Counter[str] = Counter()
    cookie_attrs: dict[str, set[str]] = defaultdict(set)
    for obs in observations:
        for c in obs.get("cookies", []):
            attrs = {k: c.get(k) for k in ("secure", "httponly", "path", "domain", "samesite", "max-age")}
            cookie_attrs[c["name"]].add(json.dumps({**attrs, "deleted": c["deleted"]}, sort_keys=True))
        method = "GET" if obs["method"] == "HEAD" else obs["method"]
        hit = draft.ops.get((method, obs["path"]))
        if hit is None:
            unmapped[f"{obs['method']} {obs['path']} -> {obs['status']}"] += 1
            continue
        op_id, op = hit
        if obs["method"] == "HEAD":
            unmapped[f"HEAD {obs['path']} -> {obs['status']}"] += 1
            continue
        by_op[op_id][obs["status"]] += 1
        cases[op_id].add(f"{obs['scenario']}/{obs['case']}")
        for kind, detail in check(draft, obs, op_id, op):
            problems[(op_id, obs["status"], kind)].add(detail)
    missing = [op_id for op_id, _ in draft.ops.values() if op_id not in by_op and op_id not in JOBS]
    no_415 = [op_id for op_id in UNSAFE if 415 not in by_op[op_id]]
    lines = ["# Identity operation matrix (revision 6 draft vs. observed HTTPS responses)", ""]
    lines.append(
        f"{len(observations)} observed responses. Draft operations without observation: "
        f"{', '.join(missing) or 'none'} (jobs out of scope)."
    )
    lines += [
        "",
        "| Operation | Method and path | Observed status (count) | Parity errors | Cases |",
        "|---|---|---|---|---|",
    ]
    for (method, path), (op_id, _) in sorted(draft.ops.items(), key=lambda kv: kv[1][0]):
        if op_id in JOBS:
            continue
        seen = ", ".join(f"{s} ({n})" for s, n in sorted(by_op[op_id].items())) or "not observed"
        errs = sum(1 for k in problems if k[0] == op_id)
        lines.append(f"| {op_id} | {method} {path} | {seen} | {errs} | {len(cases[op_id])} |")
    lines += ["", "## Parity errors (none tolerated)", ""]
    if not problems:
        lines.append("None.")
    for (op_id, status, kind), details in sorted(problems.items()):
        lines.append(f"- {op_id} {status} {kind}: {'; '.join(sorted(details))}")
    lines += ["", f"Unsafe operations without an observed 415: {', '.join(no_415) or 'none'}."]
    lines += ["", "## Cookies set (attributes, never values)", ""]
    for name, attrs in sorted(cookie_attrs.items()):
        for a in sorted(attrs):
            lines.append(f"- `{name}`: {a}")
    lines += ["", "## Requests outside the draft's operations", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(unmapped.items())] or ["None."]
    text = "\n".join(lines) + "\n"
    Path(sys.argv[3]).write_text(text)
    print(text)
    print(
        f"identity parity: {len(observations)} responses, missing operations {missing or 'none'}, "
        f"parity errors {len(problems)}, unsafe operations without an observed 415 {no_415 or 'none'}"
    )
    return 1 if missing or problems or no_415 else 0


if __name__ == "__main__":
    sys.exit(main())
