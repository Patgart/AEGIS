# SPDX-License-Identifier: AGPL-3.0-only
"""F-147: concurrent same-key enqueue resolves to one job; the admission lock wait is measured."""

import threading
import time
from typing import Any

from jobs import store


def test_concurrent_same_key_enqueues_create_exactly_one_job(connect: Any) -> None:
    conns = [connect() for _ in range(6)]
    barrier = threading.Barrier(len(conns))
    results: list[tuple[int, bool]] = []
    errors: list[BaseException] = []
    guard = threading.Lock()

    def enqueue(conn: Any) -> None:
        try:
            barrier.wait()
            with conn.transaction():
                outcome = store.enqueue(conn, "k", {}, queue_bound=50, dedup_key="same")
            with guard:
                results.append(outcome)
        except BaseException as exc:
            with guard:
                errors.append(exc)

    threads = [threading.Thread(target=enqueue, args=(c,)) for c in conns]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    assert len({job_id for job_id, _ in results}) == 1
    assert sum(1 for _, created in results if created) == 1
    assert conns[0].execute("SELECT count(*) FROM jobs").fetchone()[0] == 1


def test_the_admission_lock_is_held_until_the_caller_commits(connect: Any) -> None:
    """Measured wait: a caller that enqueues while another transaction holds the admission lock
    waits for that transaction's end. The wait is what other callers pay; keep enqueue last."""
    holder, caller = connect(), connect()
    holder.execute("BEGIN")
    holder.execute("SELECT pg_advisory_xact_lock(%s)", (store.ADMISSION_LOCK,))
    holds = 0.6

    def release() -> None:
        time.sleep(holds)
        holder.execute("COMMIT")

    thread = threading.Thread(target=release)
    thread.start()
    started = time.monotonic()
    with caller.transaction():
        store.enqueue(caller, "a", {}, queue_bound=10)
    waited = time.monotonic() - started
    thread.join()
    assert waited >= holds - 0.1
    assert waited < holds + 5.0  # no unbounded stall once the holder commits
