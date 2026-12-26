# SPDX-License-Identifier: AGPL-3.0-only
"""Worker loop (WP-015 model): one claim per free slot, renewal before every step, fenced commit.

A handler receives its payload and a checkpoint callable. The checkpoint renews the lease and is
the stop check, so it must be called before each step of work. A handler must tolerate a repeated
start: after a lost lease the same job can run again on another worker (ADR-035).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import psycopg

from jobs import store

Handler = Callable[[Mapping[str, Any], Callable[[], None]], Mapping[str, Any]]


class PermanentError(Exception):
    """A handler failure that must not be retried."""


@dataclass
class Outcome:
    status: str  # succeeded, queued, failed, cancelled, lease-lost, idle


class Worker:
    def __init__(
        self,
        conn: psycopg.Connection[Any],
        handlers: Mapping[str, Handler],
        *,
        lease_s: int = 10,
        max_running: int = 2,
    ) -> None:
        self._conn = conn
        self._handlers = dict(handlers)
        self._lease_s = lease_s
        self._max_running = max_running

    def run_once(self) -> Outcome:
        job = store.claim(self._conn, lease_s=self._lease_s, max_running=self._max_running)
        if job is None:
            return Outcome("idle")
        handler = self._handlers.get(job.kind)
        if handler is None:
            status = store.fail(self._conn, job.id, job.token, "unknown-kind", permanent=True)
            return Outcome(status)

        def checkpoint() -> None:
            store.renew(self._conn, job.id, job.token, lease_s=self._lease_s)

        try:
            checkpoint()
            result = handler(job.payload, checkpoint)
            store.commit(self._conn, job.id, job.token, result)
            return Outcome("succeeded")
        except store.StoppedError:
            store.finish_cancelled(self._conn, job.id, job.token)
            return Outcome("cancelled")
        except store.LeaseLostError:
            return Outcome("lease-lost")
        except PermanentError as exc:
            status = store.fail(self._conn, job.id, job.token, str(exc), permanent=True)
            return Outcome(status)
        except Exception as exc:
            try:
                status = store.fail(self._conn, job.id, job.token, type(exc).__name__)
            except store.LeaseLostError:
                return Outcome("lease-lost")
            return Outcome(status)

    def run(self, stop: threading.Event, *, idle_s: float = 0.2) -> int:
        """Loop until stop is set. The job in hand finishes or stops at its next check first."""
        processed = 0
        while not stop.is_set():
            outcome = self.run_once()
            if outcome.status == "idle":
                stop.wait(idle_s)
            else:
                processed += 1
        return processed
