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
