# SPDX-License-Identifier: AGPL-3.0-only
"""Job store: enqueue, claim, renew, fenced commit, retry, cancel and reconcile (WP-015 model).

Every function takes an open connection and runs its own transaction, except enqueue, which
joins the caller's transaction so that a job is committed together with the business change.
Leases are measured with the database clock. A claim, a renewal and a commit each carry the
fencing token they were given; a stale token is refused (LeaseLostError).
"""

from __future__ import annotations

import json
import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

ACTIVE = ("queued", "running", "cancelling")
LIVE = ("queued", "running", "cancelling", "succeeded")
RETRY_CAP_S = 16
MAX_RESULT_BYTES = 256 * 1024  # F-162: a larger result is refused before any SQL runs
ERROR_CODES = ("retryable", "permanent", "unknown-kind", "lease-expired")  # F-149: closed set
CLAIM_LOCK = 0x4A4F4201
ADMISSION_LOCK = 0x4A4F4202


class JobError(Exception):
    """Base class for refusals that callers answer with a fixed code."""


class QueueFullError(JobError):
    """Admission refused: the bound counts every unfinished job (reserved capacity, F-089)."""


class LeaseLostError(JobError):
    """The token is stale or the lease has expired. The worker must abandon the work."""


class StoppedError(JobError):
    """Cancellation or revocation was requested. No further step may start."""


class JobFinishedError(JobError):
    """Cancellation requested for a job that already succeeded or failed (409)."""


@dataclass(frozen=True)
class Claim:
    id: int
    kind: str
    payload: Mapping[str, Any]
    token: int
    attempts: int
    max_attempts: int


def backoff_seconds(attempt: int, rng: random.Random | None = None) -> int:
    """Exponential backoff min(16, 2^attempt) plus jitter below 3 seconds (J6)."""
    jitter = int((rng or random).randrange(0, 3))
    base: int = min(RETRY_CAP_S, 2 ** max(attempt, 0))
    return base + jitter


def enqueue(
    conn: psycopg.Connection[Any],
    kind: str,
    payload: Mapping[str, Any],
    *,
    queue_bound: int,
    dedup_key: str | None = None,
    delay_s: int = 0,
    max_attempts: int = 3,
) -> tuple[int, bool]:
    """Return (job id, created). Joins the caller's transaction; the caller commits.

    The admission lock is transaction scoped: it is held from here until the caller commits, so
    the caller should enqueue as its last write (measured in jobs_tests/test_admission_lock.py).
    The dedup key is checked again under the lock, and a concurrent insert of the same live key
    resolves to the existing job instead of a unique violation (F-147).
    """
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (ADMISSION_LOCK,))
        if dedup_key is not None:
            existing = _live_by_key(cur, dedup_key)
            if existing is not None:
                return existing, False
        cur.execute("SELECT count(*) FROM jobs WHERE status = ANY(%s)", (list(ACTIVE),))
        unfinished = int(_one(cur)[0])
        if unfinished >= queue_bound:
            raise QueueFullError(f"{unfinished} unfinished jobs at bound {queue_bound}")
        cur.execute(
            """INSERT INTO jobs (kind, dedup_key, status, max_attempts, due_at, payload)
               VALUES (%s, %s, 'queued', %s, now() + make_interval(secs => %s), %s)
               ON CONFLICT (dedup_key) WHERE status IN ('queued', 'running', 'cancelling', 'succeeded')
               DO NOTHING
               RETURNING id""",
            (kind, dedup_key, max_attempts, delay_s, Jsonb(dict(payload))),
        )
        row = cur.fetchone()
        if row is not None:
            return int(row[0]), True
        if dedup_key is None:
            raise JobError("insert produced no row")
        existing = _live_by_key(cur, dedup_key)
        if existing is None:
            raise JobError("conflicting live key vanished")
        return existing, False


def _live_by_key(cur: psycopg.Cursor[Any], dedup_key: str) -> int | None:
    cur.execute(
        "SELECT id FROM jobs WHERE dedup_key = %s AND status = ANY(%s)",
        (dedup_key, list(LIVE)),
    )
    row = cur.fetchone()
    return None if row is None else int(row[0])


