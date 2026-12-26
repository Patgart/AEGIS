# SPDX-License-Identifier: AGPL-3.0-only
"""Protected-boundary verification with disposable fixtures (ADR-014, PO-009).

Exercises the shipped ``aegis.api.boundary`` and ``aegis.api.pagination`` components under
the production settings through the test-only views in ``tests.api.boundary_fixtures``
(synthetic sessions, permissions and jobs). This verifies the boundary rules, not
production readiness: session issuance and lifecycle (WP-004), the permission model and
scopes (WP-005) and the jobs runtime (WP-008/015) do not exist yet, and no protected
operation is registered under the default or development URL configurations.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from aegis.api.boundary import SESSION_COOKIE
from aegis.api.pagination import CURSOR_TTL_SECONDS
from tests.api import boundary_fixtures as fx
from tests.api.conftest import HOST, https_client

ORIGIN = f"https://{HOST}"
BASE = "/__test__/boundary"


@pytest.fixture(autouse=True)
def world() -> Iterator[fx.World]:
    fx.WORLD.jobs = fx.synthetic_jobs(12)
    fx.WORLD.now = None
    yield fx.WORLD
    fx.WORLD.jobs = {}
    fx.WORLD.now = None


def signed_in(name: str | None, **extra: Any) -> Client:
    # Django's test client turns CSRF checks off unless asked: these tests need them on.
    client = https_client(raise_request_exception=False, enforce_csrf_checks=True, **extra)
    if name is not None:
        client.cookies[SESSION_COOKIE] = f"synthetic-session-{name}"
    return client


def send(
    client: Client,
    method: str,
    path: str,
    body: bytes = b"",
    content_type: str = "application/json",
    /,
    **headers: str,
) -> Any:
    """Unsafe methods send exactly ``body`` (empty by default, as a browser ``fetch`` with
    no body does); Django's ``Client.post`` would otherwise send an empty multipart form."""
    any_client: Any = client
    if method == "get":
        return any_client.get(path, **headers)
    return any_client.generic(method.upper(), path, body, content_type=content_type, **headers)


def csrf_token(client: Client) -> str:
    response = client.get(f"{BASE}/session")
    assert response.status_code == 200
    token = response.json()["csrf_token"]
    assert client.cookies["csrftoken"].value  # Django's CSRF cookie was set
    return str(token)


def problem(response: Any) -> dict[str, Any]:
    assert response["Content-Type"] == "application/problem+json"
    body: dict[str, Any] = json.loads(response.content)
    assert body["type"] == f"urn:aegis:problem:{body['code']}"
    assert body["status"] == response.status_code
    assert body["request_id"] == response["X-Request-ID"]
    return body


def a_job(world: fx.World, status: str = "running", visible: set[str] | None = None) -> str:
    job = next(j for j in world.jobs.values() if j.status == status)
    if visible is not None:
        job.visible_to = visible
    return job.id


UNKNOWN_JOB = "0f8fad5b-d9cb-469f-a165-70867728950e"


# --- authentication challenge ---------------------------------------------------------------


@pytest.mark.parametrize("cookie", [None, "synthetic-session-mallory", ""])
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/session"),
        ("get", "/jobs"),
        ("get", f"/jobs/{UNKNOWN_JOB}"),
        ("post", f"/jobs/{UNKNOWN_JOB}/cancel"),
    ],
)
def test_no_valid_session_is_401_with_the_challenge(
    cookie: str | None, method: str, path: str
) -> None:
    client = https_client(raise_request_exception=False, enforce_csrf_checks=True)
    if cookie is not None:
        client.cookies[SESSION_COOKIE] = cookie
    # Forged-looking headers do not change the answer: authentication runs first.
    response = getattr(client, method)(
        BASE + path, HTTP_ORIGIN="https://evil.example.test", HTTP_SEC_FETCH_SITE="cross-site"
    )
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == 'AEGIS-Session realm="aegis"'
    assert response["Cache-Control"] == "no-store"
    body = problem(response)
    assert body["code"] == "unauthenticated"
    assert body["title"] == "Authentication required"


def test_session_fixture_returns_principal_and_csrf_token() -> None:
    client = signed_in("carol")
    response = client.get(f"{BASE}/session")
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    body = response.json()
    assert set(body) == {"principal", "csrf_token", "expires_at"}
    assert body["principal"]["display_name"] == "Synthetic Carol"
    assert body["csrf_token"]


