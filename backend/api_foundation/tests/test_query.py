# SPDX-License-Identifier: AGPL-3.0-only
"""Strict query parsing, exercised with the contract's listJobs parameters."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from aegis_api.query import QueryParam
from harness.views import LIST_JOBS_QUERY
from tests.contract import problem_errors, spec

HOST = "aegis.example.test"
URL = "/__harness__/list-jobs-query"


@pytest.fixture
def client() -> Client:
    return Client(HTTP_HOST=HOST, raise_request_exception=False)


def _resolve(node: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        target: Any = spec()
        for part in node["$ref"].lstrip("#/").split("/"):
            target = target[part]
        node = target
    return node


def contract_params() -> dict[str, dict[str, Any]]:
    op = spec()["paths"]["/api/v1/jobs"]["get"]
    params = [_resolve(p) for p in op["parameters"]]
    return {p["name"]: p for p in params if p["in"] == "query"}


def test_declaration_matches_the_contract() -> None:
    declared = {p.name: p for p in LIST_JOBS_QUERY}
    contract = contract_params()
    assert set(declared) == set(contract)
    for name, param in contract.items():
        mine: QueryParam = declared[name]
        schema = _resolve(param["schema"])
        if schema.get("type") == "integer":
            assert (mine.kind, mine.minimum, mine.maximum, mine.default) == (
                "integer",
                schema["minimum"],
                schema["maximum"],
                schema["default"],
            )
        elif schema.get("type") == "array":
            assert mine.kind == "enum-list"
            assert (param["style"], param["explode"]) == ("form", False)
            assert mine.choices == tuple(_resolve(schema["items"])["enum"])
        elif "enum" in schema:
            assert (mine.kind, mine.choices, mine.default) == (
                "enum",
                tuple(schema["enum"]),
                schema.get("default"),
            )
        elif schema.get("format") == "date-time":
            assert mine.kind == "date-time"
        else:
            assert mine.kind == "string"
            assert mine.max_length == schema.get("maxLength")
            assert mine.min_length == schema.get("minLength")
            assert f"^{mine.pattern}$" == schema["pattern"]


def test_defaults_and_typed_values(client: Client) -> None:
    assert client.get(URL).json() == {
        "limit": 50,
        "cursor": None,
        "status": None,
        "kind": None,
        "created_after": None,
        "created_before": None,
        "sort": "-created_at",
    }
    body = client.get(
        URL,
        {
            "limit": "200",
            "status": "running,queued",
            "kind": "dns.refresh",
            "created_after": "2026-12-17T01:00:00Z",
            "created_before": "2026-12-17T03:00:00.5+01:00",
            "sort": "updated_at",
        },
    ).json()
    assert body["limit"] == 200 and body["status"] == ["running", "queued"]
    assert body["created_after"] == "2026-12-17T01:00:00+00:00"


def problem(client: Client, query: str) -> dict[str, Any]:
    response = client.get(f"{URL}?{query}")
    assert response.status_code == 400
    assert response["Content-Type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert problem_errors(body) == []
    return body


@pytest.mark.parametrize(
    ("query", "code", "pointer", "error"),
    [
        ("stauts=running", "unknown-parameter", "#/query/stauts", "unknown-parameter"),
        ("format=json", "unknown-parameter", "#/query/format", "unknown-parameter"),
        ("Limit=5", "unknown-parameter", "#/query/Limit", "unknown-parameter"),
        ("limit=0", "validation-error", "#/query/limit", "out-of-range"),
        ("limit=201", "validation-error", "#/query/limit", "out-of-range"),
        ("limit=5.0", "validation-error", "#/query/limit", "invalid-integer"),
        ("limit=%205", "validation-error", "#/query/limit", "invalid-integer"),
        ("limit=99999999999999999999", "validation-error", "#/query/limit", "invalid-integer"),
        ("limit=", "validation-error", "#/query/limit", "empty-value"),
        ("limit=5&limit=6", "validation-error", "#/query/limit", "repeated"),
        ("status=paused", "validation-error", "#/query/status", "invalid-choice"),
        ("status=running,running", "validation-error", "#/query/status", "duplicate-value"),
        ("status=running,", "validation-error", "#/query/status", "invalid-choice"),
        ("sort=id", "validation-error", "#/query/sort", "invalid-choice"),
        ("kind=DNS", "validation-error", "#/query/kind", "invalid-format"),
        ("cursor=a%2Fb", "validation-error", "#/query/cursor", "invalid-format"),
        ("cursor=" + "a" * 513, "validation-error", "#/query/cursor", "too-long"),
        (
            "created_after=2026-12-17",
            "validation-error",
            "#/query/created_after",
            "invalid-date-time",
        ),
        (
            "created_after=2026-12-17T01:00:00",
            "validation-error",
            "#/query/created_after",
            "invalid-date-time",
        ),
        (
            "created_after=2026-13-17T01:00:00Z",
            "validation-error",
            "#/query/created_after",
            "invalid-date-time",
        ),
    ],
)
def test_strict_rejections(client: Client, query: str, code: str, pointer: str, error: str) -> None:
    body = problem(client, query)
    assert body["code"] == code
    assert {"pointer": pointer, "code": error} == {
        k: body["errors"][0][k] for k in ("pointer", "code")
    }


def test_all_value_errors_are_reported_together(client: Client) -> None:
    body = problem(client, "limit=0&sort=id&status=paused")
    assert [e["pointer"] for e in body["errors"]] == [
        "#/query/limit",
        "#/query/status",
        "#/query/sort",
    ]


def test_unknown_names_are_reported_before_value_errors(client: Client) -> None:
    body = problem(client, "limit=0&b=1&a=2")
    assert body["code"] == "unknown-parameter"
    assert [e["pointer"] for e in body["errors"]] == ["#/query/a", "#/query/b"]


def test_operations_without_parameters_reject_any_query(client: Client) -> None:
    response = client.get("/api/v1/meta?x=1")
    assert response.status_code == 400
    assert response.json()["code"] == "unknown-parameter"
