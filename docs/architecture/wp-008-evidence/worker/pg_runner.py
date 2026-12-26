# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL-only job runner for the WP-008 comparison. Evidence only, not product code.

Claims a job with FOR UPDATE SKIP LOCKED and a lease. A job whose lease expired is claimed again,
which is the redelivery behaviour being compared with Celery's acks_late and visibility timeout.
"""

import os
import sys
import time
from pathlib import Path

import psycopg

DSN = os.environ["WP008_PG_DSN"]
LEASE = os.environ.get("WP008_PG_LEASE", "10")
MARKER_DIR = Path(os.environ["WP008_MARKER_DIR"])

CLAIM = f"""
UPDATE wp008_jobs SET state = 'running', attempts = attempts + 1,
       lease_until = now() + interval '{LEASE} seconds'
 WHERE id = (
   SELECT id FROM wp008_jobs
    WHERE state = 'queued' OR (state = 'running' AND lease_until < now())
    ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id, job_id, kind, payload_seconds
"""


def _mark(name: str, line: str) -> None:
    with (MARKER_DIR / name).open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main() -> int:
    idle_limit = float(os.environ.get("WP008_PG_IDLE", "600"))
    idle_since = time.monotonic()
    with psycopg.connect(DSN, autocommit=True) as conn:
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
            row_id, job_id, kind, seconds = row
            _mark(f"{job_id}.attempts", f"start pid={os.getpid()} t={time.time():.3f}")
            if kind == "slow":
                time.sleep(float(seconds))
            with conn.cursor() as cur:
                cur.execute("UPDATE wp008_jobs SET state = 'done' WHERE id = %s", (row_id,))
            _mark(f"{job_id}.done", f"done pid={os.getpid()} t={time.time():.3f}")


if __name__ == "__main__":
    sys.exit(main())
