# SPDX-License-Identifier: AGPL-3.0-only
"""Celery application for the WP-008 compatibility evidence. Synthetic data only."""

import os
import time
from pathlib import Path

from celery import Celery

ACKS_LATE = os.environ.get("WP008_ACKS_LATE", "1") == "1"
VISIBILITY_TIMEOUT = int(os.environ.get("WP008_VISIBILITY", "15"))
# Kombu default sweep: interval 10 s x throttle 10 = about 100 s. "1" tunes it to about 1 s.
TUNED_RESTORE = os.environ.get("WP008_RESTORE_TUNED", "0") == "1"

app = Celery("wp008", broker=os.environ.get("WP008_BROKER", "redis://127.0.0.1:6390/0"))
app.conf.update(
    result_backend=None,
    task_default_queue="wp008",
    task_acks_late=ACKS_LATE,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=2,
    broker_transport_options={
        "visibility_timeout": VISIBILITY_TIMEOUT,
        **(
            {"unacked_restore_interval": 1, "unacked_restore_throttle": 1}
            if TUNED_RESTORE
            else {}
        ),
    },
)


def _mark(marker_dir: str, name: str, line: str) -> None:
    with (Path(marker_dir) / name).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


BEAT_MARKER = os.environ.get("WP008_BEAT_MARKER", "/tmp")
app.conf.beat_schedule = {
    "tick": {"task": "wp008.noop", "schedule": 2.0, "args": ("beat-tick", BEAT_MARKER)},
}


@app.task(name="wp008.slow", max_retries=0)
def slow(job_id: str, seconds: float, marker_dir: str) -> str:
    _mark(marker_dir, f"{job_id}.attempts", f"start pid={os.getpid()} t={time.time():.3f}")
    time.sleep(seconds)
    _mark(marker_dir, f"{job_id}.done", f"done pid={os.getpid()} t={time.time():.3f}")
    return job_id


@app.task(name="wp008.noop", max_retries=0)
def noop(job_id: str, marker_dir: str) -> str:
    _mark(marker_dir, f"{job_id}.done", f"done pid={os.getpid()} t={time.time():.3f}")
    return job_id
