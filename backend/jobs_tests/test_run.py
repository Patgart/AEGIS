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