def claim(conn: psycopg.Connection[Any], *, lease_s: int, max_running: int) -> Claim | None:
    """Claim the oldest due job under the global concurrency limit (J3, J7)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (CLAIM_LOCK,))
        cur.execute(
            "SELECT count(*) FROM jobs WHERE status IN ('running', 'cancelling') AND lease_until > now()"
        )
        if int(_one(cur)[0]) >= max_running:
            return None
        cur.execute(
            """UPDATE jobs SET status = 'running', attempts = attempts + 1, token = token + 1,
                   lease_until = now() + make_interval(secs => %s), updated_at = now()
             WHERE id = (SELECT id FROM jobs WHERE status = 'queued' AND due_at <= now()
                         ORDER BY due_at, id LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id, kind, payload, token, attempts, max_attempts""",
            (lease_s,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return Claim(int(row[0]), str(row[1]), row[2], int(row[3]), int(row[4]), int(row[5]))


def _locked(cur: psycopg.Cursor[Any], job_id: int) -> tuple[str, int, bool, bool]:
    cur.execute(
        """SELECT status, token, lease_until > now(), cancel_requested
             FROM jobs WHERE id = %s FOR UPDATE""",
        (job_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise LeaseLostError("unknown job")
    return str(row[0]), int(row[1]), bool(row[2]), bool(row[3])


def renew(conn: psycopg.Connection[Any], job_id: int, token: int, *, lease_s: int) -> None:
    """Extend the lease. This is also the stop check: a cancelled job is never extended (F-090)."""
    with conn.transaction(), conn.cursor() as cur:
        status, current, lease_ok, cancelled = _locked(cur, job_id)
        if current != token or not lease_ok or status not in ("running", "cancelling"):
            raise LeaseLostError("stale token or expired lease")
        if status == "cancelling" or cancelled:
            raise StoppedError("cancellation requested")
        cur.execute(
            "UPDATE jobs SET lease_until = now() + make_interval(secs => %s), updated_at = now() WHERE id = %s",
            (lease_s, job_id),
        )


def commit(
    conn: psycopg.Connection[Any], job_id: int, token: int, result: Mapping[str, Any]
) -> None:
    """Fenced commit: result and succeeded state together, or nothing (J3, J4).

    A stop found here marks the job cancelled in its own committed transaction (F-150); the
    StoppedError is raised after that transaction ends, so the cancelled state is kept.
    """
    encoded = json.dumps(dict(result), allow_nan=False).encode()
    if len(encoded) > MAX_RESULT_BYTES:
        raise JobError(f"result exceeds {MAX_RESULT_BYTES} bytes")
    stopped = False
    with conn.transaction(), conn.cursor() as cur:
        status, current, lease_ok, cancelled = _locked(cur, job_id)
        if current != token or not lease_ok or status not in ("running", "cancelling"):
            raise LeaseLostError("stale token or expired lease")
        if status == "cancelling" or cancelled:
            cur.execute(
                "UPDATE jobs SET status = 'cancelled', lease_until = NULL, updated_at = now() WHERE id = %s",
                (job_id,),
            )
            stopped = True
        else:
            cur.execute(
                "INSERT INTO job_results (job_id, result) VALUES (%s, %s)",
                (job_id, Jsonb(json.loads(encoded))),
            )
            cur.execute(
                "UPDATE jobs SET status = 'succeeded', lease_until = NULL, updated_at = now() WHERE id = %s",
                (job_id,),
            )
    if stopped:
        raise StoppedError("cancellation requested before commit")


def fail(
    conn: psycopg.Connection[Any],
    job_id: int,
    token: int,
    code: str,
    *,
    permanent: bool = False,
    rng: random.Random | None = None,
) -> str:
    """Record a failed attempt with a closed error code (F-149). Returns the new status.

    A cancelling job ends cancelled and is never requeued (F-150).
    """
    if code not in ERROR_CODES:
        raise JobError(f"error code not in the closed set: {code}")
    with conn.transaction(), conn.cursor() as cur:
        status, current, lease_ok, _cancelled = _locked(cur, job_id)
        if current != token or not lease_ok or status not in ("running", "cancelling"):
            raise LeaseLostError("stale token or expired lease")
        if status == "cancelling":
            cur.execute(
                "UPDATE jobs SET status = 'cancelled', lease_until = NULL, updated_at = now() WHERE id = %s",
                (job_id,),
            )
            return "cancelled"
        cur.execute("SELECT attempts, max_attempts FROM jobs WHERE id = %s", (job_id,))
        attempts, max_attempts = (int(v) for v in _one(cur))
        if permanent or attempts >= max_attempts:
            cur.execute(
                "UPDATE jobs SET status = 'failed', lease_until = NULL, last_error = %s, updated_at = now() WHERE id = %s",
                (code, job_id),
            )
            return "failed"
        delay = backoff_seconds(attempts, rng)
        cur.execute(
            """UPDATE jobs SET status = 'queued', lease_until = NULL, last_error = %s,
                   due_at = now() + make_interval(secs => %s), updated_at = now()
             WHERE id = %s""",
            (code, delay, job_id),
        )
        return "queued"


def finish_cancelled(conn: psycopg.Connection[Any], job_id: int, token: int) -> None:
    """A worker that stopped at its check marks its own job cancelled (token checked).

    Only a running or cancelling job can change here, so a succeeded job is never overwritten.
    A job that commit already marked cancelled (same token) is left as it is.
    """
    with conn.transaction(), conn.cursor() as cur:
        status, current, _lease_ok, _cancelled = _locked(cur, job_id)
        if current == token and status == "cancelled":
            return
        if current != token or status not in ("running", "cancelling"):
            raise LeaseLostError("stale token or finished job")
        cur.execute(
            "UPDATE jobs SET status = 'cancelled', lease_until = NULL, updated_at = now() WHERE id = %s",
            (job_id,),
        )


def request_cancel(conn: psycopg.Connection[Any], job_id: int) -> str:
    """ADR-014 table: queued -> cancelled, running -> cancelling, terminal states unchanged or 409."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT status FROM jobs WHERE id = %s FOR UPDATE", (job_id,))
        row = cur.fetchone()
        if row is None:
            raise JobError("unknown job")
        status = str(row[0])
        if status in ("succeeded", "failed"):
            raise JobFinishedError(status)
        if status in ("cancelling", "cancelled"):
            return status
        new = "cancelled" if status == "queued" else "cancelling"
        cur.execute(
            "UPDATE jobs SET status = %s, cancel_requested = true, lease_until = CASE WHEN %s = 'cancelled' THEN NULL ELSE lease_until END, updated_at = now() WHERE id = %s",
            (new, new, job_id),
        )
        return new


