# SPDX-License-Identifier: AGPL-3.0-only
"""Schedules with one active scheduler (WP-015 J8). Two copies are harmless: the second one
does not obtain the session lock and enqueues nothing."""

from __future__ import annotations

import time
import zlib
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from jobs.store import QueueFullError, enqueue

SCHEDULER_LOCK = 0x4A4F4203


def _jitter(name: str, interval_s: int) -> int:
    """Deterministic jitter per schedule, below a tenth of its interval."""
    return zlib.crc32(name.encode()) % max(1, interval_s // 10)


def add_schedule(
    conn: psycopg.Connection[Any],
    name: str,
    kind: str,
    interval_s: int,
    payload: dict[str, Any],
    *,
    first_due_epoch: float | None = None,
) -> None:
    due = first_due_epoch if first_due_epoch is not None else time.time()
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """INSERT INTO job_schedules (name, kind, interval_s, next_due, payload)
               VALUES (%s, %s, %s, to_timestamp(%s), %s)
               ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind,
                   interval_s = EXCLUDED.interval_s, payload = EXCLUDED.payload""",
            (name, kind, interval_s, due, Jsonb(payload)),
        )


def tick(
    lock_conn: psycopg.Connection[Any],
    work_conn: psycopg.Connection[Any],
    *,
    queue_bound: int,
    now_epoch: float | None = None,
) -> dict[str, int]:
    """One scheduler pass. Returns counts: standby (lock held elsewhere), enqueued, duplicates.

    The session lock is held on lock_conn for the whole pass. Each due schedule enqueues the
    latest slot only, keyed by schedule and slot, so missed slots coalesce and a repeated pass
    does not duplicate.
    """
    now = time.time() if now_epoch is None else now_epoch
    with lock_conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (SCHEDULER_LOCK,))
        held = bool(cur.fetchone()[0])  # type: ignore[index]
    if not held:
        return {"standby": 1, "enqueued": 0, "duplicates": 0, "refused": 0}
    enqueued = duplicates = refused = 0
    try:
        with work_conn.transaction(), work_conn.cursor() as cur:
            cur.execute(
                "SELECT name, kind, interval_s, payload FROM job_schedules "
                "WHERE next_due <= to_timestamp(%s) FOR UPDATE",
                (now,),
            )
            due = cur.fetchall()
            for name, kind, interval_s, payload in due:
                jitter = _jitter(str(name), int(interval_s))
                slot = int((now - jitter) // int(interval_s))
                key = f"schedule:{name}:{slot}"
                # A savepoint per schedule: a full queue refuses this slot only (F-166). The
                # schedule stays due, so the next pass tries again once the queue has room.
                try:
                    with work_conn.transaction():
                        _id, created = enqueue(
                            work_conn,
                            str(kind),
                            dict(payload),
                            queue_bound=queue_bound,
                            dedup_key=key,
                        )
                except QueueFullError:
                    refused += 1
                    continue
                if created:
                    enqueued += 1
                else:
                    duplicates += 1
                next_due = (slot + 1) * int(interval_s) + jitter
                cur.execute(
                    "UPDATE job_schedules SET next_due = to_timestamp(%s) WHERE name = %s",
                    (next_due, name),
                )
    finally:
        with lock_conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", (SCHEDULER_LOCK,))
    return {"standby": 0, "enqueued": enqueued, "duplicates": duplicates, "refused": refused}
