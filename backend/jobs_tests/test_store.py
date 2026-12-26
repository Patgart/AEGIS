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
    assert store.fail(conn, claim.id, claim.token, "permanent", permanent=True) == "failed"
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
    assert store.fail(conn, claim.id, claim.token, "retryable", rng=random.Random(3)) == "queued"
    conn.execute("UPDATE jobs SET due_at = now()")
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None and claim.attempts == 2
    assert store.fail(conn, claim.id, claim.token, "retryable") == "failed"
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "retryable"  # type: ignore[index]


def test_permanent_errors_are_not_retried(conn: psycopg.Connection[Any]) -> None:
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    assert store.fail(conn, claim.id, claim.token, "permanent", permanent=True) == "failed"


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


def test_only_closed_error_codes_are_stored(conn: psycopg.Connection[Any]) -> None:
    """F-149: free text (and NUL bytes) can never reach last_error."""
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    with pytest.raises(store.JobError):
        store.fail(conn, claim.id, claim.token, "boom\x00 secret=abc")
    assert conn.execute("SELECT status FROM jobs").fetchone()[0] == "running"  # type: ignore[index]
    assert store.fail(conn, claim.id, claim.token, "unknown-kind", permanent=True) == "failed"
    assert conn.execute("SELECT last_error FROM jobs").fetchone()[0] == "unknown-kind"  # type: ignore[index]


def test_a_cancelling_job_that_fails_ends_cancelled_and_is_not_requeued(
    conn: psycopg.Connection[Any],
) -> None:
    """F-150: fail on a cancelling job ends cancelled; it is never requeued."""
    store.enqueue(conn, "a", {}, queue_bound=10, max_attempts=3)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    store.request_cancel(conn, claim.id)
    assert store.fail(conn, claim.id, claim.token, "retryable") == "cancelled"
    assert _count(conn, "queued") == 0
    assert _count(conn, "cancelled") == 1


def test_a_succeeded_job_is_not_overwritten_by_a_late_failure(
    conn: psycopg.Connection[Any],
) -> None:
    """F-150: once committed, a stale worker's fail or finish_cancelled is refused."""
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    store.commit(conn, claim.id, claim.token, {"ok": 1})
    with pytest.raises(store.LeaseLostError):
        store.fail(conn, claim.id, claim.token, "retryable")
    with pytest.raises(store.LeaseLostError):
        store.finish_cancelled(conn, claim.id, claim.token)
    assert _count(conn, "succeeded") == 1


def test_a_cancelled_job_persists_after_the_commit_is_refused(
    conn: psycopg.Connection[Any],
) -> None:
    """F-150: commit on a cancelling job raises StoppedError and keeps the cancelled state."""
    store.enqueue(conn, "a", {}, queue_bound=10)
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    store.request_cancel(conn, claim.id)
    with pytest.raises(store.StoppedError):
        store.commit(conn, claim.id, claim.token, {"late": True})
    assert _count(conn, "cancelled") == 1
    store.finish_cancelled(conn, claim.id, claim.token)  # the worker's follow-up is harmless
    assert conn.execute("SELECT count(*) FROM job_results").fetchone()[0] == 0  # type: ignore[index]


def test_purge_removes_finished_jobs_and_their_results_past_retention(
    conn: psycopg.Connection[Any],
) -> None:
    """Finished jobs and results are removed only after the retention window (ADR-035)."""
    for i in range(3):
        store.enqueue(conn, "a", {"i": i}, queue_bound=10)
    for _ in range(3):
        claim = store.claim(conn, lease_s=30, max_running=5)
        assert claim is not None
        store.commit(conn, claim.id, claim.token, {})
    conn.execute("UPDATE jobs SET updated_at = now() - interval '2 hours' WHERE id = 1")
    assert store.purge_finished(conn, older_than_s=3600, batch=1) == 1
    assert conn.execute("SELECT count(*) FROM job_results").fetchone()[0] == 2  # type: ignore[index]
    assert store.purge_finished(conn, older_than_s=86400) == 0
    assert _count(conn, "succeeded") == 2


def test_a_purged_succeeded_job_frees_its_dedup_key(conn: psycopg.Connection[Any]) -> None:
    first, _ = store.enqueue(conn, "a", {}, queue_bound=10, dedup_key="p")
    claim = store.claim(conn, lease_s=30, max_running=5)
    assert claim is not None
    store.commit(conn, claim.id, claim.token, {})
    conn.execute("UPDATE jobs SET updated_at = now() - interval '2 hours'")
    assert store.purge_finished(conn, older_than_s=3600) == 1
    again, created = store.enqueue(conn, "a", {}, queue_bound=10, dedup_key="p")
    assert created and again != first
