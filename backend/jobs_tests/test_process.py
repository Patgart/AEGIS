# SPDX-License-Identifier: AGPL-3.0-only
"""Process-level tests (PO-046): `python -m jobs.run` as a real process, one per case.

Each test starts the entry point with its own environment, drives it through the database, and
checks its exit behaviour: stop signal, grace period, exit status, recovery after kill -9, and a
connection cut under a running job.
"""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jobs import store

BACKEND = Path(__file__).resolve().parents[1]
HANDLERS = "jobs_tests.process_handlers:HANDLERS"


def _dsn(schema: str) -> str:
    return f"{os.environ['AEGIS_JOBS_TEST_DSN']} options='-c search_path={schema}'"


def _start(schema: str, health: Path, *args: str) -> subprocess.Popen[bytes]:
    env = {**os.environ, "AEGIS_JOBS_DSN": _dsn(schema), "PYTHONPATH": str(BACKEND)}
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "jobs.run",
            "--handlers",
            HANDLERS,
            "--health-file",
            str(health),
            *args,
        ],
        cwd=BACKEND,
        env=env,
    )


def _until(check: Callable[[], bool], timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError("condition not reached in time")


def _status(conn: Any, job_id: int) -> str:
    return str(conn.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])


def _stop(proc: subprocess.Popen[bytes], timeout: float = 15.0) -> int:
    proc.send_signal(signal.SIGTERM)
    return proc.wait(timeout=timeout)


def test_bad_results_and_an_oversized_result_fail_only_their_job(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    conn = connect()
    kinds = ["none", "list", "datetime", "nan", "nul", "surrogate", "big"]
    for kind in kinds:
        store.enqueue(conn, kind, {}, queue_bound=50)
    ok_id, _ = store.enqueue(conn, "ok", {}, queue_bound=50)
    proc = _start(schema, tmp_path / "health")
    try:
        _until(lambda: _status(conn, ok_id) == "succeeded")
        assert proc.poll() is None  # the loop went on after every bad result
        rows = conn.execute(
            "SELECT kind, status, last_error FROM jobs WHERE kind <> 'ok'"
        ).fetchall()
        assert len(rows) == len(kinds)
        assert all(r[1] == "failed" and r[2] == "permanent" for r in rows)
    finally:
        assert _stop(proc) == 0


def test_a_killed_process_is_recovered_by_another_with_no_manual_call(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    conn = connect()
    job_id, _ = store.enqueue(conn, "slow", {}, queue_bound=10)
    first = _start(schema, tmp_path / "h1", "--lease", "2")
    _until(lambda: _status(conn, job_id) == "running")
    first.send_signal(signal.SIGKILL)
    first.wait(timeout=10)
    second = _start(schema, tmp_path / "h2", "--lease", "2")
    try:
        _until(lambda: _status(conn, job_id) == "succeeded")
        assert conn.execute("SELECT attempts FROM jobs WHERE id = %s", (job_id,)).fetchone()[0] == 2
        assert (
            conn.execute(
                "SELECT count(*) FROM job_results WHERE job_id = %s", (job_id,)
            ).fetchone()[0]
            == 1
        )
    finally:
        assert _stop(second) == 0


def test_a_cut_connection_is_replaced_and_the_job_completes(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    conn = connect()
    job_id, _ = store.enqueue(conn, "slow", {}, queue_bound=10)
    health = tmp_path / "health"
    proc = _start(schema, health, "--lease", "10")
    try:
        _until(lambda: _status(conn, job_id) == "running")
        before = health.stat().st_mtime
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = 'aegis-worker'"
        )
        _until(lambda: _status(conn, job_id) == "succeeded")
        assert proc.poll() is None  # replaced, not ended
        assert health.stat().st_mtime > before  # the health file kept moving during the job
    finally:
        assert _stop(proc) == 0


def test_a_stop_signal_ends_an_idle_process_within_the_grace_period(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    connect()  # applies the schema to the test schema
    proc = _start(schema, tmp_path / "health", "--grace", "5")
    time.sleep(1.0)
    started = time.time()
    assert _stop(proc, timeout=10) == 0
    assert time.time() - started < 5


def test_a_process_that_does_not_stop_in_time_exits_with_status_2(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    conn = connect()
    job_id, _ = store.enqueue(conn, "stuck", {}, queue_bound=10)
    proc = _start(schema, tmp_path / "health", "--grace", "1")
    _until(lambda: _status(conn, job_id) == "running")
    assert _stop(proc, timeout=15) == 2
