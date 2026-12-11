"""Leased report worker and pending-bytes sweeper (WP-008-03, docs/api/REPORTS.md "Worker").

Run with the runtime role, one or more processes::

    python -m app.reports.worker          # serve until SIGTERM
    python -m app.reports.worker --once   # sweep, process until idle, exit

A **claim** (``report_job_claim``, its own short transaction) leases one job: queued
and due, or running with an expired lease, and with its pending bytes present. The
claim increments the job's attempt, which is the fencing token for this lease.

**Processing** runs in one transaction with the intake's tenant context and
``statement_timeout`` equal to the lease. It first locks the job row and checks that
this worker still owns it (state ``running``, same worker and attempt), then calls
:func:`app.reports.processing.process_intake`. The row lock is held until commit, so
claims (``FOR UPDATE SKIP LOCKED``) cannot take the job while it is processed, even
past its lease; a worker that loses its lease before locking finds another attempt
number and does nothing. Effect, byte deletion, final state and job completion commit
together, so a crash at any point leaves either everything or nothing.

**Retries:** an exception rolls processing back; the job returns to ``queued`` after
``retry_seconds x 2^(attempt-1)`` with ``last_error_code``. A worker that dies keeps
nothing locked, and its job is reclaimed when the lease expires. A claim whose attempt
exceeds ``max_attempts`` (for example input that crashes workers) is not processed:
the intake is quarantined with ``retries_exhausted`` and its bytes are deleted.

The **sweeper** deletes pending bytes older than the pending cap (proposed 24 h):
the intake becomes ``expired_unprocessed``, with audit event ``report.expired``.
Intakes being processed are skipped (``SKIP LOCKED``) and finish normally.
"""

from __future__ import annotations

import argparse
import logging
import os
import platform
import signal
import sys
import threading
import time
import uuid
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.database import create_db_engine
from app.core.logging import configure_logging
from app.identity.service import set_tenant_context
from app.reports.processing import Outcome, finish, process_intake
from app.reports.schemas import ReportState

logger = logging.getLogger("aegis.reports.worker")

SWEEP_BATCH = 100


@dataclass(frozen=True)
class Claim:
    intake_id: uuid.UUID
    tenant_id: uuid.UUID
    attempt: int


def default_name() -> str:
    return f"{platform.node()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def _error_code(exc: BaseException) -> str:
    orig = exc.orig if isinstance(exc, DBAPIError) else exc
    return type(orig).__name__[:64]


