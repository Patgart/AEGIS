# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I2 with gunicorn and 2 workers (the product's default worker count) over HTTP:
the admission bound is shared by the workers (CC-1/AC-10), a session works on every worker,
and sign-out revokes it on every worker (AC-25, internal). Synthetic data only.

The workers share ``AEGIS_SECRET_KEY`` (as in production, where it is one secret file):
admission keys are HMACs under it, so per-worker keys would split the bound.
"""

from __future__ import annotations

import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from psycopg.conninfo import make_conninfo
from pytest_django import Settings

from identity import admission
from identity.models import AdmissionCounter
from identity_tests.support import HOST, ORIGIN, code_at, make_account, make_ring

pytestmark = pytest.mark.usefixtures("fresh_state")

BACKEND = Path(__file__).resolve().parents[1]
PASSWORD = "synthetic-worker-pass"  # noqa: S105 - synthetic


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class Server:
    port: int
    log: Path
    cookies: dict[str, str] = field(default_factory=dict)

    def request(
        self, method: str, path: str, body: Any = None, cookies: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], Any]:
        jar = {**self.cookies, **(cookies or {})}
        headers = {
            "Host": HOST,
            "X-Forwarded-Proto": "https",
            "X-Aegis-Client-Ip": "127.0.0.1",
            "Origin": ORIGIN,
            "Content-Type": "application/json",
        }
        if jar:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
        if "csrftoken" in jar:
            headers["X-CSRFToken"] = jar["csrftoken"]
        data = None if body is None else json.dumps(body)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            set_cookies = {}
            for name, value in response.getheaders():
                if name.lower() == "set-cookie":
                    key, _, rest = value.partition("=")
                    set_cookies[key] = rest.split(";", 1)[0]
            payload = json.loads(raw) if raw else None
            return response.status, set_cookies, payload
        finally:
            conn.close()


@pytest.fixture
def server(tmp_path: Path, settings: Settings) -> Iterator[Server]:
    ring = tmp_path / "ring"
    make_ring(ring)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(ring)  # the same ring for test fixtures
    db = connection.settings_dict
    params = {
        "host": db["HOST"],
        "port": db["PORT"],
        "user": db["USER"],
        "password": db["PASSWORD"],
        "dbname": db["NAME"],
    }
    # Quoted by libpq's rules; empty values (CI uses trust authentication) are left out.
    dsn = make_conninfo(**{k: str(v) for k, v in params.items() if v})
    port = free_port()
    access = tmp_path / "access.log"
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "apidev.identity_settings",
        "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND)]),
        "AEGIS_TEST_PG_DSN": dsn,
        "AEGIS_SECRET_KEY": secrets.token_urlsafe(64),
        "AEGIS_IDENTITY_KEYRING_DIR": str(ring),
        "AEGIS_PROXY_MODE": "integrated",
        "AEGIS_CLIENT_ADDRESS": "peer",
        # PO-021/F-073: loopback is never a valid peer; identity_tests.peer_wsgi presents the
        # loopback test client as the planned Caddy address of the test edge subnet.
        "AEGIS_PROXY_PEERS": "172.31.0.2",  # = peer_wsgi.PEER
        "AEGIS_PROXY_EDGE_SUBNETS": "172.31.0.0/24",  # = peer_wsgi.EDGE_SUBNET
    }
    errors = tempfile.TemporaryFile(mode="w+")  # noqa: SIM115 - closed below
    # Fixed arguments and the current interpreter's gunicorn; no external input.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "identity_tests.peer_wsgi:application",
            "--bind",
            f"127.0.0.1:{port}",
            "--workers",
            "2",
            "--no-control-socket",
            "--access-logfile",
            str(access),
            "--access-logformat",
            "%(p)s %(s)s %(m)s %(U)s",
        ],
        env=env,
        cwd=BACKEND,
        stderr=errors,
    )
    try:
        for _ in range(200):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        assert proc.poll() is None, "gunicorn did not start"
        time.sleep(1.0)  # both workers booted
        yield Server(port, access)
    finally:
        proc.terminate()
        proc.wait(timeout=30)
        errors.seek(0)
        startup = errors.read()
        errors.close()
        print(startup, end="")
    assert startup.count("Booting worker with pid") >= 2


def concurrently(n: int, fn: Any) -> list[Any]:
    barrier = threading.Barrier(n)
    results: list[Any] = [None] * n

    def run(i: int) -> None:
        barrier.wait()
        results[i] = fn(i)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def wait_for_room_in_the_admission_window(seconds: float) -> None:
    window = admission.WINDOW.total_seconds()
    left = window - time.time() % window
    if left < seconds:
        time.sleep(left + 0.5)


def test_two_workers_share_sessions_revocation_and_the_admission_bound(server: Server) -> None:
    from django.utils import timezone

    now = timezone.now()
    _, secret = make_account("reader", PASSWORD, now)
    make_account("operator", PASSWORD, now)
    status, cookies, body = server.request("GET", "/api/v1/auth/csrf")
    assert status == 200
    server.cookies.update(cookies)

    status, cookies, body = server.request(
        "POST", "/api/v1/session", {"username": "reader", "password": PASSWORD}
    )
    assert (status, body["next"]) == (200, "second_factor")
    server.cookies.update(cookies)
    status, cookies, body = server.request(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(secret, timezone.now())}
    )
    assert (status, body["next"]) == (200, "done"), body
    server.cookies.update(cookies)
    signed_in = dict(server.cookies)

    seen = concurrently(12, lambda i: server.request("GET", "/api/v1/session")[0])
    assert seen == [200] * 12
    status, cookies, _ = server.request("DELETE", "/api/v1/session")
    assert status == 204
    after = concurrently(
        12, lambda i: server.request("GET", "/api/v1/session", cookies=signed_in)[0]
    )
    assert after == [401] * 12  # revoked on every worker

    # The bound is per aligned 15-minute window: an attack that straddles a window boundary
    # legitimately gets a second allowance (seen once in CI). Start it well inside one window.
    wait_for_room_in_the_admission_window(30)
    attack = concurrently(
        40,
        lambda i: server.request(
            "POST", "/api/v1/session", {"username": "operator", "password": f"wrong-{i}"}
        )[0],
    )
    tally = Counter(attack)
    assert tally[401] == admission.ACCOUNT_LIMIT  # exactly 10 verifications started
    assert tally[429] == 40 - admission.ACCOUNT_LIMIT
    assert (
        max(AdmissionCounter.objects.filter(kind="account").values_list("attempts", flat=True))
        == 10
    )

    pids = {line.split()[0] for line in server.log.read_text().splitlines() if line.strip()}
    assert len(pids) >= 2, "requests were not served by both workers"


def test_host_recovery_revokes_sessions_and_contexts_on_every_worker(server: Server) -> None:
    """I3a (D9, AC-43): sessions and a password-verified context created through the workers
    are refused on every worker after the recovery commit; the new credentials work."""
    from django.utils import timezone

    from identity import recovery

    now = timezone.now()
    _, secret = make_account("operator", PASSWORD, now)

    def browser() -> Server:
        client = Server(server.port, server.log)
        status, cookies, _ = client.request("GET", "/api/v1/auth/csrf")
        assert status == 200
        client.cookies.update(cookies)
        return client

    def password_step(client: Server, password: str) -> None:
        status, cookies, body = client.request(
            "POST", "/api/v1/session", {"username": "operator", "password": password}
        )
        assert (status, body["next"]) == (200, "second_factor"), body
        client.cookies.update(cookies)

    signed_in = browser()
    password_step(signed_in, PASSWORD)
    status, cookies, _ = signed_in.request(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(secret, timezone.now())}
    )
    assert status == 200
    signed_in.cookies.update(cookies)
    in_flight = browser()
    password_step(in_flight, PASSWORD)  # verified the old password; no second factor yet
    assert concurrently(8, lambda i: signed_in.request("GET", "/api/v1/session")[0]) == [200] * 8

    new_password = "synthetic-recovered-" + secrets.token_hex(8)
    prepared = recovery.prepare("operator")
    recovery.set_password(prepared, new_password, new_password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, timezone.now()))
    assert recovery.commit(prepared).sessions_revoked == 1

    assert concurrently(8, lambda i: signed_in.request("GET", "/api/v1/session")[0]) == [401] * 8
    status, _, _ = in_flight.request(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(secret, timezone.now())}
    )
    assert status == 401  # the stale context is gone on every worker
    fresh = browser()
    password_step(fresh, new_password)
    time.sleep(max(0.0, 30 - time.time() % 30) + 0.5)  # the recovery step is used: next step
    status, cookies, body = fresh.request(
        "POST",
        "/api/v1/session/second_factor",
        {"totp_code": code_at(prepared.secret, timezone.now())},
    )
    assert (status, body["next"]) == (200, "done"), body
    fresh.cookies.update(cookies)
    assert concurrently(8, lambda i: fresh.request("GET", "/api/v1/session")[0]) == [200] * 8
