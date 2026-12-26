# SPDX-License-Identifier: AGPL-3.0-only
"""Entry point of the aegis-worker service (PO-044, PO-046): one process, one loop.

The loop is `Worker.serve`: reconcile on its interval, the scheduler pass as a step before each
claim (F-166), one claim per free slot, and the health file on every pass and checkpoint (F-167).
A lost connection is replaced, not fatal: the scheduler step reopens its own connections, and the
worker reopens its connection (F-167, F-151). An unexpected error exits with status 1 (F-163).

A stop signal (SIGTERM or SIGINT) ends the loop after the job in hand finishes or stops at its
next checkpoint. The grace period bounds that wait: if the loop has not ended by then, the process
exits with status 2.

Environment: AEGIS_JOBS_DSN names the database for the `aegis_app` role.
Handlers come from `--handlers module:attribute`, a mapping of kind to handler, set by the product.
The start-up check is a Python callable passed by the product's management command (PO-059), since
it needs configured Django; the standalone entry point runs without one.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import psycopg

from jobs import scheduler
from jobs.worker import Handler, Worker

log = logging.getLogger("jobs.run")
EXIT_GRACE_EXCEEDED = 2
APP_NAME = "aegis-worker"


class _SchedulerStep:
    """The scheduler pass, with its own connections, replaced after a lost connection (F-167)."""

    def __init__(self, dsn: str, queue_bound: int) -> None:
        self._dsn = dsn
        self._queue_bound = queue_bound
        self._lock: psycopg.Connection[Any] | None = None
        self._work: psycopg.Connection[Any] | None = None

    def _open(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self._dsn, autocommit=True)

    def __call__(self) -> None:
        try:
            if self._lock is None or self._lock.closed:
                self._lock = self._open()
            if self._work is None or self._work.closed:
                self._work = self._open()
            scheduler.tick(self._lock, self._work, queue_bound=self._queue_bound)
        except psycopg.OperationalError:
            log.warning("scheduler connection lost; reopening")
            self.close()

    def close(self) -> None:
        for conn in (self._lock, self._work):
            if conn is not None:
                with contextlib.suppress(psycopg.Error):
                    conn.close()
        self._lock = None
        self._work = None


def _health_writer(path: Path | None) -> Callable[[], None] | None:
    if path is None:
        return None

    def beat() -> None:
        path.write_text(str(time.time()))

    return beat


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
    """Run the worker loop with the scheduler step until stop is set. Returns processed jobs."""
    worker_dsn = f"{dsn} application_name={APP_NAME}"

    def connect() -> psycopg.Connection[Any]:
        return psycopg.connect(worker_dsn, autocommit=True)

    step = _SchedulerStep(dsn, queue_bound)
    worker = Worker(
        connect,
        handlers,
        lease_s=lease_s,
        max_running=max_running,
        on_beat=_health_writer(health_file),
    )
    try:
        return worker.serve(stop, idle_s=idle_s, on_pass=step)
    finally:
        step.close()


def _load_handlers(spec: str | None) -> dict[str, Handler]:
    if not spec:
        return {}  # the isolated runner registers none; the product passes its mapping
    module_name, _, attribute = spec.partition(":")
    handlers = getattr(importlib.import_module(module_name), attribute)
    return dict(handlers)


def main(
    argv: Sequence[str] | None = None,
    *,
    startup_check: Callable[[], list[str]] | None = None,
) -> int:
    """Run the entry point. The product's management command passes its start-up check (PO-059):
    the same rules as the web service (ADR-033), evaluated in configured Django."""
    parser = argparse.ArgumentParser(prog="python -m jobs.run")
    parser.add_argument("--grace", type=float, default=30.0, help="seconds to finish after a stop")
    parser.add_argument("--health-file", type=Path, default=None)
    parser.add_argument("--handlers", default=None, help="module:attribute of the kind mapping")
    parser.add_argument("--lease", type=int, default=30)
    parser.add_argument("--queue-bound", type=int, default=1000)
    args = parser.parse_args(argv)
    dsn = os.environ.get("AEGIS_JOBS_DSN")
    if not dsn:
        log.error("AEGIS_JOBS_DSN is not set")
        return 1
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if startup_check is not None:
        reasons = startup_check()
        if reasons:
            log.error("refusing to run: %s", "; ".join(reasons))
            return 1
    if args.health_file is not None:  # an empty /tmp must not stop the first write (F-174)
        args.health_file.parent.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def request_stop(signum: int, _frame: object) -> None:
        log.info("stop requested by signal %s; grace %.0f s", signum, args.grace)
        stop.set()
        watchdog = threading.Timer(args.grace, lambda: os._exit(EXIT_GRACE_EXCEEDED))
        watchdog.daemon = True
        watchdog.start()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    loop(
        dsn,
        _load_handlers(args.handlers),
        stop=stop,
        health_file=args.health_file,
        queue_bound=args.queue_bound,
        lease_s=args.lease,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