# --- CSRF, Origin, Referer and Fetch Metadata -------------------------------------------------

GOOD = {"HTTP_ORIGIN": ORIGIN}

# (headers besides the token, expected status) for an otherwise valid cancel request.
UNSAFE_CASES: list[tuple[str, dict[str, str], int]] = [
    ("same-origin Origin", GOOD, 202),
    (
        "Origin wins over a foreign Referer",
        {**GOOD, "HTTP_REFERER": "https://evil.example.test/"},
        202,
    ),
    ("foreign Origin", {"HTTP_ORIGIN": "https://evil.example.test"}, 403),
    ("Origin with http scheme", {"HTTP_ORIGIN": f"http://{HOST}"}, 403),
    ("Origin on a subdomain", {"HTTP_ORIGIN": f"https://sub.{HOST}"}, 403),
    ("Origin on another port", {"HTTP_ORIGIN": f"https://{HOST}:8443"}, 403),
    ("Origin null", {"HTTP_ORIGIN": "null"}, 403),
    (
        "foreign Origin with a good Referer",
        {"HTTP_ORIGIN": "https://evil.example.test", "HTTP_REFERER": f"{ORIGIN}/jobs"},
        403,
    ),
    ("no Origin, same-origin HTTPS Referer", {"HTTP_REFERER": f"{ORIGIN}/jobs"}, 202),
    ("no Origin and no Referer", {}, 403),
    ("no Origin, http Referer", {"HTTP_REFERER": f"http://{HOST}/jobs"}, 403),
    ("no Origin, foreign Referer", {"HTTP_REFERER": "https://evil.example.test/jobs"}, 403),
    ("no Origin, subdomain Referer", {"HTTP_REFERER": f"https://sub.{HOST}/jobs"}, 403),
    ("no Origin, malformed Referer", {"HTTP_REFERER": "https://"}, 403),
    ("Sec-Fetch-Site same-origin", {**GOOD, "HTTP_SEC_FETCH_SITE": "same-origin"}, 202),
    ("Sec-Fetch-Site same-site", {**GOOD, "HTTP_SEC_FETCH_SITE": "same-site"}, 403),
    ("Sec-Fetch-Site cross-site", {**GOOD, "HTTP_SEC_FETCH_SITE": "cross-site"}, 403),
    ("Sec-Fetch-Site none", {**GOOD, "HTTP_SEC_FETCH_SITE": "none"}, 403),
    (
        "Sec-Fetch-Site same-origin cannot replace Origin",
        {"HTTP_ORIGIN": "https://evil.example.test", "HTTP_SEC_FETCH_SITE": "same-origin"},
        403,
    ),
    (
        "Sec-Fetch-Site same-origin cannot replace Referer",
        {"HTTP_SEC_FETCH_SITE": "same-origin"},
        403,
    ),
]


@pytest.mark.parametrize(
    ("case", "headers", "status"), UNSAFE_CASES, ids=[c[0] for c in UNSAFE_CASES]
)
def test_unsafe_request_origin_referer_and_fetch_metadata(
    world: fx.World, case: str, headers: dict[str, str], status: int
) -> None:
    client = signed_in("alice")
    token = csrf_token(client)
    job = a_job(world, "running")
    response = send(client, "post", f"{BASE}/jobs/{job}/cancel", HTTP_X_CSRFTOKEN=token, **headers)
    assert response.status_code == status, case
    assert response["Cache-Control"] == "no-store"
    if status == 202:
        assert world.jobs[job].status == "cancelling"
        assert response["Location"] == f"/api/v1/jobs/{job}"
    else:
        body = problem(response)
        assert body["code"] == "csrf-failed"
        assert body["detail"] == "Reload the page and try again."
        assert "Referer" not in json.dumps(body) and "Origin" not in json.dumps(body)
        assert world.jobs[job].status == "running"  # nothing happened


