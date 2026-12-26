# SPDX-License-Identifier: AGPL-3.0-only
"""WP-003 contract checks for the proposed REST API v1 (CORE-012, ADR-014).

These run against the contract document only. No API endpoint is served until the PO locks
the contract; runtime permission tests follow the implementation.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.urls import Resolver404, resolve

from tests import contract_rules as rules

Spec = dict[str, Any]


@pytest.fixture(scope="module")
def spec() -> Spec:
    # The revision 5 conventions run on the compatibility copy; revision 6 (the locked contract)
    # follows the revision 6 rules in docs/architecture/wp-004-evidence/contract-rev6/check-rev6.py.
    return rules.load_contract(rules.CONTRACT.parent / "compat" / "aegis-api-v1.rev5.yaml")


def test_contract_is_valid_openapi_3_1(spec: Spec) -> None:
    assert spec["openapi"].startswith("3.1.")
    assert rules.spec_errors(spec) == []


def test_contract_is_marked_as_proposal(spec: Spec) -> None:
    assert spec["info"]["x-aegis-contract-status"] == "proposed"
    assert spec["info"]["license"]["identifier"] == "AGPL-3.0-only"


def test_contract_follows_all_conventions(spec: Spec) -> None:
    assert rules.all_violations(spec) == []


def test_only_the_meta_operation_is_public(spec: Spec) -> None:
    public = {op["operationId"] for _, _, op in rules.operations(spec) if rules.is_public(spec, op)}
    assert public == {"getApiMeta"}


def test_jobs_are_not_served() -> None:
    # COORD-20261219-PO-002 registered getApiMeta; DEC-085 adds identity's operations of the
    # staged revision 6 (tests/test_contract_rev6_staged.py). The jobs operations of this
    # (revision 5) contract remain with their owning work package.
    assert resolve("/api/v1/meta").route == "api/v1/meta"
    assert resolve("/api/v1/session").url_name == "identity-session"
    for path in ("/api/v1/jobs", "/api/v1/jobs/x", "/api/v1/jobs/x/cancel"):
        with pytest.raises(Resolver404):
            resolve(path)


def _op(spec: Spec, path: str, method: str) -> dict[str, Any]:
    operation: dict[str, Any] = spec["paths"][path][method]
    return operation


def _make_public(s: Spec) -> None:
    _op(s, "/api/v1/jobs", "get")["security"] = []


def _drop_401(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}", "get")["responses"]["401"]


def _drop_csrf(s: Spec) -> None:
    op = _op(s, "/api/v1/jobs/{job_id}/cancel", "post")
    op["parameters"] = [p for p in op["parameters"] if "CsrfToken" not in p["$ref"]]


def _json_error(s: Spec) -> None:
    _op(s, "/api/v1/jobs", "get")["responses"]["400"] = {
        "description": "x",
        "headers": {"X-Request-ID": {"$ref": "#/components/headers/X-Request-ID"}},
        "content": {"application/json": {"schema": {"type": "object"}, "example": {}}},
    }


def _drop_cursor(s: Spec) -> None:
    op = _op(s, "/api/v1/jobs", "get")
    op["parameters"] = [p for p in op["parameters"] if p.get("$ref", "").find("Cursor") < 0]


def _unversioned(s: Spec) -> None:
    s["paths"]["/api/jobs"] = s["paths"].pop("/api/v1/jobs")


def _absolute_server(s: Spec) -> None:
    s["servers"] = [{"url": "https://api.example.com/"}]


def _bearer(s: Spec) -> None:
    s["components"]["securitySchemes"]["token"] = {"type": "http", "scheme": "bearer"}


def _sync_202(s: Spec) -> None:
    _op(s, "/api/v1/jobs/{job_id}/cancel", "post")["responses"]["202"] = {
        "description": "x",
        "headers": {"X-Request-ID": {"$ref": "#/components/headers/X-Request-ID"}},
    }


def _bad_example(s: Spec) -> None:
    ok = _op(s, "/api/v1/jobs/{job_id}", "get")["responses"]["200"]
    ok["content"]["application/json"]["example"]["is_terminal"] = "no"


def _cacheable(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}", "get")["responses"]["200"]["headers"]["Cache-Control"]


def _no_permission(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}/cancel", "post")["x-aegis-permission"]


def _no_challenge(s: Spec) -> None:
    del s["components"]["responses"]["Unauthenticated"]["headers"]["WWW-Authenticate"]


def _fetch_metadata_only(s: Spec) -> None:
    s["components"]["x-aegis-csrf-policy"]["origin"] = "Sec-Fetch-Site: same-origin suffices."


def _no_csrf_policy(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}/cancel", "post")["x-aegis-csrf"]


def _no_csrf_problem(s: Spec) -> None:
    del s["components"]["responses"]["ForbiddenUnsafe"]["content"]["application/problem+json"][
        "examples"
    ]["csrf-failed"]


def _closed_response(s: Spec) -> None:
    s["components"]["schemas"]["Job"]["additionalProperties"] = False


def _closed_status(s: Spec) -> None:
    s["components"]["schemas"]["Job"]["properties"]["status"] = {
        "$ref": "#/components/schemas/JobStatusFilter"
    }


def _open_filter(s: Spec) -> None:
    params = _op(s, "/api/v1/jobs", "get")["parameters"]
    status = next(p for p in params if p.get("name") == "status")
    status["schema"]["items"] = {"$ref": "#/components/schemas/JobStatus"}


def _no_tiebreaker(s: Spec) -> None:
    del _op(s, "/api/v1/jobs", "get")["x-aegis-sort-tiebreaker"]


def _no_cursor_expiry(s: Spec) -> None:
    del s["components"]["responses"]["BadRequest"]["content"]["application/problem+json"][
        "examples"
    ]["cursor-expired"]


def _no_key_conflict(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}/cancel", "post")["responses"]["422"]


def _no_replay_header(s: Spec) -> None:
    del s["components"]["responses"]["JobAccepted"]["headers"]["Idempotent-Replayed"]


def _cancel(s: Spec) -> dict[str, Any]:
    return _op(s, "/api/v1/jobs/{job_id}/cancel", "post")


def _replay_before_authz(s: Spec) -> None:
    _cancel(s)["x-aegis-evaluation-order"] = [
        "authentication",
        "csrf",
        "idempotency",
        "permission",
        "visibility",
        "state",
    ]


def _global_key_namespace(s: Spec) -> None:
    _cancel(s)["x-aegis-idempotency"]["namespace"] = "global"


def _unbound_key(s: Spec) -> None:
    _cancel(s)["x-aegis-idempotency"]["binding"] = ["operation"]


def _store_errors(s: Spec) -> None:
    _cancel(s)["x-aegis-idempotency"]["stored"] = [202, 409]


def _replay_to_denied(s: Spec) -> None:
    for sc in _cancel(s)["x-aegis-idempotency"]["scenarios"]:
        if sc["name"] == "revoked-permission":
            sc["replayed"] = True


def _drop_scope_scenario(s: Spec) -> None:
    idem = _cancel(s)["x-aegis-idempotency"]
    idem["scenarios"] = [sc for sc in idem["scenarios"] if sc["name"] != "changed-scope"]


def _replay_header_on_403(s: Spec) -> None:
    s["components"]["responses"]["ForbiddenUnsafe"]["headers"]["Idempotent-Replayed"] = {
        "$ref": "#/components/headers/Idempotent-Replayed"
    }


def _snapshot_paging(s: Spec) -> None:
    _op(s, "/api/v1/jobs", "get")["x-aegis-pagination"]["mode"] = "snapshot"


def _vague_paging(s: Spec) -> None:
    _op(s, "/api/v1/jobs", "get")["x-aegis-pagination"]["concurrent-changes"] = "Pages never skip."


def _idem(s: Spec) -> dict[str, Any]:
    idem: dict[str, Any] = _cancel(s)["x-aegis-idempotency"]
    return idem


def _nonwaiting_claim(s: Spec) -> None:
    _idem(s)["concurrency"] += " A second request gets 409 idempotency-key-in-use without waiting."


def _no_contention_bound(s: Spec) -> None:
    del _idem(s)["contention-bound"]


def _no_rollback_rule(s: Spec) -> None:
    del _idem(s)["interruption"]


def _no_retry_after_on_409(s: Spec) -> None:
    del s["components"]["responses"]["CancelConflict"]["headers"]["Retry-After"]


def _no_job_busy(s: Spec) -> None:
    examples = s["components"]["responses"]["CancelConflict"]["content"]
    del examples["application/problem+json"]["examples"]["job-busy"]


def _ttl_start_unstated(s: Spec) -> None:
    _idem(s)["retention"] = "24 hours"


def _concurrent_without_ending(s: Spec) -> None:
    for sc in _idem(s)["scenarios"]:
        if sc["name"] == "concurrent-repeat-committed":
            del sc["first-request"]


def _bound_without_retry_after(s: Spec) -> None:
    for sc in _idem(s)["scenarios"]:
        if sc["name"] == "concurrent-repeat-bound":
            del sc["retry-after"]


def _per_wait_bound(s: Spec) -> None:
    _idem(s)["contention-bound"]["applies-to"] = (
        "Each wait for a lock may take up to 2 seconds (lock_timeout)."
    )


def _failures_as_contention(s: Spec) -> None:
    bound = _idem(s)["contention-bound"]
    bound["applies-to"] = bound["applies-to"].replace(
        "Any other failure is not contention", "Any failure is reported the same way"
    )


MUTATIONS: dict[str, tuple[Callable[[Spec], None], str]] = {
    "contention bound per wait": (_per_wait_bound, "one deadline for all waits"),
    "failures reported as contention": (_failures_as_contention, "keep other failures"),
    "nonwaiting same-key claim": (_nonwaiting_claim, "must not promise"),
    "contention bound missing": (_no_contention_bound, "must state contention-bound"),
    "rollback behaviour missing": (_no_rollback_rule, "must state interruption"),
    "retryable 409 without Retry-After": (_no_retry_after_on_409, "need the Retry-After header"),
    "job lock bound without job-busy": (_no_job_busy, "job-busy is needed"),
    "TTL start unstated": (_ttl_start_unstated, "when the 24 hours start"),
    "concurrent scenario without ending": (_concurrent_without_ending, "how the first request"),
    "bound scenario without Retry-After": (_bound_without_retry_after, "needs the Retry-After"),
    "idempotency before authorisation": (_replay_before_authz, "before any idempotency lookup"),
    "global key namespace": (_global_key_namespace, "per-principal namespace"),
    "key not bound to target": (_unbound_key, "bound to the operation and the target"),
    "errors stored for replay": (_store_errors, "only authorised 202"),
    "denied caller replayed": (_replay_to_denied, "denied callers are never replayed"),
    "changed-scope scenario missing": (_drop_scope_scenario, "missing replay scenarios"),
    "replay header on 403": (_replay_header_on_403, "never see Idempotent-Replayed"),
    "snapshot paging claimed": (_snapshot_paging, "live-keyset"),
    "concurrent changes undescribed": (_vague_paging, "moved sort keys"),
    "401 without challenge": (_no_challenge, "401 must send the required challenge"),
    "Fetch Metadata instead of Origin": (_fetch_metadata_only, "HTTPS Referer when Origin"),
    "unsafe op without CSRF policy": (_no_csrf_policy, "x-aegis-csrf-policy"),
    "unsafe op without csrf-failed": (_no_csrf_problem, "csrf-failed problem"),
    "closed response object": (_closed_response, "response objects must stay open"),
    "closed response enum": (_closed_status, "response enumerations must be open"),
    "open request filter": (_open_filter, "must use a closed enum"),
    "sort without tie-breaker": (_no_tiebreaker, "tie-breaker"),
    "cursor expiry undocumented": (_no_cursor_expiry, "cursor-expired"),
    "idempotency without 422": (_no_key_conflict, "idempotency-key-reused"),
    "idempotency without replay header": (_no_replay_header, "Idempotent-Replayed header"),
    "extra public operation": (_make_public, "public operations"),
    "protected op without 401": (_drop_401, "must document 401"),
    "unsafe op without CSRF": (_drop_csrf, "needs X-CSRFToken"),
    "error not problem+json": (_json_error, "errors must be application/problem+json"),
    "collection without cursor": (_drop_cursor, "need limit and cursor"),
    "unversioned path": (_unversioned, "path must be /api/v1/"),
    "absolute server": (_absolute_server, "same-origin relative server"),
    "unreviewed auth scheme": (_bearer, "unexpected schemes"),
    "202 without job reference": (_sync_202, "JobAccepted"),
    "invalid example": (_bad_example, "example invalid"),
    "cacheable protected response": (_cacheable, "Cache-Control: no-store"),
    "protected op without permission": (_no_permission, "x-aegis-permission"),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_rules_catch_contract_defects(spec: Spec, name: str) -> None:
    mutate, expected = MUTATIONS[name]
    broken = rules.mutated(spec)
    mutate(broken)
    violations = rules.all_violations(broken)
    assert any(expected in v for v in violations), violations


# F-024: a v1.0 client must decode later v1 responses; requests stay strict.


def _later_job(spec: Spec) -> dict[str, Any]:
    ok = _op(spec, "/api/v1/jobs/{job_id}", "get")["responses"]["200"]
    job: dict[str, Any] = dict(ok["content"]["application/json"]["example"])
    job.update(status="paused", is_terminal=False, estimated_completion="2026-12-16T13:00:00Z")
    job["progress"] = {"completed": 1, "total": 4, "unit": "domains"}
    return job


def test_old_clients_decode_later_additive_responses(spec: Spec) -> None:
    job = _later_job(spec)
    assert rules.schema_errors(spec, {"$ref": "#/components/schemas/Job"}, job) == []
    session = {
        "principal": {
            "id": "0b6f3c1e-2a7d-4c55-9a43-7c1f0e9d2b10",
            "display_name": "x",
            "kind": "delegated_operator",
            "locale": "en",
        },
        "csrf_token": "t",
        "expires_at": "2026-12-16T20:00:00Z",
        "idle_timeout_seconds": 900,
    }
    assert rules.schema_errors(spec, {"$ref": "#/components/schemas/Session"}, session) == []


def test_unknown_states_still_say_whether_to_poll(spec: Spec) -> None:
    job = _later_job(spec)
    del job["is_terminal"]
    assert rules.schema_errors(spec, {"$ref": "#/components/schemas/Job"}, job)


def test_request_filters_reject_unknown_states(spec: Spec) -> None:
    schema = {"$ref": "#/components/schemas/JobStatusFilter"}
    assert rules.schema_errors(spec, schema, "running") == []
    assert rules.schema_errors(spec, schema, "paused")


def test_cancellation_replay_examples_keep_the_job_identity(spec: Spec) -> None:
    accepted = spec["components"]["responses"]["JobAccepted"]["content"]["application/json"]
    examples = {name: ex["value"] for name, ex in accepted["examples"].items()}
    assert {"running-job", "queued-job", "repeat-without-key", "replay-with-key"} <= set(examples)
    first, replay = examples["running-job"], examples["replay-with-key"]
    assert replay == first  # the stored first response, not the current state
    assert examples["repeat-without-key"]["id"] == first["id"]
    for value in examples.values():
        assert value["href"] == f"/api/v1/jobs/{value['id']}"
    conflict = rules.problem_codes(
        spec, _op(spec, "/api/v1/jobs/{job_id}/cancel", "post")["responses"]["409"]
    )
    assert {"job-finished", "job-not-cancellable", "idempotency-key-in-use", "job-busy"} <= conflict


def test_unauthenticated_challenge_and_csrf_rule(spec: Spec) -> None:
    header = spec["components"]["headers"]["WWW-Authenticate"]
    assert header["schema"]["const"] == 'AEGIS-Session realm="aegis"'
    policy = spec["components"]["x-aegis-csrf-policy"]
    assert rules.csrf_policy_violations(policy) == []


def test_contract_digest_matches_the_recorded_lock_candidate() -> None:
    """Any edit to the contract must also update the recorded digest, so a locked revision
    cannot change silently. The PO lock names this digest (ADR-014)."""
    import hashlib

    recorded = (rules.CONTRACT.parent / "aegis-api-v1.yaml.sha256").read_text().split()
    assert recorded[1] == "contracts/openapi/aegis-api-v1.yaml"
    assert hashlib.sha256(rules.CONTRACT.read_bytes()).hexdigest() == recorded[0]