class Worker:
    def __init__(self, engine: Engine, settings: Settings, name: str | None = None) -> None:
        self.engine = engine
        self.settings = settings
        self.name = name or default_name()

    # -- claim and ownership -------------------------------------------------------

    def claim(self) -> Claim | None:
        with self.engine.connect() as conn, conn.begin():
            row = conn.execute(
                text("SELECT * FROM report_job_claim(:w, :lease)"),
                {"w": self.name, "lease": self.settings.report_worker_lease_seconds},
            ).one_or_none()
        if row is None:
            return None
        return Claim(row.claimed_intake, row.claimed_tenant, row.attempt)

    def _owns(self, conn: Connection, claim: Claim) -> bool:
        """Lock the job row if this worker still holds the claimed lease attempt."""
        owned = conn.execute(
            text(
                "SELECT 1 FROM report_jobs WHERE intake_id = :id AND state = 'running' "
                "AND worker = :w AND attempts = :a FOR UPDATE"
            ),
            {"id": claim.intake_id, "w": self.name, "a": claim.attempt},
        ).first()
        if owned is None:
            logger.warning("report_lease_lost", extra={"fields": {"attempt": claim.attempt}})
        return owned is not None

    def _begin(self, conn: Connection, claim: Claim) -> None:
        conn.execute(
            text("SELECT set_config('statement_timeout', :v, true)"),
            {"v": f"{self.settings.report_worker_lease_seconds}s"},
        )
        set_tenant_context(conn, claim.tenant_id)

    # -- one job ---------------------------------------------------------------------

    def run_once(self) -> bool:
        """Claim and handle one job; False when nothing was claimable."""
        claim = self.claim()
        if claim is None:
            return False
        if claim.attempt > self.settings.report_worker_max_attempts:
            self._exhaust(claim)
            return True
        try:
            with self.engine.connect() as conn, conn.begin():
                self._begin(conn, claim)
                if not self._owns(conn, claim):
                    return True
                if process_intake(conn, self.settings, claim.intake_id) is None:
                    # Not pending any more (for example expired): just complete the job.
                    conn.execute(
                        text(
                            "UPDATE report_jobs SET state = 'done', lease_until = NULL "
                            "WHERE intake_id = :id"
                        ),
                        {"id": claim.intake_id},
                    )
        except Exception as exc:  # noqa: BLE001 - any failure is retried or quarantined
            self._failed(claim, exc)
        return True

    def _exhaust(self, claim: Claim) -> None:
        with self.engine.connect() as conn, conn.begin():
            self._begin(conn, claim)
            if not self._owns(conn, claim):
                return
            pending = conn.execute(
                text(
                    "SELECT 1 FROM report_intakes WHERE id = :id AND state = 'pending' FOR UPDATE"
                ),
                {"id": claim.intake_id},
            ).first()
            if pending is None:
                conn.execute(
                    text(
                        "UPDATE report_jobs SET state = 'done', lease_until = NULL "
                        "WHERE intake_id = :id"
                    ),
                    {"id": claim.intake_id},
                )
                return
            finish(
                conn,
                claim.tenant_id,
                claim.intake_id,
                Outcome(ReportState.QUARANTINED, "retries_exhausted"),
            )

    def _failed(self, claim: Claim, exc: BaseException) -> None:
        code = _error_code(exc)
        logger.error(
            "report_processing_failed",
            extra={"fields": {"attempt": claim.attempt, "error": code}},
        )
        if claim.attempt >= self.settings.report_worker_max_attempts:
            self._exhaust(claim)
            return
        delay = self.settings.report_worker_retry_seconds * 2 ** (claim.attempt - 1)
        with self.engine.connect() as conn, conn.begin():
            set_tenant_context(conn, claim.tenant_id)
            conn.execute(
                text(
                    "UPDATE report_jobs SET state = 'queued', lease_until = NULL, worker = NULL, "
                    "available_at = clock_timestamp() + make_interval(secs => :d), "
                    "last_error_code = :e "
                    "WHERE intake_id = :id AND state = 'running' AND worker = :w "
                    "AND attempts = :a"
                ),
                {"d": delay, "e": code, "id": claim.intake_id, "w": self.name, "a": claim.attempt},
            )

    # -- sweeper ---------------------------------------------------------------------

    def sweep(self) -> int:
        """Expire pending bytes older than the cap; returns the number expired."""
        cap = self.settings.report_pending_cap_seconds
        with self.engine.connect() as conn, conn.begin():
            due = conn.execute(
                text("SELECT * FROM report_expiry_due(:cap, :n)"), {"cap": cap, "n": SWEEP_BATCH}
            ).all()
        expired = 0
        for intake_id, tenant_id in due:
            with self.engine.connect() as conn, conn.begin():
                set_tenant_context(conn, tenant_id)
                # Same lock order as processing (job, then intake and payload), without
                # waiting: an intake being processed finishes normally.
                job = conn.execute(
                    text("SELECT 1 FROM report_jobs WHERE intake_id = :id FOR UPDATE SKIP LOCKED"),
                    {"id": intake_id},
                ).first()
                if job is None:
                    continue
                still_due = conn.execute(
                    text(
                        "SELECT 1 FROM report_intakes i "
                        "JOIN report_pending_payloads p ON p.intake_id = i.id "
                        "WHERE i.id = :id AND i.state = 'pending' "
                        "AND p.stored_at < clock_timestamp() - make_interval(secs => :cap) "
                        "FOR UPDATE OF i, p SKIP LOCKED"
                    ),
                    {"id": intake_id, "cap": cap},
                ).first()
                if still_due is None:
                    continue
                finish(
                    conn,
                    tenant_id,
                    intake_id,
                    Outcome(ReportState.EXPIRED_UNPROCESSED),
                    action="report.expired",
                )
                expired += 1
        return expired

    # -- loop ------------------------------------------------------------------------

    def drain(self) -> int:
        """Sweep once, then handle jobs until none is claimable; returns jobs handled."""
        self.sweep()
        handled = 0
        while self.run_once():
            handled += 1
        return handled

    def serve(self, stop: threading.Event) -> None:
        poll = self.settings.report_worker_poll_seconds
        next_sweep = 0.0
        failures = 0
        logger.info("report_worker_started")
        while not stop.is_set():
            try:
                if time.monotonic() >= next_sweep:
                    self.sweep()
                    next_sweep = time.monotonic() + self.settings.report_sweep_interval_seconds
                handled = self.run_once()
                failures = 0
            except Exception as exc:  # noqa: BLE001 - database unavailable and similar: back off
                failures += 1
                logger.error("report_worker_error", extra={"fields": {"error": _error_code(exc)}})
                stop.wait(min(60.0, poll * 2 ** min(failures, 6)))
                continue
            if not handled:
                stop.wait(poll)
        logger.info("report_worker_stopped")


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.reports.worker")
    parser.add_argument(
        "--once", action="store_true", help="sweep, process until no job is claimable, exit"
    )
    args = parser.parse_args(argv)
    settings = settings or Settings()
    configure_logging(settings.log_level)
    if not settings.report_intake_enabled:
        print("error: report intake is disabled (AEGIS_REPORT_INTAKE_ENABLED)", file=sys.stderr)
        return 2
    engine = create_db_engine(settings)
    try:
        w = Worker(engine, settings)
        if args.once:
            print(f"handled {w.drain()} report job(s)")
            return 0
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        w.serve(stop)
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
