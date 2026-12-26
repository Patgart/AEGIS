# SPDX-License-Identifier: AGPL-3.0-only
"""The aegis-worker entry point: one loop runs the scheduler pass and the worker, writes its health file."""

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from jobs import run, store


def test_the_loop_runs_jobs_and_writes_its_health_file(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    base = __import__("os").environ["AEGIS_JOBS_TEST_DSN"]
    dsn = f"{base} options='-c search_path={schema}'"
    conn = connect()
    job_id, _ = store.enqueue(conn, "ping", {}, queue_bound=10)
    health = tmp_path / "health"
    stop = threading.Event()
    thread = threading.Thread(
        target=run.loop,
        args=(dsn, {"ping": lambda p, c: {"pong": True}}),
        kwargs={"stop": stop, "health_file": health, "idle_s": 0.02},
    )
    thread.start()
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            if (
                conn.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
                == "succeeded"
            ):
                break
            time.sleep(0.05)
    finally:
        stop.set()
        thread.join(timeout=20)
    assert not thread.is_alive()
    assert conn.execute("SELECT count(*) FROM job_results").fetchone()[0] == 1
    assert health.exists() and float(health.read_text()) > 0


def test_main_refuses_to_start_without_the_database_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AEGIS_JOBS_DSN", raising=False)
    assert run.main([]) == 1


def test_the_entry_point_refuses_to_run_when_the_start_up_check_refuses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """PO-055: the worker has the web service's start-up check: an open update or pending migration
    stops it before any work."""
    monkeypatch.setenv("AEGIS_JOBS_DSN", "host=127.0.0.1 port=1")
    monkeypatch.setattr(run, "_load_check", lambda spec: lambda: ["pending migrations: ['0001']"])
    assert run.main(["--startup-check", "x:y", "--health-file", str(tmp_path / "h")]) == 1
    assert not (tmp_path / "h").exists()


def test_the_entry_point_creates_its_health_directory_from_an_empty_tmp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F-174: an empty /tmp has no aegis-worker directory; the entry point creates it first."""
    monkeypatch.setenv("AEGIS_JOBS_DSN", "host=127.0.0.1 port=1")
    monkeypatch.setattr(run, "loop", lambda *a, **k: 0)
    health = tmp_path / "aegis-worker" / "health"
    assert run.main(["--health-file", str(health)]) == 0
    assert health.parent.is_dir()
