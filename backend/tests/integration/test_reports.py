"""WP-008-01 evidence: report intake contract (docs/api/REPORTS.md; AC-06, AC-07 cases).

Real PostgreSQL with the runtime role. Synthetic bytes only. World from test_identity:
Tenant A (admin alice, viewer carol), Tenant B (admins bob and carol).
"""

from __future__ import annotations

import gzip
import hashlib
import http.client
import io
import json
import socket
import threading
import time
import uuid
import zipfile
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.main import create_app
from tests.integration import test_identity
from tests.integration.test_identity import (
    ORIGIN,
    PASSWORDS,
    World,
    audit_rows,
    login,
    settings_for,
    superuser,
    unsafe,
)

world = test_identity.world

XML = {"Content-Type": "application/xml"}


def synthetic(n: int, size: int | None = None) -> bytes:
    """A minimal valid RFC 7489 aggregate report, unique per n, optionally padded."""
    doc = (
        '<?xml version="1.0"?><feedback><report_metadata><org_name>receiver.example'
        "</org_name><email>r@receiver.example</email>"
        f"<report_id>synthetic-{n}</report_id><date_range><begin>1796947200</begin>"
        "<end>1797033599</end></date_range></report_metadata><policy_published>"
        "<domain>example.com</domain><p>none</p></policy_published><record><row>"
        "<source_ip>192.0.2.1</source_ip><count>1</count><policy_evaluated>"
        "<disposition>none</disposition><dkim>pass</dkim><spf>pass</spf>"
        "</policy_evaluated></row><identifiers><header_from>example.com</header_from>"
        "</identifiers></record></feedback>"
    ).encode()
    if size is not None:
        assert size >= len(doc)
        doc = doc[: -len(b"</feedback>")] + b" " * (size - len(doc)) + b"</feedback>"
    return doc


def url(tenant: uuid.UUID, *rest: str) -> str:
    return "/".join([f"/api/v1/tenants/{tenant}/reports", *rest])


def client_for(world: World, **overrides: object) -> TestClient:
    # Report intake is opt-in for synthetic verification (PO-026).
    values: dict[str, object] = {"report_intake_enabled": True}
    values.update(overrides)
    return TestClient(create_app(settings_for(world.db, **values)))


@pytest.fixture
def alice(world: World) -> Iterator[tuple[TestClient, str]]:
    with client_for(world) as client:
        yield client, login(client, "alice")


def submit(client: TestClient, csrf: str, tenant: uuid.UUID, body: bytes, **headers: str):  # type: ignore[no-untyped-def]
    return client.post(url(tenant), content=body, headers={**unsafe(csrf), **XML, **headers})


def rows(world: World, sql: str, *args: object) -> list[tuple[object, ...]]:
    with superuser(world.db) as c:
        return c.execute(sql, args).fetchall()


def counts(world: World) -> tuple[int, int, int]:
    return rows(
        world,
        "SELECT (SELECT count(*) FROM aegis.report_intakes), "
        "(SELECT count(*) FROM aegis.report_pending_payloads), "
        "(SELECT count(*) FROM aegis.report_jobs)",
    )[0]  # type: ignore[return-value]


def test_submission_commits_intake_payload_and_job_with_provenance(
    world: World, alice: tuple[TestClient, str]
) -> None:
    client, csrf = alice
    body = gzip.compress(synthetic(1))
    r = submit(client, csrf, world.tenant_a, body, **{"Content-Type": "application/gzip"})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["outcome"] == "new" and out["state"] == "pending"
    assert out["sha256"] == hashlib.sha256(body).hexdigest()
    assert out["size_bytes"] == len(body) and out["content_type"] == "application/gzip"
    assert out["submitted_by"] == str(world.ids["alice"]) and out["state_reason"] is None
    request_id = r.headers["x-request-id"]

    # Committed before the response: visible to another connection at once.
    intake = rows(
        world,
        "SELECT i.tenant_id, i.request_id, p.body, j.state, j.attempts "
        "FROM aegis.report_intakes i JOIN aegis.report_pending_payloads p ON p.intake_id = i.id "
        "JOIN aegis.report_jobs j ON j.intake_id = i.id WHERE i.id = %s",
        uuid.UUID(out["id"]),
    )
    assert intake == [(world.tenant_a, request_id, body, "queued", 0)]
    events = audit_rows(world, "report.submitted")
    assert [(e[0], e[2], e[3], e[4]) for e in events] == [
        ("success", world.ids["alice"], world.tenant_a, {"outcome": "new"})
    ]

    got = client.get(url(world.tenant_a, out["id"]))
    assert got.status_code == 200
    assert got.json() == {k: v for k, v in out.items() if k != "outcome"}


