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
    return rules.load_contract()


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


def test_no_api_endpoint_is_served_before_the_contract_is_locked() -> None:
    for path in ("/api/v1/meta", "/api/v1/session", "/api/v1/jobs"):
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
    ok["content"]["application/json"]["example"]["status"] = "paused"


def _cacheable(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}", "get")["responses"]["200"]["headers"]["Cache-Control"]


def _no_permission(s: Spec) -> None:
    del _op(s, "/api/v1/jobs/{job_id}/cancel", "post")["x-aegis-permission"]


MUTATIONS: dict[str, tuple[Callable[[Spec], None], str]] = {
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
