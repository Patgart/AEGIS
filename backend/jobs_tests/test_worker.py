# SPDX-License-Identifier: AGPL-3.0-only
"""PO-021 worker: one claim per free slot, checkpoints as stop checks, repeated starts (ADR-035)."""

import threading
import time
from typing import Any

import psycopg
import pytest

from jobs import store
from jobs.worker import Outcome, PermanentError, Worker


def test_success_publishes_the_result(conn: Any) -> None:
    store.enqueue(conn, "sum", {"a": 2, "b": 3}, queue_bound=10)
    worker = Worker(lambda: conn, {"sum": lambda p, check: {"total": p["a"] + p["b"]}})
    assert worker.run_once() == Outcome("succeeded")
    assert conn.execute("SELECT result FROM job_results").fetchone()[0] == {"total": 5}


def test_an_exception_is_retried_with_a_closed_code(conn: Any) -> None:
    store.enqueue(conn, "x", {}, queue_bound=10)

    def broken(_p: Any, _c: Any) -> Any:
        raise ConnectionError("upstream")

    assert Worker(lambda: conn, {"x": broken}).run_once() == Outcome("queued")
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "retryable"


def test_a_permanent_error_is_not_retried(conn: Any) -> None:
    store.enqueue(conn, "x", {}, queue_bound=10)

    def refused(_p: Any, _c: Any) -> Any:
        raise PermanentError("invalid input")

    assert Worker(lambda: conn, {"x": refused}).run_once() == Outcome("failed")


def test_an_unknown_kind_fails_permanently(conn: Any) -> None:
    store.enqueue(conn, "nope", {}, queue_bound=10)
    assert Worker(lambda: conn, {}).run_once() == Outcome("failed")


def test_cancellation_is_seen_at_the_next_checkpoint(connect: Any) -> None:
    conn, other = connect(), connect()
    store.enqueue(conn, "long", {}, queue_bound=10)
    steps: list[str] = []

    def handler(_p: Any, check: Any) -> Any:
        check()
        steps.append("first")
        store.request_cancel(other, 1)
        check()  # stop check: the job must not take the second step
        steps.append("second")
        return {}

    assert Worker(lambda: conn, {"long": handler}).run_once() == Outcome("cancelled")
    assert steps == ["first"]
    assert conn.execute("SELECT status FROM jobs").fetchone()[0] == "cancelled"


def test_a_lost_lease_is_abandoned_and_the_repeated_start_completes(connect: Any) -> None:
    slow, fast = connect(), connect()
    store.enqueue(slow, "twice", {}, queue_bound=10)
    starts: list[int] = []

    def handler(_p: Any, check: Any) -> Any:
        starts.append(1)
        if len(starts) == 1:
            time.sleep(1.5)  # longer than the lease: another worker takes over
        check()
        return {"starts": len(starts)}

    first = Worker(lambda: slow, {"twice": handler}, lease_s=1)
    second = Worker(lambda: fast, {"twice": handler}, lease_s=30)
    assert first.run_once() == Outcome("lease-lost")
    # The lease expired while the first worker was paused: the reconciler returns it.
    fast.execute("UPDATE jobs SET lease_until = now() - interval '1 second'")
    assert store.reconcile(fast)["returned"] == 1
    fast.execute("UPDATE jobs SET due_at = now()")
    assert second.run_once() == Outcome("succeeded")
    assert len(starts) == 2
    assert fast.execute("SELECT count(*) FROM job_results").fetchone()[0] == 1


def test_clean_stop_finishes_the_job_in_hand_and_returns(connect: Any) -> None:
    conn = connect()
    for i in range(3):
        store.enqueue(conn, "n", {"i": i}, queue_bound=10)
    stop = threading.Event()
    worker = Worker(lambda: conn, {"n": lambda p, c: {"i": p["i"]}})
    processed: list[int] = []

    def run() -> None:
        processed.append(worker.run(stop, idle_s=0.05))

    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.time() + 20
    while (
        time.time() < deadline
        and conn.execute("SELECT count(*) FROM job_results").fetchone()[0] < 3
    ):
        time.sleep(0.05)
    stop.set()
    thread.join(timeout=20)
    assert not thread.is_alive()
    assert processed == [3]


def test_a_database_error_inside_a_handler_fails_only_that_job(conn: Any) -> None:
    """F-151: a timeout raised by the handler is a handler failure, not a lost connection."""
    store.enqueue(conn, "t", {}, queue_bound=10)

    def timed_out(_p: Any, _c: Any) -> Any:
        raise psycopg.OperationalError("handler query timed out")

    assert Worker(lambda: conn, {"t": timed_out}).run_once() == Outcome("queued")
    row = conn.execute("SELECT status, last_error, lease_until FROM jobs").fetchone()
    assert row == ("queued", "retryable", None)  # failed at once, no lease wait


def test_a_fixed_connection_is_refused(conn: Any) -> None:
    """F-151: the loop needs a factory so that a lost connection can be replaced."""
    with pytest.raises(TypeError):
        Worker(conn, {})


def test_handler_failures_log_the_class_and_job_id_never_the_text(
    conn: Any, caplog: pytest.LogCaptureFixture
) -> None:
    store.enqueue(conn, "x", {}, queue_bound=10)

    def leaky(_p: Any, _c: Any) -> Any:
        raise ValueError("password=hunter2")

    with caplog.at_level("WARNING", logger="jobs.worker"):
        Worker(lambda: conn, {"x": leaky}).run_once()
    assert "ValueError" in caplog.text
    assert "hunter2" not in caplog.text


