# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL reference of job cancellation with idempotency keys (F-027). Test-only.

This is the database half of ``reference_models.CancelService``, written as plain SQL
over psycopg so the contract's contention rules are exercised by a real PostgreSQL
server with real concurrent transactions. It is not the jobs runtime (WP-003 product
integration is gated); the runtime must reproduce what these tests show.

One request is one READ COMMITTED transaction:

1. authorisation reads (permission, visibility): plain reads, which never wait;
2. take the key lock: ``pg_try_advisory_xact_lock(KEY_LOCK_CLASS, hashtext(principal,
   key))``, which never blocks. Every request with a key takes it before it touches the
   key record, so holding it means no other open request has that key;
3. reserve the key: ``INSERT ... ON CONFLICT DO UPDATE ... WHERE expired``. A committed,
   unexpired record is the replay or the 422; otherwise this request owns the key;
4. lock the job row with ``SELECT ... FOR UPDATE SKIP LOCKED``, which never blocks, and
   apply the transition;
5. store the 202 and ``completed_at`` in the key record, then COMMIT.

Contention bound (F-027, revision 5): steps 2 and 4 are non-blocking attempts, repeated
with short sleeps until one deadline, ``CONTENTION_BOUND_SECONDS`` after the request
started. So the bound holds in total, across both steps and any number of successive
holders, and the server never queues the request behind a lock. At least one attempt is
made at each step, even when the deadline has passed. Only a failed attempt at the
deadline is a retryable 409; every other error (including the safety ``lock_timeout``
below, which a correct transaction never reaches) is an internal error. Lock order is
always key lock, then job row, so two requests cannot deadlock.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import psycopg
from psycopg import sql

CONTENTION_BOUND_SECONDS = 2.0
RETRY_AFTER_SECONDS = 1
# Polling between non-blocking attempts: 10 ms, doubling up to 50 ms.
POLL_FIRST_SECONDS = 0.01
POLL_MAX_SECONDS = 0.05
# Advisory lock class (first key of the two-int form) reserved for idempotency keys.
KEY_LOCK_CLASS = 0x4145_4B01
# Safety net only: no statement of a correct transaction waits for a lock. A statement
# that does is a defect and fails as an internal error, never as a 409.
SAFETY_LOCK_TIMEOUT_MS = 5000
KEY_LOCK_SQL = "SELECT pg_try_advisory_xact_lock(%s, hashtext(%s || chr(31) || %s))"

SCHEMA_SQL = """
CREATE TABLE principal (
    id text PRIMARY KEY,
    can_cancel boolean NOT NULL
);
CREATE TABLE job (
    id uuid PRIMARY KEY,
    status text NOT NULL
);
CREATE TABLE job_visibility (
    job_id uuid NOT NULL REFERENCES job,
    principal_id text NOT NULL REFERENCES principal,
    PRIMARY KEY (job_id, principal_id)
);
CREATE TABLE job_transition (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES job,
    from_status text NOT NULL,
    to_status text NOT NULL,
    principal_id text NOT NULL REFERENCES principal,
    idempotency_key text
);
-- Reserved (response NULL) only inside the open transaction of the request that inserted
-- it; every committed row carries the stored 202 and its completion time.
CREATE TABLE idempotency_record (
    principal_id text NOT NULL REFERENCES principal,
    key text NOT NULL,
    operation text NOT NULL,
    target_id uuid NOT NULL,
    response jsonb,
    completed_at timestamptz,
    PRIMARY KEY (principal_id, key)
);
"""

RESERVE_SQL = """
INSERT INTO idempotency_record AS r (principal_id, key, operation, target_id)
VALUES (%(principal)s, %(key)s, 'cancelJob', %(job)s)
ON CONFLICT (principal_id, key) DO UPDATE
    SET operation = EXCLUDED.operation, target_id = EXCLUDED.target_id,
        response = NULL, completed_at = NULL
    WHERE r.completed_at < clock_timestamp() - interval '24 hours'
RETURNING true
"""


@dataclass
class Response:
    status: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def code(self) -> str | None:
        code = self.body.get("code")
        return str(code) if code is not None else None

    @property
    def replayed(self) -> bool:
        return self.headers.get("Idempotent-Replayed") == "true"

    @property
    def retry_after(self) -> int | None:
        value = self.headers.get("Retry-After")
        return int(value) if value is not None else None

    def normalised(self) -> tuple[int, str, str]:
        """The response without its per-request identifier, for equivalence checks."""
        rid = self.headers.get("X-Request-ID", "")
        body = {k: v for k, v in self.body.items() if k != "request_id"}
        headers = {k: v for k, v in self.headers.items() if k != "X-Request-ID"}
        assert self.body.get("request_id", rid) == rid
        return self.status, json.dumps(body, sort_keys=True), json.dumps(headers, sort_keys=True)