@pytest.mark.parametrize(
    "variant", ["no header", "wrong token", "no CSRF cookie", "token from another client"]
)
def test_unsafe_request_needs_the_csrf_token(world: fx.World, variant: str) -> None:
    client = signed_in("alice")
    token = csrf_token(client)
    headers = {**GOOD, "HTTP_X_CSRFTOKEN": token}
    if variant == "no header":
        del headers["HTTP_X_CSRFTOKEN"]
    elif variant == "wrong token":
        headers["HTTP_X_CSRFTOKEN"] = "x" * 64
    elif variant == "no CSRF cookie":
        del client.cookies["csrftoken"]
    else:
        headers["HTTP_X_CSRFTOKEN"] = csrf_token(signed_in("bob"))
        client.cookies["csrftoken"] = "y" * 32
    job = a_job(world, "running")
    response = send(client, "post", f"{BASE}/jobs/{job}/cancel", **headers)
    assert response.status_code == 403
    assert problem(response)["code"] == "csrf-failed"
    assert world.jobs[job].status == "running"


def test_unsafe_request_over_plain_http_never_reaches_the_view(world: fx.World) -> None:
    client = Client(
        HTTP_HOST=HOST, raise_request_exception=False, enforce_csrf_checks=True
    )  # no X-Forwarded-Proto
    client.cookies[SESSION_COOKIE] = "synthetic-session-alice"
    job = a_job(world, "running")
    response = send(client, "post", f"{BASE}/jobs/{job}/cancel", HTTP_ORIGIN=f"http://{HOST}")
    assert response.status_code == 301
    assert response["Location"].startswith("https://")
    assert world.jobs[job].status == "running"


def test_safe_methods_need_no_token_and_ignore_fetch_metadata() -> None:
    client = signed_in("bob")
    response = client.get(
        f"{BASE}/jobs", HTTP_ORIGIN="https://evil.example.test", HTTP_SEC_FETCH_SITE="cross-site"
    )
    assert response.status_code == 200
    # Same-origin isolation of reads relies on no CORS headers being sent.
    assert not [h for h in response.headers if h.lower().startswith("access-control-")]


# --- evaluation order, permission denial and scope-safe 404 -------------------------------------


def test_csrf_runs_before_permission(world: fx.World) -> None:
    client = signed_in("carol")  # no jobs.cancel
    token = csrf_token(client)
    job = a_job(world, "running")
    forged = send(
        client,
        "post",
        f"{BASE}/jobs/{job}/cancel",
        HTTP_X_CSRFTOKEN=token,
        HTTP_ORIGIN="https://evil.example.test",
    )
    assert problem(forged)["code"] == "csrf-failed"  # a forged request learns nothing more
    genuine = send(client, "post", f"{BASE}/jobs/{job}/cancel", HTTP_X_CSRFTOKEN=token, **GOOD)
    assert genuine.status_code == 403
    assert "WWW-Authenticate" not in genuine
    body = problem(genuine)
    assert body["code"] == "permission-denied"
    assert world.jobs[job].status == "running"


def test_permission_runs_before_visibility(world: fx.World) -> None:
    client = signed_in("bob")  # jobs.view only
    token = csrf_token(client)
    visible = a_job(world, "running")
    for target in (visible, UNKNOWN_JOB):
        response = send(
            client, "post", f"{BASE}/jobs/{target}/cancel", HTTP_X_CSRFTOKEN=token, **GOOD
        )
        assert response.status_code == 403
        assert problem(response)["code"] == "permission-denied"
    carol = signed_in("carol")
    for path in ("/jobs", f"/jobs/{visible}"):
        response = carol.get(BASE + path)
        assert response.status_code == 403
        assert problem(response)["code"] == "permission-denied"


def comparable(response: Any) -> tuple[int, dict[str, Any], list[tuple[str, str]]]:
    body = problem(response)
    body.pop("request_id")
    headers = sorted((k, v) for k, v in response.headers.items() if k != "X-Request-ID")
    return response.status_code, body, headers