def reconcile(conn: psycopg.Connection[Any], *, rng: random.Random | None = None) -> dict[str, int]:
    """Return expired leases and end cancelling jobs without a worker (J5, F-090)."""
    counts = {"returned": 0, "failed": 0, "cancelled": 0}
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """SELECT id, attempts, max_attempts, cancel_requested, status FROM jobs
                WHERE status IN ('running', 'cancelling') AND lease_until <= now()
                FOR UPDATE SKIP LOCKED"""
        )
        for job_id, attempts, max_attempts, _cancel, status in cur.fetchall():
            if status == "cancelling":
                cur.execute(
                    "UPDATE jobs SET status = 'cancelled', lease_until = NULL, updated_at = now() WHERE id = %s",
                    (job_id,),
                )
                counts["cancelled"] += 1
            elif attempts >= max_attempts:
                cur.execute(
                    "UPDATE jobs SET status = 'failed', lease_until = NULL, last_error = 'lease-expired', updated_at = now() WHERE id = %s",
                    (job_id,),
                )
                counts["failed"] += 1
            else:
                delay = backoff_seconds(int(attempts), rng)
                cur.execute(
                    """UPDATE jobs SET status = 'queued', lease_until = NULL, last_error = 'lease-expired',
                           due_at = now() + make_interval(secs => %s), updated_at = now()
                     WHERE id = %s""",
                    (delay, job_id),
                )
                counts["returned"] += 1
    return counts


def purge_finished(conn: psycopg.Connection[Any], *, older_than_s: int, batch: int = 500) -> int:
    """Delete finished jobs and their results older than the retention window, in batches.

    The window must be longer than the longest dedup window a caller relies on, because a purged
    succeeded job frees its key. Returns the number of jobs deleted.
    """
    deleted = 0
    while True:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """WITH victims AS (
                       SELECT id FROM jobs
                        WHERE status IN ('succeeded', 'failed', 'cancelled')
                          AND updated_at < now() - make_interval(secs => %s)
                        ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED),
                   results AS (DELETE FROM job_results WHERE job_id IN (SELECT id FROM victims))
                   DELETE FROM jobs WHERE id IN (SELECT id FROM victims)""",
                (older_than_s, batch),
            )
            count = cur.rowcount
        deleted += max(count, 0)
        if count < batch:
            return deleted


def snapshot(conn: psycopg.Connection[Any]) -> dict[str, float]:
    """Health signals for telemetry: counts by state, oldest due age, expired leases."""
    with conn.cursor() as cur:
        cur.execute("SELECT status, count(*) FROM jobs GROUP BY status")
        by_status = {str(s): int(n) for s, n in cur.fetchall()}
        cur.execute(
            "SELECT COALESCE(EXTRACT(EPOCH FROM now() - min(due_at)), 0) FROM jobs WHERE status = 'queued' AND due_at <= now()"
        )
        oldest = float(_one(cur)[0])
        cur.execute(
            "SELECT count(*) FROM jobs WHERE status IN ('running', 'cancelling') AND lease_until <= now()"
        )
        expired = int(_one(cur)[0])
    out: dict[str, float] = {f"status_{s}": float(by_status.get(s, 0)) for s in
                             ("queued", "running", "cancelling", "succeeded", "failed", "cancelled")}  # fmt: skip
    out["oldest_due_seconds"] = max(oldest, 0.0)
    out["expired_leases"] = float(expired)
    return out


def _one(cur: psycopg.Cursor[Any]) -> tuple[Any, ...]:
    row = cur.fetchone()
    if row is None:
        raise JobError("no row")
    return tuple(row)
