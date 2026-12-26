# SPDX-License-Identifier: AGPL-3.0-only
"""Entry point of the aegis-worker service (PO-044): one process runs the worker and the scheduler.

`python -m jobs.run` reads its database address from AEGIS_JOBS_DSN, which must name the
`aegis_app` role. A stop signal (SIGTERM or SIGINT) ends the loop after the job in hand finishes or
stops at its next checkpoint. A grace period bounds that wait: if the loop has not ended by then,
the process exits with status 2 so that the supervisor can see it. A health file is touched on
every pass, so the Compose healthcheck can read a stale timestamp as a stuck loop.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import psycopg

from jobs import scheduler
from jobs.worker import Handler, Worker

log = logging.getLogger("jobs.run")
EXIT_GRACE_EXCEEDED = 2


def loop(
    dsn: str,
    handlers: Mapping[str, Handler],
    *,
    stop: threading.Event,
    health_file: Path | None = None,
    queue_bound: int = 1000,
    lease_s: int = 30,
    max_running: int = 2,
    idle_s: float = 0.2,
) -> int:
    """Run the scheduler pass and the worker loop until stop is set. Returns processed jobs."""

    def connect() -> psycopg.Connection[Any]:
        return psycopg.connect(dsn, autocommit=True)

    lock_conn = connect()
    work = Worker(connect, handlers, lease_s=lease_s, max_running=max_running)
    processed = 0
    try:
        while not stop.is_set():
            scheduler.tick(lock_conn, work.conn, queue_bound=queue_bound)
            if health_file is not None:
                health_file.write_text(str(time.time()))
            outcome = work.run_once()
            if outcome.status == "idle":
                stop.wait(idle_s)
            else:
                processed += 1
    finally:
        lock_conn.close()
    return processed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobs.run")
    parser.add_argument("--grace", type=float, default=30.0, help="seconds to finish after a stop")
    parser.add_argument("--health-file", type=Path, default=None)
    args = parser.parse_args(argv)
    dsn = os.environ.get("AEGIS_JOBS_DSN")
    if not dsn:
        log.error("AEGIS_JOBS_DSN is not set")
        return 1
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    stop = threading.Event()

    def request_stop(signum: int, _frame: object) -> None:
        log.info("stop requested by signal %s; grace %.0f s", signum, args.grace)
        stop.set()
        watchdog = threading.Timer(args.grace, lambda: os._exit(EXIT_GRACE_EXCEEDED))
        watchdog.daemon = True
        watchdog.start()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    # The product registers its handlers here; the isolated runner registers none (PO-044).
    handlers: dict[str, Handler] = {}
    try:
        loop(dsn, handlers, stop=stop, health_file=args.health_file)
    except Exception as exc:  # the class only, never the text (F-163)
        log.error("worker stopped by an unexpected %s", type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
