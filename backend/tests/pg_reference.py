# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL reference of job cancellation with idempotency keys (F-027). Test-only.

This is the database half of ``reference_models.CancelService``, written as plain SQL
over psycopg so the contract's contention rules are exercised by a real PostgreSQL
server with real concurrent transactions. It is not the jobs runtime (WP-003 product
integration is gated); the runtime must reproduce what these tests show.

One request is one READ COMMITTED transaction:

1. authorisation reads (permission, visibility): plain reads, which never wait;
2. reserve the key: ``INSERT ... ON CONFLICT DO UPDATE ... WHERE expired``. PostgreSQL
   makes this wait while another open transaction holds an uncommitted row for the same
   (principal, key), then sees how that transaction ended;
3. lock the job row (``SELECT ... FOR UPDATE``) and apply the transition;
4. store the 202 and ``completed_at`` in the key record, then COMMIT.

Both waits share one contention budget, enforced with ``lock_timeout``. Lock order is
always key record, then job row, so two requests cannot deadlock.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import psycopg
from psycopg import errors, sql

CONTENTION_BOUND_SECONDS = 2.0
RETRY_AFTER_SECONDS = 1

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


# Called with the open transaction after the transition and before the 202 is stored and
# committed (where real work would run); returning False rolls back.
BeforeCommit = Callable[[psycopg.Connection[Any]], bool]


class PgCancelService:
    def __init__(self, dsn: str, schema: str, bound: float = CONTENTION_BOUND_SECONDS) -> None:
        self.dsn = dsn
        self.schema = schema
        self.bound = bound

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
                return self._transaction(conn, principal, job_id, key, request_id, before_commit)
            except _BoundReachedError as bound:
                conn.rollback()
                return problem(409, bound.code, request_id)

    def _set_lock_timeout(self, conn: psycopg.Connection[Any], started: float) -> None:
        remaining_ms = int((self.bound - (time.monotonic() - started)) * 1000)
        # lock_timeout = 0 would disable the limit, so the smallest value is 1 ms.
        conn.execute(sql.SQL("SET LOCAL lock_timeout = {}").format(max(1, remaining_ms)))

    def _transaction(
        self,
        conn: psycopg.Connection[Any],
        principal: str,
        job_id: str,
        key: str | None,
        request_id: str,
        before_commit: BeforeCommit | None,
    ) -> Response:
        started = time.monotonic()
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
        # 2. Reserve the key, waiting (within the bound) for an open request with it.
        if key is not None:
            self._set_lock_timeout(conn, started)
            args = {"principal": principal, "key": key, "job": job_id}
            try:
                reserved = conn.execute(RESERVE_SQL, args).fetchone()
            except errors.LockNotAvailable as exc:
                raise _BoundReachedError("idempotency-key-in-use") from exc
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
        # 3. Lock the job (same budget) and apply the transition.
        self._set_lock_timeout(conn, started)
        try:
            status_row = conn.execute(
                "SELECT status FROM job WHERE id = %s FOR UPDATE", (job_id,)
            ).fetchone()
        except errors.LockNotAvailable as exc:
            raise _BoundReachedError("job-busy") from exc
        assert status_row is not None
        current = str(status_row[0])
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
        # 4. Store the 202 with its completion time as the last statement, then commit.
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