def test_out_of_scope_and_missing_jobs_are_the_same_404(world: fx.World) -> None:
    hidden = a_job(world, "queued", visible={"alice"})
    bob = signed_in("bob")
    missing = comparable(bob.get(f"{BASE}/jobs/{UNKNOWN_JOB}"))
    out_of_scope = comparable(bob.get(f"{BASE}/jobs/{hidden}"))
    assert missing == out_of_scope
    assert missing[0] == 404 and missing[1]["code"] == "not-found"
    assert signed_in("alice").get(f"{BASE}/jobs/{hidden}").status_code == 200

    world.jobs[hidden].visible_to = {"bob"}
    alice = signed_in("alice")
    token = csrf_token(alice)
    cancel_hidden = send(
        alice, "post", f"{BASE}/jobs/{hidden}/cancel", HTTP_X_CSRFTOKEN=token, **GOOD
    )
    cancel_missing = send(
        alice, "post", f"{BASE}/jobs/{UNKNOWN_JOB}/cancel", HTTP_X_CSRFTOKEN=token, **GOOD
    )
    assert comparable(cancel_hidden) == comparable(cancel_missing)
    assert cancel_hidden.status_code == 404
    assert world.jobs[hidden].status == "queued"


# --- keyset paging through the fixture collection -----------------------------------------------


def walk_pages(client: Client, url: str) -> list[dict[str, Any]]:
    pages = []
    while url:
        response = client.get(url)
        assert response.status_code == 200, response.content
        body = response.json()
        pages.append({"body": body, "link": response.get("Link")})
        next_cursor = body["page"]["next_cursor"]
        url = response["Link"].split(">")[0].lstrip("<") if next_cursor else ""
        if next_cursor:
            assert f"cursor={next_cursor}" in url
        assert len(pages) < 50
    return pages


@pytest.mark.parametrize("sort", ["-created_at", "created_at", "updated_at", "-updated_at"])
def test_listing_follows_link_headers_across_ties(world: fx.World, sort: str) -> None:
    client = signed_in("bob")
    pages = walk_pages(client, f"{BASE}/jobs?sort={sort}&limit=5&status=queued,running,failed")
    ids = [item["id"] for p in pages for item in p["body"]["data"]]
    field = sort.lstrip("-")
    expected = sorted(
        (j for j in world.jobs.values() if j.status in {"queued", "running", "failed"}),
        key=lambda j: (getattr(j, field), j.id),
        reverse=sort.startswith("-"),
    )
    assert ids == [j.id for j in expected]
    assert pages[0]["body"]["page"]["previous_cursor"] is None
    assert pages[-1]["body"]["page"]["next_cursor"] is None
    for p in pages:
        assert p["body"]["page"]["limit"] == 5
        rels = {
            part.split('rel="')[1].rstrip('"') for part in (p["link"] or "").split(", ") if part
        }
        page = p["body"]["page"]
        assert rels == {
            r for r, c in (("next", page["next_cursor"]), ("prev", page["previous_cursor"])) if c
        }


def test_listing_previous_link_and_current_visibility(world: fx.World) -> None:
    alice = signed_in("alice")
    first = alice.get(f"{BASE}/jobs?limit=4").json()
    second_response = alice.get(f"{BASE}/jobs?limit=4&cursor={first['page']['next_cursor']}")
    second = second_response.json()
    prev_url = next(p for p in second_response["Link"].split(", ") if 'rel="prev"' in p)
    back = alice.get(prev_url.split(">")[0].lstrip("<")).json()
    assert [i["id"] for i in back["data"]] == [i["id"] for i in first["data"]]
    # A job that leaves alice's visibility is not returned on later pages.
    gone = second["data"][1]["id"]
    world.jobs[gone].visible_to = {"bob"}
    again = alice.get(f"{BASE}/jobs?limit=4&cursor={first['page']['next_cursor']}").json()
    assert gone not in [i["id"] for i in again["data"]]


@pytest.mark.parametrize(
    ("second_request", "code"),
    [
        ("bob", "invalid-cursor"),
        ("sort=created_at", "invalid-cursor"),
        ("status=queued", "invalid-cursor"),
        ("kind=example.other", "invalid-cursor"),
        ("expired", "cursor-expired"),
        ("altered", "invalid-cursor"),
    ],
)
def test_listing_cursor_problems(world: fx.World, second_request: str, code: str) -> None:
    world.now = 1_800_000_000
    alice = signed_in("alice")
    cursor = alice.get(f"{BASE}/jobs?limit=2").json()["page"]["next_cursor"]
    client, extra = alice, ""
    if second_request == "bob":
        client = signed_in("bob")
    elif second_request == "expired":
        world.now += CURSOR_TTL_SECONDS + 1
    elif second_request == "altered":
        cursor = cursor[:-2] + ("AA" if cursor[-2:] != "AA" else "BB")
    else:
        extra = "&" + second_request
    response = client.get(f"{BASE}/jobs?limit=2&cursor={cursor}{extra}")
    assert response.status_code == 400
    body = problem(response)
    assert body["code"] == code
    assert body["errors"] == [
        {"pointer": "#/query/cursor", "code": code, "detail": "Request the first page again."}
    ]


