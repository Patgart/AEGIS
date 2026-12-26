# SPDX-License-Identifier: AGPL-3.0-only
"""Worker loop (WP-015 model): one claim per free slot, renewal before every step, fenced commit.

The loop runs the reconciler on an interval, so an expired lease is returned without any manual
call (F-146). It needs a connection factory and reopens the connection after a lost connection
(F-148, F-151). A handler receives its payload and a checkpoint; the checkpoint renews the lease
and is the stop check, so it must be called before each step of work. A handler must tolerate a
repeated start: after a lost lease the same job can run again on another worker (ADR-035).

Failure causes are kept apart (F-151). An exception raised by a handler, including a database
error inside the handler, fails only that job, with a closed code, and the loop keeps its
connection. A connection error on the runner's own statements propagates to the loop, which
reconnects. Only the exception class and the job id are logged, never the text.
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
ConnectionFactory = Callable[[], psycopg.Connection[Any]]
log = logging.getLogger("jobs.worker")


def _commit_code(exc: BaseException) -> str:
    """Closed code for a commit that failed (F-164).

    permanent: the result can never be stored (bad value, invalid text, row over the limit).
    retryable: a temporary server condition (timeout, cancellation, deadlock, full disk).
    """
    if isinstance(
        exc,
        (
            TypeError,
            ValueError,
            store.JobError,
            psycopg.DataError,
            psycopg.errors.ProgramLimitExceeded,
        ),
    ):
        return "permanent"
    return "retryable"


class PermanentError(Exception):
    """A handler failure that must not be retried. Its text is not stored (F-149)."""


@dataclass
class Outcome:
    status: str  # succeeded, queued, failed, cancelled, lease-lost, idle
    detail: dict[str, int] = field(default_factory=dict)


class Worker:
    def __init__(
        self,
        connect: ConnectionFactory,
        handlers: Mapping[str, Handler],
        *,
        lease_s: int = 10,
        max_running: int = 2,
        reconcile_every_s: float = 2.0,
        on_beat: Callable[[], None] | None = None,
    ) -> None:
        if not callable(connect):
            raise TypeError("Worker needs a connection factory, not a connection (F-151)")
        self._connect = connect
        self._conn: psycopg.Connection[Any] | None = None
        self._handlers = dict(handlers)
        self._lease_s = lease_s
        self._max_running = max_running
        self._reconcile_every_s = reconcile_every_s
        self._last_reconcile = 0.0
        self._on_beat = on_beat

    def beat(self) -> None:
        """Health hook (F-167): called on every pass and at every checkpoint."""
        if self._on_beat is not None:
            self._on_beat()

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

    def _connection_lost(self) -> bool:
        conn = self._conn
        return conn is None or conn.closed or conn.broken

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
            self.beat()

        try:
            checkpoint()
        except store.StoppedError:
            return self._safe_finish_cancelled(job)
        except store.LeaseLostError:
            return Outcome("lease-lost")

        try:
            result = handler(job.payload, checkpoint)
        except store.StoppedError:
            return self._safe_finish_cancelled(job)
        except store.LeaseLostError:
            return Outcome("lease-lost")
        except PermanentError:
            log.warning("job %s failed permanently (%s)", job.id, PermanentError.__name__)
            return self._safe_fail(job, "permanent", permanent=True)
        except Exception as exc:  # the handler's own failure, any class (F-151)
            log.warning("job %s handler raised %s", job.id, type(exc).__name__)
            return self._safe_fail(job, "retryable")

        try:
            store.commit(self.conn, job.id, job.token, result)
        except store.StoppedError:
            return self._safe_finish_cancelled(job)
        except store.LeaseLostError:
            return Outcome("lease-lost")
        except psycopg.OperationalError as exc:
            # Decided by the connection, not the class (F-162). A lost connection reconnects.
            if self._connection_lost():
                raise
            code = _commit_code(exc)
            log.warning("job %s result not stored (%s, %s)", job.id, type(exc).__name__, code)
            return self._safe_fail(job, code, permanent=code == "permanent")
        except Exception as exc:  # an unstorable result (F-161): this job only
            code = _commit_code(exc)
            log.warning("job %s result not stored (%s, %s)", job.id, type(exc).__name__, code)
            return self._safe_fail(job, code, permanent=code == "permanent")
        return Outcome("succeeded")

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

    def run(
        self,
        stop: threading.Event,
        *,
        idle_s: float = 0.2,
        on_pass: Callable[[], None] | None = None,
    ) -> int:
        """Loop until stop is set. One pass: reconcile when due, the optional pass step (the
        scheduler, F-166), then one claim. The job in hand finishes or stops at its next check."""
        processed = 0
        while not stop.is_set():
            try:
                self.beat()
                if time.monotonic() - self._last_reconcile >= self._reconcile_every_s:
                    self.reconcile_once()
                if on_pass is not None:
                    on_pass()
                outcome = self.run_once()
            except psycopg.OperationalError:
                log.warning("runner connection lost; reconnecting")
                self._drop_connection()
                stop.wait(0.5)
                continue
            if outcome.status == "idle":
                stop.wait(idle_s)
            else:
                processed += 1
        return processed

    def serve(
        self,
        stop: threading.Event,
        *,
        idle_s: float = 0.2,
        on_pass: Callable[[], None] | None = None,
    ) -> int:
        """Entry-point loop (F-163). An unexpected error logs its class only and exits with 1, so
        the supervisor restarts the process; no text of the error reaches the log."""
        try:
            return self.run(stop, idle_s=idle_s, on_pass=on_pass)
        except Exception as exc:
            log.error("worker loop stopped by an unexpected %s; exiting", type(exc).__name__)
            self._drop_connection()
            raise SystemExit(1) from None