def test_duplicate_bytes_store_nothing_and_other_tenants_get_their_own_intake(
    world: World, alice: tuple[TestClient, str]
) -> None:
    client, csrf = alice
    body = synthetic(2)
    first = submit(client, csrf, world.tenant_a, body).json()
    again = submit(client, csrf, world.tenant_a, body)
    assert again.status_code == 200
    assert again.json()["outcome"] == "duplicate" and again.json()["id"] == first["id"]
    assert counts(world) == (1, 1, 1)

    with client_for(world) as other:
        bob = login(other, "bob")
        theirs = submit(other, bob, world.tenant_b, body)
    assert theirs.status_code == 201 and theirs.json()["id"] != first["id"]
    assert counts(world) == (2, 2, 2)


def test_viewer_reads_but_cannot_submit_and_denial_is_audited(world: World) -> None:
    with client_for(world) as alice_client, client_for(world) as carol_client:
        alice_csrf = login(alice_client, "alice")
        report = submit(alice_client, alice_csrf, world.tenant_a, synthetic(3)).json()
        carol = login(carol_client, "carol")
        denied = submit(carol_client, carol, world.tenant_a, synthetic(4))
        assert denied.status_code == 403
        assert carol_client.get(url(world.tenant_a, report["id"])).status_code == 200
        assert len(carol_client.get(url(world.tenant_a)).json()["items"]) == 1
    assert counts(world) == (1, 1, 1)
    denials = audit_rows(world, "report.submitted")
    assert [(e[0], e[2], e[4]) for e in denials if e[0] == "denied"] == [
        ("denied", world.ids["carol"], {"capability": "reports:submit"})
    ]


def test_foreign_report_ids_and_tenants_are_not_found(
    world: World, alice: tuple[TestClient, str]
) -> None:
    client, csrf = alice
    report = submit(client, csrf, world.tenant_a, synthetic(5)).json()
    with client_for(world) as other:
        bob = login(other, "bob")
        assert other.get(url(world.tenant_b, report["id"])).status_code == 404
        assert other.get(url(world.tenant_a, report["id"])).status_code == 404
        assert submit(other, bob, world.tenant_a, synthetic(6)).status_code == 404
        assert other.get(url(world.tenant_b)).json()["items"] == []
    assert client.get(url(world.tenant_a, str(uuid.uuid4()))).status_code == 404


@pytest.mark.parametrize(
    ("headers", "status", "code"),
    [
        ({"Content-Type": "application/json"}, 415, "unsupported_media_type"),
        ({"Content-Type": "multipart/form-data; boundary=x"}, 415, "unsupported_media_type"),
        ({"Content-Type": "application/xml; charset=utf-8"}, 201, None),
        ({"Content-Type": "TEXT/XML"}, 201, None),
    ],
)
def test_media_types(
    world: World,
    alice: tuple[TestClient, str],
    headers: dict[str, str],
    status: int,
    code: str | None,
) -> None:
    client, csrf = alice
    r = submit(client, csrf, world.tenant_a, synthetic(7), **headers)
    assert r.status_code == status, r.text
    if code:
        assert r.json()["error"]["code"] == code


def test_empty_and_oversize_bodies_are_refused(world: World) -> None:
    with client_for(world, report_max_upload_bytes=2048) as client:
        csrf = login(client, "alice")
        empty = submit(client, csrf, world.tenant_a, b"")
        assert (empty.status_code, empty.json()["error"]["code"]) == (422, "empty_report")
        declared = submit(client, csrf, world.tenant_a, synthetic(20, size=2049))
        assert (declared.status_code, declared.json()["error"]["code"]) == (
            413,
            "report_too_large",
        )
        # Chunked upload without Content-Length: cut off while streaming.
        streamed = client.post(
            url(world.tenant_a),
            content=iter([b"x" * 1024] * 3),
            headers={**unsafe(csrf), **XML},
        )
        assert (streamed.status_code, streamed.json()["error"]["code"]) == (
            413,
            "report_too_large",
        )
        assert submit(client, csrf, world.tenant_a, synthetic(20, size=2048)).status_code == 201
    assert counts(world) == (1, 1, 1)