TITLES = {
    "unauthenticated": "Authentication required",
    "csrf-failed": "CSRF check failed",
    "permission-denied": "Permission denied",
    "not-found": "Not found",
    "job-finished": "The job has already finished",
    "job-not-cancellable": "The job cannot be cancelled in its current state",
    "idempotency-key-in-use": "A request with this key is still in progress",
    "job-busy": "Another request for this job is still in progress",
    "idempotency-key-reused": "The key was used for a different request",
}


def problem(status: int, code: str, request_id: str) -> Response:
    headers = {"X-Request-ID": request_id, "Content-Type": "application/problem+json"}
    if code in ("idempotency-key-in-use", "job-busy"):
        headers["Retry-After"] = str(RETRY_AFTER_SECONDS)
    if status == 401:
        headers["WWW-Authenticate"] = 'AEGIS-Session realm="aegis"'
    body = {
        "type": f"urn:aegis:problem:{code}",
        "title": TITLES[code],
        "status": status,
        "code": code,
        "request_id": request_id,
    }
    return Response(status, body, headers)


def reference(job_id: str, status: str) -> dict[str, Any]:
    return {
        "id": job_id,
        "status": status,
        "is_terminal": status in ("succeeded", "failed", "cancelled"),
        "href": f"/api/v1/jobs/{job_id}",
    }


class _BoundReachedError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _JobGoneError(Exception):
    pass


# Called with the open transaction after the transition and before the 202 is stored and
# committed (where real work would run); returning False rolls back.
BeforeCommit = Callable[[psycopg.Connection[Any]], bool]


# Test hook (F-075): called with the request's deadline before every non-blocking attempt
# after the first. A test that hands a lock from one transaction to another closes it for
# the instant of the hand-off; it may only delay an attempt (as the scheduler can), never
# past the deadline, so the contention rules are unchanged.
AttemptGate = Callable[[float], None]


