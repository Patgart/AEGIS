# SPDX-License-Identifier: AGPL-3.0-only
"""PO-021 store rules (WP-015 J1 to J7, J10): admission, claims, fencing, retries, cancellation."""

import random
import time
from typing import Any

import psycopg
import pytest

from jobs import store


def _count(conn: psycopg.Connection[Any], status: str) -> int:
    return int(conn.execute("SELECT count(*) FROM jobs WHERE status = %s", (status,)).fetchone()[0])  # type: ignore[index]


def test_enqueue_joins_the_callers_transaction(conn: psycopg.Connection[Any]) -> None:
    with pytest.raises(RuntimeError), conn.transaction():
        store.enqueue(conn, "email", {"to": "x"}, queue_bound=10)
        raise RuntimeError("business change failed")
    assert _count(conn, "queued") == 0


def test_dedup_returns_the_live_job_and_a_failed_key_is_reusable(
    conn: psycopg.Connection[Any],
) -> None:
    first, created = store.enqueue(conn, "scan", {}, queue_bound=10, dedup_key="k1")
    again, created_again = store.enqueue(conn, "scan", {}, queue_bound=10, dedup_key="k1")
    assert created and not created_again and first == again
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    assert store.fail(conn, claim.id, claim.token, "boom", permanent=True) == "failed"
    third, created_third = store.enqueue(conn, "scan", {}, queue_bound=10, dedup_key="k1")
    assert created_third and third != first


def test_bound_counts_running_jobs_so_a_retry_always_has_its_slot(
    conn: psycopg.Connection[Any],
) -> None:
    store.enqueue(conn, "a", {}, queue_bound=2)
    store.enqueue(conn, "b", {}, queue_bound=2)
    assert store.claim(conn, lease_s=30, max_running=5) is not None  # one running, one queued
    with pytest.raises(store.QueueFullError):
        store.enqueue(conn, "c", {}, queue_bound=2)


def test_claim_respects_the_global_concurrency_limit(conn: psycopg.Connection[Any]) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    store.enqueue(conn, "b", {}, queue_bound=10)
    assert store.claim(conn, lease_s=30, max_running=1) is not None
    assert store.claim(conn, lease_s=30, max_running=1) is None


def test_each_job_is_claimed_once_by_competing_claimers(connect: Any) -> None:
    setup = connect()
    for i in range(60):
        store.enqueue(setup, "n", {"i": i}, queue_bound=100)
    seen: list[int] = []
    workers = [connect(), connect()]
    while True:
        progressed = False
        for worker_conn in workers:
            claim = store.claim(worker_conn, lease_s=30, max_running=1000)
            if claim is not None:
                seen.append(claim.id)
                progressed = True
        if not progressed:
            break
    assert len(seen) == 60 and len(set(seen)) == 60


def test_renew_then_fenced_commit_publishes_once(conn: psycopg.Connection[Any]) -> None:
    job_id, _ = store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None and claim.id == job_id
    store.renew(conn, claim.id, claim.token, lease_s=30)
    store.commit(conn, claim.id, claim.token, {"ok": True})
    assert _count(conn, "succeeded") == 1
    assert conn.execute("SELECT count(*) FROM job_results").fetchone()[0] == 1  # type: ignore[index]


def test_stale_token_cannot_commit_after_the_job_was_reclaimed(
    conn: psycopg.Connection[Any],
) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    first = store.claim(conn, lease_s=1, max_running=5)
    assert first is not None
    time.sleep(1.2)
    assert store.reconcile(conn, rng=random.Random(1))["returned"] == 1
    conn.execute("UPDATE jobs SET due_at = now()")
    second = store.claim(conn, lease_s=30, max_running=5)
    assert second is not None and second.token == first.token + 1
    with pytest.raises(store.LeaseLostError):
        store.commit(conn, first.id, first.token, {"stale": True})
    store.commit(conn, second.id, second.token, {"fresh": True})
    assert conn.execute("SELECT result FROM job_results").fetchone()[0] == {"fresh": True}  # type: ignore[index]


def test_renewal_is_the_stop_check_and_a_cancelled_job_is_not_extended(
    conn: psycopg.Connection[Any],
) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    assert store.request_cancel(conn, claim.id) == "cancelling"
    with pytest.raises(store.StoppedError):
        store.renew(conn, claim.id, claim.token, lease_s=30)
    store.finish_cancelled(conn, claim.id, claim.token)
    assert _count(conn, "cancelled") == 1


def test_cancelling_a_queued_job_is_immediate_and_finished_jobs_refuse(
    conn: psycopg.Connection[Any],
) -> None:
    queued, _ = store.enqueue(conn, "a", {}, queue_bound=10)
    assert store.request_cancel(conn, queued) == "cancelled"
    done, _ = store.enqueue(conn, "b", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None and claim.id == done
    store.commit(conn, claim.id, claim.token, {})
    with pytest.raises(store.JobFinishedError):
        store.request_cancel(conn, done)


def test_failures_retry_with_backoff_until_the_attempt_limit(conn: psycopg.Connection[Any]) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10, max_attempts=2)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    assert store.fail(conn, claim.id, claim.token, "transient", rng=random.Random(3)) == "queued"
    conn.execute("UPDATE jobs SET due_at = now()")
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None and claim.attempts == 2
    assert store.fail(conn, claim.id, claim.token, "transient again") == "failed"
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "transient again"  # type: ignore[index]


def test_permanent_errors_are_not_retried(conn: psycopg.Connection[Any]) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    assert store.fail(conn, claim.id, claim.token, "bad input", permanent=True) == "failed"


def test_expired_lease_at_the_attempt_limit_fails_the_job(conn: psycopg.Connection[Any]) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10, max_attempts=1)
    claim = store.claim(conn, lease_s=1, max_running=5)
    assert claim is not None
    time.sleep(1.2)
    assert store.reconcile(conn)["failed"] == 1
    assert _count(conn, "failed") == 1


def test_reconcile_ends_a_cancelling_job_whose_worker_is_gone(
    conn: psycopg.Connection[Any],
) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=1, max_running=5)
    assert claim is not None
    store.request_cancel(conn, claim.id)
    time.sleep(1.2)
    assert store.reconcile(conn)["cancelled"] == 1
    assert _count(conn, "cancelled") == 1


def test_backoff_stays_within_the_cap_and_the_jitter_bound() -> None:
    rng = random.Random(7)
    for attempt in range(0, 12):
        value = store.backoff_seconds(attempt, rng)
        assert min(16, 2**attempt) <= value <= min(16, 2**attempt) + 2


def test_snapshot_reports_states_and_oldest_due_age(conn: psycopg.Connection[Any]) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    snap = store.snapshot(conn)
    assert snap["status_queued"] == 1.0
    assert snap["oldest_due_seconds"] >= 0.0
    assert snap["expired_leases"] == 0.0