def test_submission_requires_origin_and_csrf(world: World, alice: tuple[TestClient, str]) -> None:
    client, csrf = alice
    no_token = client.post(url(world.tenant_a), content=synthetic(8), headers={**XML})
    assert no_token.status_code == 403
    wrong_origin = client.post(
        url(world.tenant_a),
        content=synthetic(8),
        headers={**XML, "X-CSRF-Token": csrf, "Origin": "https://evil.example"},
    )
    assert wrong_origin.status_code == 403
    with client_for(world) as anonymous:
        assert (
            anonymous.post(url(world.tenant_a), content=synthetic(8), headers=XML).status_code
            == 401
        )
    assert counts(world) == (0, 0, 0)


def test_concurrent_identical_submissions_create_one_intake(world: World) -> None:
    clients = [client_for(world) for _ in range(8)]
    for c in clients:
        c.__enter__()
    try:
        tokens = [login(c, "alice") for c in clients]
        barrier = Barrier(len(clients))
        body = synthetic(9)

        def go(i: int) -> tuple[int, str, str]:
            barrier.wait()
            r = submit(clients[i], tokens[i], world.tenant_a, body)
            return r.status_code, r.json()["outcome"], r.json()["id"]

        with ThreadPoolExecutor(len(clients)) as pool:
            results = list(pool.map(go, range(len(clients))))
    finally:
        for c in clients:
            c.__exit__(None, None, None)
    assert Counter(o for _, o, _ in results) == {"new": 1, "duplicate": 7}
    assert sorted(s for s, _, _ in results) == [200] * 7 + [201]
    assert len({i for _, _, i in results}) == 1
    assert counts(world) == (1, 1, 1)


def test_pending_bounds_refuse_new_bytes_but_not_duplicates(world: World) -> None:
    with client_for(world, report_max_pending_per_tenant=2) as client:
        csrf = login(client, "alice")
        assert submit(client, csrf, world.tenant_a, synthetic(10)).status_code == 201
        assert submit(client, csrf, world.tenant_a, synthetic(11)).status_code == 201
        full = submit(client, csrf, world.tenant_a, synthetic(12))
        assert (full.status_code, full.json()["error"]["code"]) == (429, "intake_backlog_full")
        assert full.headers["retry-after"] == "60"
        assert submit(client, csrf, world.tenant_a, synthetic(10)).json()["outcome"] == "duplicate"
        with client_for(world, report_max_pending_per_tenant=2) as other:
            bob = login(other, "bob")  # bounds are per tenant
            assert submit(other, bob, world.tenant_b, synthetic(12)).status_code == 201
    with client_for(world, report_max_pending_bytes_per_tenant=1024) as client:
        csrf = login(client, "alice")
        big = submit(client, csrf, world.tenant_a, synthetic(21, size=1000))
        assert big.status_code == 429
    assert counts(world) == (3, 3, 3)


def test_busy_uploads_wait_then_get_503(world: World) -> None:
    with client_for(world, report_upload_max_concurrency=1, report_upload_wait_seconds=0.2) as c:
        csrf = login(c, "alice")
        slots = c.app.state.report_upload_slots  # type: ignore[attr-defined]
        assert c.portal is not None
        c.portal.call(slots.acquire)  # another upload holds the only slot
        busy = submit(c, csrf, world.tenant_a, synthetic(13))
        assert (busy.status_code, busy.json()["error"]["code"]) == (503, "intake_busy")
        assert busy.headers["retry-after"] == "5"
        c.portal.call(slots.release)
        assert submit(c, csrf, world.tenant_a, synthetic(13)).status_code == 201


