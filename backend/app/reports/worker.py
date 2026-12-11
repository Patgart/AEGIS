"""Leased report worker and pending-bytes sweeper (WP-008-03, docs/api/REPORTS.md "Worker").

Run with the runtime role, one or more processes::

    python -m app.reports.worker          # serve until SIGTERM
    python -m app.reports.worker --once   # sweep, process until idle, exit

A **claim** (``report_job_claim``, its own short transaction) leases one job: queued
and due, or running with an expired lease, and with its pending bytes present. The
claim increments the job's attempt, which is the fencing token for this lease.

**Processing** runs in one transaction with the intake's tenant context, bounded by
the lease: ``statement_timeout`` and ``idle_in_transaction_session_timeout`` equal to
the lease, and on PostgreSQL 17+ ``transaction_timeout`` for the whole transaction.
It first locks the job row and checks that this worker still owns it (state
``running``, same worker and attempt), then calls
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

The **sweeper** runs in its own thread, so long processing does not delay it. It
deletes pending bytes older than the pending cap (proposed 24 h): the intake becomes
``expired_unprocessed``, with audit event ``report.expired``. Each batch locks due
jobs with ``SKIP LOCKED`` before its limit applies, so jobs being processed (which
finish normally) never hold back later due rows, and batches repeat until no due row
is left unlocked. After each sweep, ``report_pending_overdue`` gives the overdue
signal: log event ``report_pending_overdue`` (warning) with the count and the oldest
overdue age whenever bytes older than the cap remain.

The worker connects with its own database role (``AEGIS_DB_WORKER_ROLE``, WP-008-08),
the only role allowed to execute the cross-tenant functions.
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
from app.reports import role_guard
from app.reports.processing import Outcome, finish, process_intake
from app.reports.schemas import ReportState

logger = logging.getLogger("aegis.reports.worker")

SWEEP_BATCH = 100


@dataclass(frozen=True)
class SweepResult:
    expired: int
    overdue: int
    oldest_overdue_seconds: float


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
        self.sweep_batch = SWEEP_BATCH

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
        lease = f"{self.settings.report_worker_lease_seconds}s"
        conn.execute(
            text(
                "SELECT set_config('statement_timeout', :v, true), "
                "set_config('idle_in_transaction_session_timeout', :v, true)"
            ),
            {"v": lease},
        )
        conn.execute(
            text(
                "SELECT set_config('transaction_timeout', :v, true) "
                "WHERE current_setting('server_version_num')::int >= 170000"
            ),
            {"v": lease},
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

    def sweep(self) -> SweepResult:
        """Expire pending bytes older than the cap, batch by batch, then measure overdue."""
        cap = self.settings.report_pending_cap_seconds
        expired = 0
        while True:
            with self.engine.connect() as conn, conn.begin():
                # Locks the due jobs (skipping those being processed) until commit; the
                # processing lock order is the same (job, then intake). Pending bytes are
                # only inserted or deleted under the intake row lock.
                due = conn.execute(
                    text("SELECT * FROM report_expiry_lock(:cap, :n)"),
                    {"cap": cap, "n": self.sweep_batch},
                ).all()
                batch = 0
                for intake_id, tenant_id in due:
                    set_tenant_context(conn, tenant_id)
                    still_due = conn.execute(
                        text(
                            "SELECT 1 FROM report_intakes i "
                            "JOIN report_pending_payloads p ON p.intake_id = i.id "
                            "WHERE i.id = :id AND i.state = 'pending' "
                            "AND p.stored_at < clock_timestamp() - make_interval(secs => :cap) "
                            "FOR UPDATE OF i"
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
                    batch += 1
            expired += batch
            if len(due) < self.sweep_batch or batch == 0:
                break
        with self.engine.connect() as conn:
            overdue, oldest = conn.execute(
                text("SELECT * FROM report_pending_overdue(:cap)"), {"cap": cap}
            ).one()
        result = SweepResult(expired, int(overdue), float(oldest))
        fields = {
            "expired": result.expired,
            "overdue": result.overdue,
            "oldest_overdue_seconds": round(result.oldest_overdue_seconds, 1),
        }
        if result.overdue:
            logger.warning("report_pending_overdue", extra={"fields": fields})
        elif result.expired:
            logger.info("report_sweep", extra={"fields": fields})
        return result

    # -- loop ------------------------------------------------------------------------

    def drain(self) -> int:
        """Sweep once, then handle jobs until none is claimable; returns jobs handled."""
        self.sweep()
        handled = 0
        while self.run_once():
            handled += 1
        return handled

    def _sweep_loop(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.sweep()
            except Exception as exc:  # noqa: BLE001 - database unavailable and similar
                logger.error("report_sweep_error", extra={"fields": {"error": _error_code(exc)}})
            stop.wait(self.settings.report_sweep_interval_seconds)

    @staticmethod
    def heartbeat_max_age(settings: Settings) -> float:
        """Longest gap between two heartbeats of a live loop.

        A pass processes at most one job inside its lease, or waits out a back-off of at
        most 60 s; the margin covers claim, commit and scheduling delays.
        """
        return settings.report_worker_lease_seconds + 60 + 30

    def _heartbeat(self) -> None:
        path = self.settings.report_worker_heartbeat_file
        if path is None:
            return
        try:
            path.touch()  # updates the modification time of an existing file
        except OSError as exc:
            # Health then reports the worker unhealthy; processing itself continues.
            logger.error(
                "report_worker_heartbeat_error", extra={"fields": {"error": type(exc).__name__}}
            )

    def serve(self, stop: threading.Event) -> None:
        """Process jobs until ``stop``; the sweeper runs in its own thread meanwhile."""
        poll = self.settings.report_worker_poll_seconds
        sweeper = threading.Thread(
            target=self._sweep_loop, args=(stop,), name="report-sweeper", daemon=True
        )
        sweeper.start()
        failures = 0
        logger.info("report_worker_started")
        while not stop.is_set():
            self._heartbeat()
            try:
                handled = self.run_once()
                failures = 0
            except Exception as exc:  # noqa: BLE001 - database unavailable and similar: back off
                failures += 1
                logger.error("report_worker_error", extra={"fields": {"error": _error_code(exc)}})
                stop.wait(min(60.0, poll * 2 ** min(failures, 6)))
                continue
            if not handled:
                stop.wait(poll)
        sweeper.join(timeout=30)
        logger.info("report_worker_stopped")


def identity_problem(engine: Engine, settings: Settings) -> str | None:
    """WP-008-10: why this connection must not run the worker, or None.

    The worker must connect as the configured worker role, and that role must pass the
    same catalog check as migrations 0008 and 0009 (app.reports.role_guard), so roles
    changed by hand after the upgrade are caught at every start.
    """
    with engine.connect() as conn:
        user = conn.execute(text("SELECT current_user")).scalar_one()
        if user != settings.db_worker_role:
            return f'connected as "{user}", not the report worker role "{settings.db_worker_role}"'
        problems = role_guard.check(conn, settings)
    return "; ".join(problems) or None


def health(settings: Settings, now: float | None = None) -> int:
    """Container liveness: 0 when the heartbeat is fresh, 1 otherwise. No database access,
    so a database outage (which the loop survives with back-off) is not a dead worker."""
    path = settings.report_worker_heartbeat_file
    if path is None:
        print("unhealthy: AEGIS_REPORT_WORKER_HEARTBEAT_FILE is not set", file=sys.stderr)
        return 1
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except OSError:
        print("unhealthy: no heartbeat yet", file=sys.stderr)
        return 1
    if age > Worker.heartbeat_max_age(settings):
        print(f"unhealthy: last heartbeat {age:.0f} s ago", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.reports.worker")
    parser.add_argument(
        "--once", action="store_true", help="sweep, process until no job is claimable, exit"
    )
    parser.add_argument(
        "--health",
        action="store_true",
        help="exit 0 if the running worker's heartbeat file is fresh (container health check)",
    )
    args = parser.parse_args(argv)
    settings = settings or Settings()
    if args.health:
        return health(settings)
    configure_logging(settings.log_level)
    if not settings.report_intake_enabled:
        print("error: report intake is disabled (AEGIS_REPORT_INTAKE_ENABLED)", file=sys.stderr)
        return 2
    engine = create_db_engine(settings)
    try:
        problem = identity_problem(engine, settings)
        if problem:
            print(
                f"error: {problem}; refusing to start (docs/operations/RUNTIME.md)", file=sys.stderr
            )
            return 2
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