# --- protected URLs stay unavailable by default ---------------------------------------------------

# DEC-085: ``/api/v1/session`` is identity's getCurrentSession/createSession/deleteSession
# (staged revision 6) and is served; the jobs operations stay unavailable.
PROTECTED = [
    ("get", "/api/v1/jobs"),
    ("get", f"/api/v1/jobs/{UNKNOWN_JOB}"),
    ("post", f"/api/v1/jobs/{UNKNOWN_JOB}/cancel"),
    ("get", f"{BASE}/session"),
    ("get", f"{BASE}/jobs"),
    ("post", f"{BASE}/jobs/{UNKNOWN_JOB}/cancel"),
]


@pytest.mark.parametrize("urlconf", ["aegis.urls", "apidev.urls"])
@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_protected_urls_are_unavailable_under_default_settings(
    settings: Any, urlconf: str, method: str, path: str
) -> None:
    settings.ROOT_URLCONF = urlconf
    client = signed_in("alice")
    response = getattr(client, method)(path, **GOOD, HTTP_X_CSRFTOKEN="x" * 64)
    assert response.status_code == 404


BACKEND = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("settings_module", ["aegis.settings", "apidev.settings"])
def test_default_settings_load_no_paging_component(settings_module: str) -> None:
    """In a fresh interpreter with the default (or development) settings, serving the
    health and meta endpoints and identity's session operation does not import the paging
    component, and no setting names the boundary or paging. Since DEC-085 the boundary module
    is loaded: identity's views build on it (ADR-014 order of checks)."""
    code = (
        "import os, sys, django;"
        "os.environ.setdefault('AEGIS_SECRET_KEY', 'synthetic-' + 'k9Xq' * 20);"
        "os.environ.setdefault('AEGIS_ALLOWED_HOSTS', 'aegis.example.test');"
        f"os.environ['DJANGO_SETTINGS_MODULE'] = {settings_module!r};"
        "django.setup();"
        "from django.conf import settings;"
        "from django.test import Client;"
        "c = Client(HTTP_HOST='aegis.example.test', HTTP_X_FORWARDED_PROTO='https');"
        "paths = ('/api/v1/meta', '/api/v1/session', '/api/v1/jobs');"
        "codes = [c.get(p).status_code for p in paths];"
        "mods = ('aegis.api.pagination',);"
        "loaded = sorted(m for m in sys.modules if m in mods);"
        "rf = repr(settings.REST_FRAMEWORK);"
        "named = 'boundary' in rf or 'pagination' in rf;"
        "print(codes, loaded, named); assert not loaded and not named, (loaded, named)"
    )
    env = {**os.environ, "PYTHONPATH": f"{BACKEND / 'src'}{os.pathsep}{BACKEND}"}
    env.pop("DJANGO_SETTINGS_MODULE", None)
    env.pop("AEGIS_SECRET_KEY", None)
    # Fixed code and the current interpreter; no external input.
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    # Both URL configurations serve getApiMeta since the candidate integration (PO-002) and
    # identity's getCurrentSession since DEC-085 (401 without a session); jobs stay 404.
    assert result.stdout.strip().startswith("[200, 401, 404]")


# --- F-033: header-only token source and JSON-only bodies (COORD-20261217-PO-010) ----------


def cancel(
    world: fx.World, client: Client, body: bytes, content_type: str, /, **headers: str
) -> Any:
    job = a_job(world, "running")
    response = send(client, "post", f"{BASE}/jobs/{job}/cancel", body, content_type, **headers)
    return response, job


