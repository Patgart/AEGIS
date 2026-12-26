# SPDX-License-Identifier: AGPL-3.0-only
"""Child worker for the kill test (F-146): runs one slow job and is killed while it holds the lease.

Usage: python worker_child.py <schema> <marker-file>. Requires AEGIS_JOBS_TEST_DSN.
"""

import os
import sys
import time
from pathlib import Path

import psycopg

from jobs.worker import Worker


def _slow(_payload, check):  # type: ignore[no-untyped-def]
    Path(sys.argv[2]).write_text("started")
    while True:
        check()
        time.sleep(0.2)


def main() -> None:
    schema = sys.argv[1]
    conn = psycopg.connect(
        os.environ["AEGIS_JOBS_TEST_DSN"], autocommit=True, options=f"-c search_path={schema}"
    )
    Worker(lambda: conn, {"slow": _slow}, lease_s=2).run(
        __import__("threading").Event(), idle_s=0.05
    )


if __name__ == "__main__":
    main()