class PgCancelService:
    def __init__(self, dsn: str, schema: str, bound: float = CONTENTION_BOUND_SECONDS) -> None:
        self.dsn = dsn
        self.schema = schema
        self.bound = bound
        self.attempt_gate: AttemptGate | None = None

    def connect(self) -> psycopg.Connection[Any]:
        conn = psycopg.connect(self.dsn, autocommit=False)
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        conn.commit()
        return conn

    def cancel(
        self,
        principal: str | None,
        job_id: str,
        *,
        key: str | None = None,
        csrf_ok: bool = True,
        before_commit: BeforeCommit | None = None,
        on_connect: Callable[[int], None] | None = None,
        on_wait: Callable[[str], None] | None = None,
    ) -> Response:
        request_id = str(uuid.uuid4())
        if principal is None:
            return problem(401, "unauthenticated", request_id)
        if not csrf_ok:
            return problem(403, "csrf-failed", request_id)
        with self.connect() as conn:
            if on_connect is not None:
                on_connect(conn.info.backend_pid)
            try:
                return self._transaction(
                    conn, principal, job_id, key, request_id, before_commit, on_wait
                )
            except _BoundReachedError as bound:
                conn.rollback()
                return problem(409, bound.code, request_id)

    def _until(
        self,
        deadline: float,
        attempt: Callable[[], bool],
        on_wait: Callable[[], None] | None = None,
    ) -> bool:
        """Repeat a non-blocking attempt until it succeeds or the deadline passes."""
        delay = POLL_FIRST_SECONDS
        first = True
        while True:
            if not first and self.attempt_gate is not None:
                self.attempt_gate(deadline)
            if attempt():
                return True
            if first and on_wait is not None:
                on_wait()  # observability hook for tests: this request is now waiting
            first = False
            now = time.monotonic()
            if now >= deadline:
                return False
            time.sleep(min(delay, deadline - now))
            delay = min(delay * 2, POLL_MAX_SECONDS)

    def _transaction(
        self,
        conn: psycopg.Connection[Any],
        principal: str,
        job_id: str,
        key: str | None,
        request_id: str,
        before_commit: BeforeCommit | None,
        on_wait: Callable[[str], None] | None = None,
    ) -> Response:
        def waiting(phase: str) -> Callable[[], None] | None:
            return None if on_wait is None else lambda: on_wait(phase)

        deadline = time.monotonic() + self.bound
        conn.execute(sql.SQL("SET LOCAL lock_timeout = {}").format(SAFETY_LOCK_TIMEOUT_MS))
        # 1. Current authorisation, before any key record is read or written (F-025).
        row = conn.execute("SELECT can_cancel FROM principal WHERE id = %s", (principal,))
        allowed = row.fetchone()
        if allowed is None or not allowed[0]:
            conn.rollback()
            return problem(403, "permission-denied", request_id)
        visible = conn.execute(
            "SELECT 1 FROM job_visibility WHERE job_id = %s AND principal_id = %s",
            (job_id, principal),
        ).fetchone()
        if visible is None:
            conn.rollback()
            return problem(404, "not-found", request_id)
        # 2. Key lock (non-blocking attempts until the deadline), then 3. reserve the key.
        if key is not None:

            def key_lock() -> bool:
                row = conn.execute(KEY_LOCK_SQL, (KEY_LOCK_CLASS, principal, key)).fetchone()
                return bool(row and row[0])

            if not self._until(deadline, key_lock, waiting("key")):
                raise _BoundReachedError("idempotency-key-in-use")
            args = {"principal": principal, "key": key, "job": job_id}
            reserved = conn.execute(RESERVE_SQL, args).fetchone()
            if reserved is None:
                # The conflicting row is committed, unexpired and now locked by us.
                existing = conn.execute(
                    "SELECT operation, target_id::text, response FROM idempotency_record"
                    " WHERE principal_id = %(principal)s AND key = %(key)s",
                    args,
                ).fetchone()
                conn.rollback()
                assert existing is not None and existing[2] is not None
                op, target, stored = existing
                if (op, target) != ("cancelJob", job_id):
                    return problem(422, "idempotency-key-reused", request_id)
                return Response(
                    202,
                    stored,
                    {
                        "Idempotent-Replayed": "true",
                        "Location": stored["href"],
                        "X-Request-ID": request_id,
                    },
                )
        # 4. Lock the job row (non-blocking attempts until the same deadline).
        locked: list[str] = []

        def job_lock() -> bool:
            row = conn.execute(
                "SELECT status FROM job WHERE id = %s FOR UPDATE SKIP LOCKED", (job_id,)
            ).fetchone()
            if row is not None:
                locked.append(str(row[0]))
                return True
            exists = conn.execute("SELECT 1 FROM job WHERE id = %s", (job_id,)).fetchone()
            if exists is None:
                raise _JobGoneError
            return False

        try:
            if not self._until(deadline, job_lock, waiting("job")):
                raise _BoundReachedError("job-busy")
        except _JobGoneError:
            conn.rollback()
            return problem(404, "not-found", request_id)
        current = locked[0]
        if current in ("succeeded", "failed"):
            conn.rollback()  # not stored: the reservation disappears with the rollback
            return problem(409, "job-finished", request_id)
        new = {"queued": "cancelled", "running": "cancelling"}.get(current)
        if new is None and current not in ("cancelling", "cancelled"):
            conn.rollback()
            return problem(409, "job-not-cancellable", request_id)
        if new is not None:
            conn.execute("UPDATE job SET status = %s WHERE id = %s", (new, job_id))
            conn.execute(
                "INSERT INTO job_transition (job_id, from_status, to_status, principal_id,"
                " idempotency_key) VALUES (%s, %s, %s, %s, %s)",
                (job_id, current, new, principal, key),
            )
        body = reference(job_id, new or current)
        if before_commit is not None and not before_commit(conn):
            conn.rollback()
            raise ConnectionAbortedError("request interrupted before commit")
        # 5. Store the 202 with its completion time as the last statement, then commit.
        if key is not None:
            conn.execute(
                "UPDATE idempotency_record SET response = %s, completed_at = clock_timestamp()"
                " WHERE principal_id = %s AND key = %s",
                (json.dumps(body), principal, key),
            )
        conn.commit()
        return Response(202, body, {"Location": body["href"], "X-Request-ID": request_id})


def create_schema(admin: psycopg.Connection[Any], schema: str) -> None:
    admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    admin.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    admin.execute(SCHEMA_SQL)
    admin.execute("RESET search_path")
