# SPDX-License-Identifier: AGPL-3.0-only
"""F-030: query error pointers are RFC 6901 JSON Pointers in URI fragment form.

Each decoded parameter name is one reference token: ``~`` becomes ``~0`` and ``/`` becomes
``~1`` (RFC 6901 section 3); the fragment is UTF-8 and percent-encoded where needed
(section 6). Decoding the pointer must give back exactly the parameter name.
"""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

import pytest
from django.test import Client

from aegis.api.problems import ProblemError
from aegis.api.query import QueryParam, parse_query, query_pointer
from tests.api.contract import problem_errors

URL = "/__test__/list-jobs-query"
# Characters RFC 3986 allows in a fragment (pchar / "/" / "?"), plus "%" for escapes.
FRAGMENT = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~!$&'()*+,;=:@/?%")

CASES = [
    ("limit", "#/query/limit"),  # ordinary name: unchanged
    ("created_after", "#/query/created_after"),
    ("sample/name~test", "#/query/sample~1name~0test"),
    ("a/b", "#/query/a~1b"),
    ("~1", "#/query/~01"),  # a literal "~1" must not read back as "/"
    ("100%", "#/query/100%25"),
    ("%2F", "#/query/%252F"),
    ("naïve", "#/query/na%C3%AFve"),
    ("名前", "#/query/%E5%90%8D%E5%89%8D"),
    ("a b", "#/query/a%20b"),
    ("x#y", "#/query/x%23y"),
]


def decode(pointer: str) -> list[str]:
    """Pointer tokens after the fragment and JSON Pointer decoding (RFC 6901 sections 4, 6)."""
    assert pointer.startswith("#")
    tokens = urllib.parse.unquote(pointer[1:], errors="strict").split("/")[1:]
    return [t.replace("~1", "/").replace("~0", "~") for t in tokens]


@pytest.mark.parametrize(("name", "pointer"), CASES)
def test_pointer_is_one_escaped_token(name: str, pointer: str) -> None:
    assert query_pointer(name) == pointer
    assert set(pointer[1:]) <= FRAGMENT
    assert decode(pointer) == ["query", name]


@pytest.mark.parametrize(("name", "pointer"), CASES)
def test_parser_reports_unknown_names_with_the_pointer(name: str, pointer: str) -> None:
    with pytest.raises(ProblemError) as raised:
        parse_query({name: ["1"]}, ())
    assert raised.value.problem_code == "unknown-parameter"
    assert [e.pointer for e in raised.value.errors] == [pointer]


def test_value_errors_use_the_same_pointer() -> None:
    declared = (QueryParam("a/b~c", "integer"),)
    with pytest.raises(ProblemError) as raised:
        parse_query({"a/b~c": ["x"]}, declared)
    assert raised.value.problem_code == "validation-error"
    assert [e.pointer for e in raised.value.errors] == ["#/query/a~1b~0c"]


def problem(client: Client, raw_query: str) -> dict[str, Any]:
    response = client.get(f"{URL}?{raw_query}")
    assert response.status_code == 400
    body: dict[str, Any] = json.loads(response.content)
    assert problem_errors(body) == []
    assert body["code"] == "unknown-parameter"
    return body


@pytest.mark.parametrize(
    ("raw_query", "name"),
    [
        ("sample/name~test=1", "sample/name~test"),  # literal slash and tilde in the query
        ("sample%2Fname%7Etest=1", "sample/name~test"),  # the same name percent-encoded
        ("100%25=1", "100%"),
        ("%252F=1", "%2F"),
        ("na%C3%AFve=1", "naïve"),
        ("%E5%90%8D%E5%89%8D=1", "名前"),
        ("~1=1", "~1"),
        ("limitt=1", "limitt"),  # ordinary misspelt name
    ],
)
def test_http_problems_point_at_the_decoded_name(client: Client, raw_query: str, name: str) -> None:
    body = problem(client, raw_query)
    [error] = body["errors"]
    assert error["code"] == "unknown-parameter"
    assert error["pointer"] == query_pointer(name)
    assert decode(error["pointer"]) == ["query", name]


def test_http_ordinary_names_are_unchanged(client: Client) -> None:
    response = client.get(f"{URL}?limit=0")
    body = json.loads(response.content)
    assert response.status_code == 400
    assert body["code"] == "validation-error"
    assert body["errors"][0]["pointer"] == "#/query/limit"
