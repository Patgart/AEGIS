# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL-only job runner for the WP-008 comparison. Evidence only, not product code.

Claims a job with FOR UPDATE SKIP LOCKED and a lease. A job whose lease expired is claimed again.
Two switches isolate the design elements under test (environment, default on):
- WP008_PG_RENEW=1: a renewal thread extends the lease every lease/3 seconds while the job runs.
- WP008_PG_FENCE=1: the completion update is conditional on the attempt number that claimed the
  job, so a stale worker cannot commit after its job was claimed again.
"""

import os
import sys
import threading
import time
from pathlib import Path

import psycopg

DSN = os.environ["WP008_PG_DSN"]
LEASE = int(os.environ.get("WP008_PG_LEASE", "10"))
MARKER_DIR = Path(os.environ["WP008_MARKER_DIR"])
RENEW = os.environ.get("WP008_PG_RENEW", "1") == "1"
FENCE = os.environ.get("WP008_PG_FENCE", "1") == "1"

CLAIM = f"""
UPDATE wp008_jobs SET state = 'running', attempts = attempts + 1,
       lease_until = now() + interval '{LEASE} seconds'
 WHERE id = (
   SELECT id FROM wp008_jobs
    WHERE state = 'queued' OR (state = 'running' AND lease_until < now())
    ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id, job_id, kind, payload_seconds, attempts
"""


def _mark(name: str, line: str) -> None:
    with (MARKER_DIR / name).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _renew(row_id: int, attempt: int, stop: threading.Event) -> None:
    with psycopg.connect(DSN, autocommit=True) as conn:
        while not stop.wait(LEASE / 3):
            conn.execute(
                f"UPDATE wp008_jobs SET lease_until = now() + interval '{LEASE} seconds' "
                "WHERE id = %s AND attempts = %s AND state = 'running'",
                (row_id, attempt),
            )


def main() -> int:
    """Reconnects after a lost connection. A job in flight keeps its lease and is reclaimed."""
    idle_limit = float(os.environ.get("WP008_PG_IDLE", "600"))
    idle_since = time.monotonic()
    while True:
        try:
            with psycopg.connect(DSN, autocommit=True) as conn:
                return _loop(conn, idle_limit, idle_since)
        except psycopg.OperationalError:
            _mark("runner.reconnects", f"reconnect t={time.time():.3f}")
            time.sleep(0.5)
            idle_since = time.monotonic()


def _loop(conn: psycopg.Connection[tuple[object, ...]], idle_limit: float, idle_since: float) -> int:
    while True:
        with conn.cursor() as cur:
            cur.execute(CLAIM)
            row = cur.fetchone()
        if row is None:
            if time.monotonic() - idle_since > idle_limit:
                return 0
            time.sleep(0.05)
            continue
        idle_since = time.monotonic()
        row_id, job_id, kind, seconds, attempt = row
        _mark(f"{job_id}.attempts", f"start pid={os.getpid()} t={time.time():.3f}")
        stop = threading.Event()
        renewer = None
        if RENEW:
            renewer = threading.Thread(target=_renew, args=(row_id, attempt, stop), daemon=True)
            renewer.start()
        try:
            if kind == "slow":
                time.sleep(float(seconds))
        finally:
            stop.set()
            if renewer is not None:
                renewer.join()
        if FENCE:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE wp008_jobs SET state = 'done' "
                    "WHERE id = %s AND attempts = %s AND state = 'running'",
                    (row_id, attempt),
                )
                committed = cur.rowcount == 1
        else:
            with conn.cursor() as cur:
                cur.execute("UPDATE wp008_jobs SET state = 'done' WHERE id = %s", (row_id,))
            committed = True
        if committed:
            _mark(f"{job_id}.done", f"done pid={os.getpid()} t={time.time():.3f}")
        else:
            _mark(f"{job_id}.fenced", f"stale attempt={attempt} pid={os.getpid()}")


if __name__ == "__main__":
    sys.exit(main())
