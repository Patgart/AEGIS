# SPDX-License-Identifier: AGPL-3.0-only
"""PO-021 scheduler: one active scheduler, latest-slot coalescing, no duplicate enqueue (J8)."""

import time
from typing import Any

import pytest

from jobs import scheduler, store


def _jobs(conn: Any) -> int:
    return int(conn.execute("SELECT count(*) FROM jobs").fetchone()[0])


def test_a_second_scheduler_on_standby_enqueues_nothing(connect: Any) -> None:
    holder, standby, work = connect(), connect(), connect()
    scheduler.add_schedule(work, "digest", "digest", 60, {}, first_due_epoch=time.time() - 1)
    holder.execute("SELECT pg_advisory_lock(%s)", (scheduler.SCHEDULER_LOCK,))
    assert scheduler.tick(standby, work, queue_bound=10) == {
        "standby": 1,
        "enqueued": 0,
        "duplicates": 0,
    }
    assert _jobs(work) == 0
    holder.execute("SELECT pg_advisory_unlock(%s)", (scheduler.SCHEDULER_LOCK,))


def test_a_repeated_pass_in_the_same_slot_does_not_duplicate(connect: Any) -> None:
    lock, work = connect(), connect()
    now = 1_000_000.0
    scheduler.add_schedule(work, "digest", "digest", 60, {}, first_due_epoch=now - 1)
    assert scheduler.tick(lock, work, queue_bound=10, now_epoch=now)["enqueued"] == 1
    # Same slot again (the next due time is in the future, so force a due row to test dedup).
    work.execute("UPDATE job_schedules SET next_due = to_timestamp(%s)", (now - 1,))
    assert scheduler.tick(lock, work, queue_bound=10, now_epoch=now)["duplicates"] == 1
    assert _jobs(work) == 1


def test_missed_slots_coalesce_into_one_job(connect: Any) -> None:
    lock, work = connect(), connect()
    now = 2_000_000.0
    scheduler.add_schedule(work, "sync", "sync", 60, {}, first_due_epoch=now - 600)
    assert scheduler.tick(lock, work, queue_bound=10, now_epoch=now) == {
        "standby": 0,
        "enqueued": 1,
        "duplicates": 0,
    }
    assert _jobs(work) == 1
    nxt = work.execute("SELECT extract(epoch FROM next_due) FROM job_schedules").fetchone()[0]  # type: ignore[index]
    assert nxt > now


def test_a_full_queue_refuses_the_slot_and_the_schedule_stays_due(connect: Any) -> None:
    lock, work = connect(), connect()
    now = 3_000_000.0
    scheduler.add_schedule(work, "s", "k", 60, {}, first_due_epoch=now - 1)
    store.enqueue(work, "filler", {}, queue_bound=1)
    with pytest.raises(store.QueueFullError):
        scheduler.tick(lock, work, queue_bound=1, now_epoch=now)
    assert _jobs(work) == 1  # only the filler; the slot was not enqueued
    due = work.execute("SELECT next_due <= to_timestamp(%s) FROM job_schedules", (now,)).fetchone()[
        0
    ]  # type: ignore[index]
    assert due is True
    # The lock was released after the refusal, so the next pass with room enqueues the slot.
    store.claim(work, lease_s=30, max_running=5)
    store.request_cancel(work, 1)
    assert scheduler.tick(lock, work, queue_bound=10, now_epoch=now)["enqueued"] == 1
