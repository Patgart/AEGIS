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
    }
    errors = tempfile.TemporaryFile(mode="w+")  # noqa: SIM115 - closed below
    # Fixed arguments and the current interpreter's gunicorn; no external input.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "aegis.wsgi",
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