BAD_RESULTS = [
    ("none", None),
    ("list", [1, 2]),
    ("datetime", __import__("datetime").datetime(2026, 1, 1)),
    ("nan", {"x": float("nan")}),
    ("nul", {"x": "a\x00b"}),
    ("surrogate", {"x": "\ud800"}),
]


def test_the_loop_fails_only_the_job_whose_result_cannot_be_stored(connect: Any) -> None:
    """F-161: one unstorable result fails that job, and the loop goes on to the next job."""
    conn = connect()
    for name, _ in BAD_RESULTS:
        store.enqueue(conn, name, {}, queue_bound=50)
    store.enqueue(conn, "good", {}, queue_bound=50)

    def constant(value: Any) -> Any:
        return lambda p, c: value

    handlers: dict[str, Any] = {name: constant(value) for name, value in BAD_RESULTS}
    handlers["good"] = lambda p, c: {"ok": True}
    stop = threading.Event()
    worker = Worker(connect, handlers)
    thread = threading.Thread(target=worker.run, args=(stop,), kwargs={"idle_s": 0.02})
    thread.start()
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            done = conn.execute(
                "SELECT count(*) FROM jobs WHERE status IN ('succeeded','failed')"
            ).fetchone()[0]
            if done == len(BAD_RESULTS) + 1:
                break
            time.sleep(0.05)
    finally:
        stop.set()
        thread.join(timeout=20)
    assert not thread.is_alive()
    rows = conn.execute("SELECT kind, status, last_error FROM jobs ORDER BY id").fetchall()
    assert [r[1] for r in rows[:-1]] == ["failed"] * len(BAD_RESULTS)
    assert all(r[2] == "permanent" for r in rows[:-1])
    assert rows[-1][1:] == ("succeeded", None)
    assert conn.execute("SELECT count(*) FROM job_results").fetchone()[0] == 1


def test_a_result_over_the_size_limit_fails_only_its_job(connect: Any) -> None:
    """F-162: an oversized result is refused before SQL and fails only that job."""
    conn = connect()
    store.enqueue(conn, "big", {}, queue_bound=10)
    store.enqueue(conn, "good", {}, queue_bound=10)

    def big(_p: Any, _c: Any) -> Any:
        return {"x": "a" * (store.MAX_RESULT_BYTES + 1)}

    worker = Worker(connect, {"big": big, "good": lambda p, c: {"ok": 1}})
    assert worker.run_once() == Outcome("failed")
    assert worker.run_once() == Outcome("succeeded")
    assert (
        conn.execute("SELECT last_error FROM jobs WHERE kind = 'big'").fetchone()[0] == "permanent"
    )


def test_a_server_side_limit_is_decided_by_the_connection(connect: Any) -> None:
    """F-162: ProgramLimitExceeded is an OperationalError; the connection is fine, so the job fails."""
    conn = connect()
    store.enqueue(conn, "lim", {}, queue_bound=10)
    worker = Worker(connect, {"lim": lambda p, c: {}})
    original = store.commit

    def refuse(c: Any, job_id: int, token: int, result: Any) -> None:
        raise psycopg.errors.ProgramLimitExceeded("row too large")

    store.commit = refuse  # type: ignore[assignment]
    try:
        assert worker.run_once() == Outcome("failed")
    finally:
        store.commit = original
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "permanent"


def test_an_unexpected_loop_error_logs_its_class_and_exits_1(
    connect: Any, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-163: a RuntimeError in claim ends the process with exit 1 and logs the class only."""
    worker = Worker(connect, {})

    def broken(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("secret-internal-detail")

    monkeypatch.setattr(store, "claim", broken)
    with caplog.at_level("ERROR", logger="jobs.worker"), pytest.raises(SystemExit) as exit_info:
        worker.serve(threading.Event(), idle_s=0.01)
    assert exit_info.value.code == 1
    assert "RuntimeError" in caplog.text
    assert "secret-internal-detail" not in caplog.text


@pytest.mark.parametrize(
    "error",
    [
        psycopg.errors.QueryCanceled("statement timeout"),
        psycopg.errors.DeadlockDetected("deadlock"),
        psycopg.errors.DiskFull("no space"),
    ],
    ids=["statement-timeout", "deadlock", "disk-full"],
)
def test_a_temporary_commit_failure_is_retried_not_lost(
    connect: Any, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """F-164: a temporary server condition at commit keeps the work and retries it."""
    conn = connect()
    store.enqueue(conn, "t", {}, queue_bound=10)

    def refuse(*_a: Any, **_k: Any) -> None:
        raise error

    monkeypatch.setattr(store, "commit", refuse)
    assert Worker(connect, {"t": lambda p, c: {}}).run_once() == Outcome("queued")
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "retryable"


def test_an_invalid_value_at_commit_fails_the_job_permanently(
    connect: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-164: a result that can never be stored is permanent."""
    conn = connect()
    store.enqueue(conn, "d", {}, queue_bound=10)

    def refuse(*_a: Any, **_k: Any) -> None:
        raise psycopg.errors.InvalidTextRepresentation("bad text")

    monkeypatch.setattr(store, "commit", refuse)
    assert Worker(connect, {"d": lambda p, c: {}}).run_once() == Outcome("failed")
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "permanent"