def _park_after_restore(world: World) -> list[uuid.UUID]:
    """What the restore runbook's parking step does (WP-008-03 ships it as a command)."""
    with superuser(world.db) as c:
        ids = [
            r[0]
            for r in c.execute(
                "UPDATE aegis.report_intakes SET state = 'needs_resubmission', "
                "state_changed_at = now() WHERE state = 'pending' RETURNING id"
            )
        ]
        c.execute("DELETE FROM aegis.report_pending_payloads")
        c.execute("UPDATE aegis.report_jobs SET state = 'parked'")
    return ids


def test_concurrent_resubmission_requeues_once(world: World) -> None:
    bodies = [synthetic(100 + i) for i in range(5)]
    with client_for(world) as client:
        csrf = login(client, "alice")
        for b in bodies:
            assert submit(client, csrf, world.tenant_a, b).status_code == 201
    parked = _park_after_restore(world)
    assert len(parked) == 5

    clients = [client_for(world) for _ in range(8)]
    for c in clients:
        c.__enter__()
    try:
        tokens = [login(c, "alice") for c in clients]
        barrier = Barrier(len(clients))

        def go(i: int) -> list[str]:
            barrier.wait()
            return [
                submit(clients[i], tokens[i], world.tenant_a, b).json()["outcome"] for b in bodies
            ]

        with ThreadPoolExecutor(len(clients)) as pool:
            outcomes = Counter(o for res in pool.map(go, range(len(clients))) for o in res)
        with client_for(world) as other:
            bob = login(other, "bob")
            foreign = submit(other, bob, world.tenant_b, bodies[0]).json()
    finally:
        for c in clients:
            c.__exit__(None, None, None)

    assert outcomes == {"requeued": 5, "duplicate": 35}
    assert foreign["outcome"] == "new"
    requeues = rows(world, "SELECT intake_id, count(*) FROM aegis.report_requeue_events GROUP BY 1")
    assert sorted(r[0] for r in requeues) == sorted(parked)  # type: ignore[type-var]
    assert {r[1] for r in requeues} == {1}
    state = rows(
        world,
        "SELECT i.state, j.state, p.body IS NOT NULL FROM aegis.report_intakes i "
        "JOIN aegis.report_jobs j ON j.intake_id = i.id "
        "LEFT JOIN aegis.report_pending_payloads p ON p.intake_id = i.id "
        "WHERE i.tenant_id = %s",
        world.tenant_a,
    )
    assert state == [("pending", "queued", True)] * 5
    assert [e[4] for e in audit_rows(world, "report.submitted")].count({"outcome": "requeued"}) == 5


def test_listing_is_newest_first_paginated_and_filterable(
    world: World, alice: tuple[TestClient, str]
) -> None:
    client, csrf = alice
    ids = [submit(client, csrf, world.tenant_a, synthetic(200 + i)).json()["id"] for i in range(5)]
    seen: list[str] = []
    cursor = None
    while True:
        params: dict[str, int | str] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = client.get(url(world.tenant_a), params=params).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == list(reversed(ids))
    assert len(client.get(url(world.tenant_a), params={"state": "pending"}).json()["items"]) == 5
    assert client.get(url(world.tenant_a), params={"state": "applied"}).json()["items"] == []
    assert client.get(url(world.tenant_a), params={"state": "bogus"}).status_code == 422
    assert client.get(url(world.tenant_a), params={"cursor": "%%%"}).status_code == 422


def test_report_tables_force_row_level_security(world: World) -> None:
    forced = rows(
        world,
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE relnamespace = 'aegis'::regnamespace AND relname LIKE 'report\\_%%' "
        "AND relkind = 'r' ORDER BY 1",
    )
    assert forced == [
        ("report_intakes", True, True),
        ("report_jobs", True, True),
        ("report_pending_payloads", True, True),
        ("report_requeue_events", True, True),
    ]


def test_intake_is_closed_unless_enabled(world: World) -> None:
    with TestClient(create_app(world.settings)) as client:
        csrf = login(client, "alice")
        assert submit(client, csrf, world.tenant_a, synthetic(300)).status_code == 404
        assert client.get(url(world.tenant_a)).status_code == 404
        assert client.get(f"/api/v1/tenants/{world.tenant_a}/domains").status_code == 200
    assert counts(world) == (0, 0, 0)