@pytest.mark.parametrize(
    "header", [None, "x" * 64, "short"], ids=["no header", "bad header", "malformed header"]
)
def test_form_field_token_never_replaces_the_header(world: fx.World, header: str | None) -> None:
    client = signed_in("alice")
    token = csrf_token(client)
    headers = dict(GOOD)
    if header is not None:
        headers["HTTP_X_CSRFTOKEN"] = header
    form = f"csrfmiddlewaretoken={token}".encode()
    for content_type in ("application/x-www-form-urlencoded", "multipart/form-data; boundary=B"):
        body = (
            form
            if "urlencoded" in content_type
            else (
                b'--B\r\nContent-Disposition: form-data; name="csrfmiddlewaretoken"\r\n\r\n'
                + token.encode()
                + b"\r\n--B--\r\n"
            )
        )
        response, job = cancel(world, client, body, content_type, **headers)
        assert response.status_code == 403, content_type
        assert problem(response)["code"] == "csrf-failed"
        assert world.jobs[job].status == "running"


UNSUPPORTED_BODIES = [
    ("application/x-www-form-urlencoded", b"a=1"),
    (
        "multipart/form-data; boundary=B",
        b'--B\r\nContent-Disposition: form-data; name="a"\r\n\r\n1\r\n--B--\r\n',
    ),
    ("text/plain", b'{"a": 1}'),
    ("text/plain;charset=UTF-8", b"x"),
    ("application/xml", b"<a/>"),
    ("application/jsonx", b"{}"),
    ("application/merge-patch+json", b"{}"),
    ("", b"{}"),
]


@pytest.mark.parametrize(
    ("content_type", "body"), UNSUPPORTED_BODIES, ids=[c or "none" for c, _ in UNSUPPORTED_BODIES]
)
def test_unsupported_bodies_are_415_even_when_the_handler_ignores_the_body(
    world: fx.World, content_type: str, body: bytes
) -> None:
    client = signed_in("alice")
    token = csrf_token(client)
    response, job = cancel(world, client, body, content_type, HTTP_X_CSRFTOKEN=token, **GOOD)
    assert response.status_code == 415
    assert problem(response)["code"] == "unsupported-media-type"
    assert response["Cache-Control"] == "no-store"
    assert world.jobs[job].status == "running"


def test_announced_chunked_body_counts_as_a_body(world: fx.World) -> None:
    client = signed_in("alice")
    token = csrf_token(client)
    response, job = cancel(
        world,
        client,
        b"",
        "text/plain",
        HTTP_X_CSRFTOKEN=token,
        HTTP_TRANSFER_ENCODING="chunked",
        **GOOD,
    )
    assert response.status_code == 415
    assert world.jobs[job].status == "running"


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/json", b"{}"),
        ("application/json; charset=utf-8", b'{"reason": "synthetic"}'),
        ("APPLICATION/JSON", b"{}"),
        ("application/json", b""),
        ("text/plain", b""),
        ("application/x-www-form-urlencoded", b""),
        ("", b""),
    ],
)
def test_valid_header_with_json_or_empty_body_is_accepted(
    world: fx.World, content_type: str, body: bytes
) -> None:
    client = signed_in("alice")
    token = csrf_token(client)
    response, job = cancel(world, client, body, content_type, HTTP_X_CSRFTOKEN=token, **GOOD)
    assert response.status_code == 202, response.content
    assert world.jobs[job].status == "cancelling"


def test_body_check_keeps_the_evaluation_order(world: fx.World) -> None:
    form = (b"a=1", "application/x-www-form-urlencoded")
    # Authentication first: no session is 401 whatever the body.
    response, job = cancel(world, signed_in(None), *form, **GOOD)
    assert response.status_code == 401
    # CSRF before the body check.
    alice = signed_in("alice")
    token = csrf_token(alice)
    response, job = cancel(
        world, alice, *form, HTTP_X_CSRFTOKEN=token, HTTP_ORIGIN="https://evil.example.test"
    )
    assert problem(response)["code"] == "csrf-failed"
    # The body check before permission: a form post is refused without probing permissions.
    carol = signed_in("carol")
    carol_token = csrf_token(carol)
    response, job = cancel(world, carol, *form, HTTP_X_CSRFTOKEN=carol_token, **GOOD)
    assert problem(response)["code"] == "unsupported-media-type"
    response, job = cancel(
        world, carol, b"{}", "application/json", HTTP_X_CSRFTOKEN=carol_token, **GOOD
    )
    assert problem(response)["code"] == "permission-denied"
    assert world.jobs[job].status == "running"


