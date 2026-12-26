# SPDX-License-Identifier: AGPL-3.0-only
"""Worker loop (WP-015 model): one claim per free slot, renewal before every step, fenced commit.

The loop runs the reconciler on an interval, so an expired lease is returned without any manual
call (F-146). It reconnects after a lost database connection and survives handler failures and
refused commits (F-148). A handler receives its payload and a checkpoint; the checkpoint renews
the lease and is the stop check, so it must be called before each step of work. A handler must
tolerate a repeated start: after a lost lease the same job can run again on another worker
(ADR-035). Errors are stored as closed codes only (F-149).
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import psycopg

from jobs import store

Handler = Callable[[Mapping[str, Any], Callable[[], None]], Mapping[str, Any]]
log = logging.getLogger("jobs.worker")


class PermanentError(Exception):
    """A handler failure that must not be retried. Its text is not stored (F-149)."""


@dataclass
class Outcome:
    status: str  # succeeded, queued, failed, cancelled, lease-lost, idle, reconnecting
    detail: dict[str, int] = field(default_factory=dict)


class Worker:
    def __init__(
        self,
        connect: psycopg.Connection[Any] | Callable[[], psycopg.Connection[Any]],
        handlers: Mapping[str, Handler],
        *,
        lease_s: int = 10,
        max_running: int = 2,
        reconcile_every_s: float = 2.0,
    ) -> None:
        if isinstance(connect, psycopg.Connection):
            held = connect
            self._connect: Callable[[], psycopg.Connection[Any]] = lambda: held
        else:
            self._connect = connect
        self._conn: psycopg.Connection[Any] | None = None
        self._handlers = dict(handlers)
        self._lease_s = lease_s
        self._max_running = max_running
        self._reconcile_every_s = reconcile_every_s
        self._last_reconcile = 0.0

    @property
    def conn(self) -> psycopg.Connection[Any]:
        if self._conn is None or self._conn.closed:
            self._conn = self._connect()
        return self._conn

    def _drop_connection(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(psycopg.Error):
                self._conn.close()
        self._conn = None

    def reconcile_once(self) -> dict[str, int]:
        self._last_reconcile = time.monotonic()
        return store.reconcile(self.conn)

    def run_once(self) -> Outcome:
        job = store.claim(self.conn, lease_s=self._lease_s, max_running=self._max_running)
        if job is None:
            return Outcome("idle")
        handler = self._handlers.get(job.kind)
        if handler is None:
            return self._safe_fail(job, "unknown-kind", permanent=True)

        def checkpoint() -> None:
            store.renew(self.conn, job.id, job.token, lease_s=self._lease_s)

        try:
            checkpoint()
            result = handler(job.payload, checkpoint)
            store.commit(self.conn, job.id, job.token, result)
            return Outcome("succeeded")
        except store.StoppedError:
            return self._safe_finish_cancelled(job)
        except store.LeaseLostError:
            return Outcome("lease-lost")
        except PermanentError:
            return self._safe_fail(job, "permanent", permanent=True)
        except psycopg.OperationalError:
            raise
        except Exception:
            return self._safe_fail(job, "retryable")

    def _safe_fail(self, job: store.Claim, code: str, *, permanent: bool = False) -> Outcome:
        try:
            status = store.fail(self.conn, job.id, job.token, code, permanent=permanent)
        except store.LeaseLostError:
            return Outcome("lease-lost")
        return Outcome(status)

    def _safe_finish_cancelled(self, job: store.Claim) -> Outcome:
        try:
            store.finish_cancelled(self.conn, job.id, job.token)
        except store.LeaseLostError:
            return Outcome("lease-lost")
        return Outcome("cancelled")

    def run(self, stop: threading.Event, *, idle_s: float = 0.2) -> int:
        """Loop until stop is set. The job in hand finishes or stops at its next check first."""
        processed = 0
        while not stop.is_set():
            try:
                if time.monotonic() - self._last_reconcile >= self._reconcile_every_s:
                    self.reconcile_once()
                outcome = self.run_once()
            except psycopg.OperationalError:
                log.warning("database connection lost; reconnecting")
                self._drop_connection()
                stop.wait(0.5)
                continue
            if outcome.status == "idle":
                stop.wait(idle_s)
            else:
                processed += 1
        return processed