class LiveServer:
    """The app under uvicorn on a loopback port, to hold real sockets open."""

    def __init__(self, world: World, **overrides: object) -> None:
        values: dict[str, object] = {"report_intake_enabled": True}
        values.update(overrides)
        self.app = create_app(settings_for(world.db, **values))
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, log_level="warning", lifespan="on", timeout_keep_alive=60)
        )
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]})

    def __enter__(self) -> LiveServer:
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.05)
        return self

    def __exit__(self, *_: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)

    def request(
        self, method: str, path: str, headers: dict[str, str], body: bytes | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers)
            r = conn.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        finally:
            conn.close()


def test_stalled_uploads_hold_no_database_connection(world: World) -> None:
    # One pooled connection and no overflow: if a stalled upload held it, every other
    # request would wait for the pool (3 s) and fail.
    with LiveServer(world, db_pool_size=1, db_max_overflow=0, report_upload_read_seconds=30) as s:
        status, headers, body = s.request(
            "POST",
            "/api/v1/session",
            {"Origin": ORIGIN, "Content-Type": "application/json"},
            b'{"login": "alice", "password": "%s"}' % PASSWORDS["alice"].encode(),
        )
        assert status == 200
        cookie = headers["set-cookie"].split(";", 1)[0]
        csrf = json.loads(body)["csrf_token"]
        stalled = []
        for _ in range(3):  # two hold upload slots, one waits for a slot
            raw = socket.create_connection(("127.0.0.1", s.port))
            raw.sendall(
                (
                    f"POST {url(world.tenant_a)} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    f"Origin: {ORIGIN}\r\nX-CSRF-Token: {csrf}\r\nCookie: {cookie}\r\n"
                    "Content-Type: application/xml\r\nContent-Length: 100000\r\n\r\n<feedback>"
                ).encode()
            )
            stalled.append(raw)
        time.sleep(1.0)  # each stalled request is past authorization and waiting
        try:
            started = time.monotonic()
            for path in ("/api/v1/session", f"/api/v1/tenants/{world.tenant_a}/domains"):
                status, _, _ = s.request("GET", path, {"Cookie": cookie})
                assert status == 200, path
            assert s.request("GET", url(world.tenant_a), {"Cookie": cookie})[0] == 200
            assert time.monotonic() - started < 2.5
        finally:
            for raw in stalled:
                raw.close()
    assert counts(world) == (0, 0, 0)


def test_access_is_rechecked_before_the_report_is_stored(world: World) -> None:
    with client_for(world) as client:
        csrf = login(client, "alice")

        # Revoke alice's membership after the first check, while the body streams.
        def body() -> Iterator[bytes]:
            yield synthetic(22)[:100]
            with superuser(world.db) as c:
                c.execute(
                    "DELETE FROM aegis.memberships WHERE account_id = %s AND tenant_id = %s",
                    (world.ids["alice"], world.tenant_a),
                )
            yield synthetic(22)[100:]

        r = client.post(url(world.tenant_a), content=body(), headers={**unsafe(csrf), **XML})
        assert r.status_code == 404
    assert counts(world) == (0, 0, 0)


def test_role_downgrade_during_upload_is_denied_and_audited_on_one_connection(
    world: World,
) -> None:
    # One pooled connection: the denial audit must not wait for the write connection.
    with client_for(world, db_pool_size=1, db_max_overflow=0) as client:
        csrf = login(client, "alice")

        def body() -> Iterator[bytes]:
            yield synthetic(600)[:100]
            with superuser(world.db) as c:  # keep an admin, then demote alice
                c.execute(
                    "INSERT INTO aegis.memberships VALUES (%s, %s, 'tenant_admin')",
                    (world.tenant_a, world.ids["bob"]),
                )
                c.execute(
                    "UPDATE aegis.memberships SET role = 'viewer' "
                    "WHERE tenant_id = %s AND account_id = %s",
                    (world.tenant_a, world.ids["alice"]),
                )
            yield synthetic(600)[100:]

        started = time.monotonic()
        r = client.post(url(world.tenant_a), content=body(), headers={**unsafe(csrf), **XML})
        elapsed = time.monotonic() - started
    assert r.status_code == 403
    assert elapsed < 2.5  # no wait for the pool (3 s timeout)
    denials = [e for e in audit_rows(world, "report.submitted") if e[0] == "denied"]
    assert [(e[2], e[3], e[4]) for e in denials] == [
        (world.ids["alice"], world.tenant_a, {"capability": "reports:submit"})
    ]
    assert counts(world) == (0, 0, 0)


FAILURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "reports" / "failure-report.eml"
).read_bytes()


def _zip(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("data", "content_type", "code"),
    [
        (FAILURE, "application/xml", "failure_report_disabled"),
        (gzip.compress(FAILURE), "application/gzip", "failure_report_disabled"),
        (_zip("r.xml", FAILURE), "application/zip", "failure_report_disabled"),
        (_zip("r.eml", FAILURE), "application/zip", "malformed_archive"),
        (gzip.compress(gzip.compress(synthetic(400))), "application/gzip", "nested_archive"),
        (gzip.compress(synthetic(401))[:-8], "application/gzip", "malformed_archive"),
    ],
    ids=["raw", "gzip", "zip", "zip-eml", "nested", "truncated"],
)
def test_disabled_and_unsafe_content_is_refused_before_storage(
    world: World, alice: tuple[TestClient, str], data: bytes, content_type: str, code: str
) -> None:
    client, csrf = alice
    r = submit(client, csrf, world.tenant_a, data, **{"Content-Type": content_type})
    assert (r.status_code, r.json()["error"]["code"]) == (422, code)
    assert counts(world) == (0, 0, 0)
    assert audit_rows(world, "report.submitted") == []


def test_expansion_bound_is_enforced_before_storage(world: World) -> None:
    bomb = gzip.compress(b"<feedback>" + b" " * (2 * 1024 * 1024) + b"</feedback>")
    with client_for(world, report_max_expanded_bytes=1024 * 1024) as client:
        csrf = login(client, "alice")
        r = submit(client, csrf, world.tenant_a, bomb, **{"Content-Type": "application/gzip"})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "oversize_expansion")
    assert counts(world) == (0, 0, 0)


def _wrappers(doc: bytes) -> list[tuple[bytes, str]]:
    return [
        (doc, "application/xml"),
        (gzip.compress(doc), "application/gzip"),
        (_zip("report.xml", doc), "application/zip"),
    ]


UNSUPPORTED = {
    "plain-text": (b"hello, this is not a report", "malformed_xml"),
    "json": (b'{"feedback": {"report_metadata": {}}}', "malformed_xml"),
    "html": (b"<html><body><p>not a report</p></body></html>", "not_aggregate_report"),
    "other-xml": (
        b'<?xml version="1.0"?><invoice><total>1</total></invoice>',
        "not_aggregate_report",
    ),
    "empty-feedback": (b"<feedback/>", "invalid_report"),
    "metadata-only": (
        b"<feedback><report_metadata><report_id>x</report_id></report_metadata></feedback>",
        "invalid_report",
    ),
    "xxe": (
        b'<?xml version="1.0"?><!DOCTYPE feedback [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b"<feedback>&x;</feedback>",
        "unsafe_xml",
    ),
    "failure-report": (FAILURE, "failure_report_disabled"),
}


@pytest.mark.parametrize("kind", sorted(UNSUPPORTED))
@pytest.mark.parametrize("wrapper", [0, 1, 2], ids=["raw", "gzip", "zip"])
def test_only_valid_aggregate_reports_are_stored(
    world: World, alice: tuple[TestClient, str], kind: str, wrapper: int
) -> None:
    doc, code = UNSUPPORTED[kind]
    data, content_type = _wrappers(doc)[wrapper]
    client, csrf = alice
    r = submit(client, csrf, world.tenant_a, data, **{"Content-Type": content_type})
    assert (r.status_code, r.json()["error"]["code"]) == (422, code)
    assert counts(world) == (0, 0, 0)
    assert audit_rows(world, "report.submitted") == []
    # A valid aggregate report in the same wrapper is accepted.
    ok, _ = _wrappers(synthetic(500 + wrapper))[wrapper]
    assert (
        submit(client, csrf, world.tenant_a, ok, **{"Content-Type": content_type}).status_code
        == 201
    )