def test_csrf_check_does_not_consume_the_body() -> None:
    """The header-only view must leave the original request unread for the handler."""
    from django.test import RequestFactory
    from rest_framework.parsers import JSONParser
    from rest_framework.request import Request

    from aegis.api.boundary import enforce_unsafe_request

    factory = RequestFactory(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https")
    probe = factory.get("/")
    from django.middleware.csrf import get_token

    token = get_token(probe)
    raw = factory.post(
        "/x",
        data=b'{"k": "v"}',
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
        HTTP_ORIGIN=ORIGIN,
    )
    raw.COOKIES["csrftoken"] = probe.META["CSRF_COOKIE"]
    request = Request(raw, parsers=[JSONParser()])
    enforce_unsafe_request(request)
    assert not hasattr(raw, "_post")  # Django never parsed the original as a form
    assert request.data == {"k": "v"}


# --- F-034: bounded reason codes in the log --------------------------------------------------

MARKER = "synthetic-marker-7f3c9e"

LEAK_CASES: list[tuple[str, dict[str, str], str]] = [
    ("foreign Origin", {"HTTP_ORIGIN": f"https://{MARKER}.example.test"}, "origin-mismatch"),
    (
        "foreign Referer",
        {"HTTP_REFERER": f"https://{MARKER}.example.test/p?q={MARKER}"},
        "referer-mismatch",
    ),
    ("http Referer", {"HTTP_REFERER": f"http://{HOST}/p?q={MARKER}"}, "referer-insecure"),
    ("malformed Referer", {"HTTP_REFERER": f"https://?{MARKER}"}, "referer-malformed"),
    (
        "Sec-Fetch-Site",
        {**GOOD, "HTTP_SEC_FETCH_SITE": f"cross-site-{MARKER}"},
        "fetch-site-not-same-origin",
    ),
    ("bad token", {**GOOD, "TOKEN": f"{MARKER}"}, "token-invalid"),
    ("no header", {**GOOD, "TOKEN": ""}, "token-header-missing"),
]


@pytest.mark.parametrize(("case", "headers", "code"), LEAK_CASES, ids=[c[0] for c in LEAK_CASES])
def test_rejections_log_only_a_reason_code_and_the_request_id(
    world: fx.World, caplog: pytest.LogCaptureFixture, case: str, headers: dict[str, str], code: str
) -> None:
    from aegis.api.boundary import REASON_CODES

    client = signed_in("alice")
    headers = dict(headers)
    token = headers.pop("TOKEN", csrf_token(client))
    if token:
        headers["HTTP_X_CSRFTOKEN"] = token
    caplog.clear()
    with caplog.at_level("DEBUG"):
        response, job = cancel(world, client, b"", "application/json", **headers)
    assert problem(response)["code"] == "csrf-failed"
    assert MARKER not in response.content.decode()
    assert MARKER not in caplog.text, caplog.text
    records = [r for r in caplog.records if r.name == "aegis.api.boundary"]
    assert len(records) == 1
    message = records[0].getMessage()
    assert message == f"csrf-failed reason={code} request_id={response['X-Request-ID']}"
    assert code in REASON_CODES
    assert world.jobs[job].status == "running"


def test_every_django_csrf_reason_maps_to_a_bounded_code() -> None:
    from django.middleware import csrf

    from aegis.api.boundary import reason_code

    expected = {
        csrf.REASON_BAD_ORIGIN % MARKER: "origin-mismatch",
        csrf.REASON_NO_REFERER: "referer-missing",
        csrf.REASON_BAD_REFERER % MARKER: "referer-mismatch",
        csrf.REASON_MALFORMED_REFERER: "referer-malformed",
        csrf.REASON_INSECURE_REFERER: "referer-insecure",
        csrf.REASON_NO_CSRF_COOKIE: "cookie-missing",
        f"CSRF cookie {csrf.REASON_INCORRECT_LENGTH}.": "cookie-invalid",
        csrf.REASON_CSRF_TOKEN_MISSING: "token-missing",
        "CSRF token from the 'X-Csrftoken' HTTP header has incorrect length.": "token-invalid",
        "CSRF token from the 'X-Csrftoken' HTTP header incorrect.": "token-invalid",
        f"unexpected {MARKER}": "other",
    }
    assert {reason: reason_code(reason) for reason in expected} == expected
