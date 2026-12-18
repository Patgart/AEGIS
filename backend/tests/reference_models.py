# SPDX-License-Identifier: AGPL-3.0-only
"""Executable reference models of two contract rules (ADR-014 rev. 4). Test-only.

They pin the meaning of the contract text with fixtures before any endpoint exists, and
they are the oracle for the runtime tests of the later jobs implementation:

- ``KeysetPager``: live keyset pagination with an ``id`` tie-breaker (F-026).
- ``CancelService``: cancellation with authorisation before any idempotency lookup (F-025)
  and waiting, bounded same-key and same-job contention (F-027).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass, field
from typing import Any

CURSOR_TTL_SECONDS = 24 * 3600
REPLAY_TTL_SECONDS = 24 * 3600
RETRY_AFTER_SECONDS = 1


class CursorError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Job:
    id: str
    created_at: int
    updated_at: int
    status: str = "running"
    visible_to: set[str] = field(default_factory=lambda: {"alice", "bob"})


@dataclass
class Page:
    items: list[str]
    next_cursor: str | None
    previous_cursor: str | None


class KeysetPager:
    """Pages are read from current data strictly after (or before) the cursor position."""

    def __init__(self, secret: bytes = b"synthetic-test-secret") -> None:
        self._secret = secret

    def _sign(self, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        mac = hmac.new(self._secret, body, hashlib.sha256).digest()[:16]
        return base64.urlsafe_b64encode(mac + body).decode().rstrip("=")

    def _open(self, cursor: str) -> dict[str, Any]:
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            mac, body = raw[:16], raw[16:]
            expected = hmac.new(self._secret, body, hashlib.sha256).digest()[:16]
            if not hmac.compare_digest(mac, expected):
                raise CursorError("invalid-cursor")
            payload: dict[str, Any] = json.loads(body)
        except (ValueError, json.JSONDecodeError) as exc:
            raise CursorError("invalid-cursor") from exc
        return payload

    def page(
        self,
        jobs: list[Job],
        *,
        principal: str,
        sort: str = "-created_at",
        status: frozenset[str] | None = None,
        limit: int = 50,
        cursor: str | None = None,
        now: int = 0,
    ) -> Page:
        descending = sort.startswith("-")
        attr = sort.lstrip("-")
        filters = sorted(status) if status else None
        bound = {"sort": sort, "filters": filters, "principal": principal}

        def key(job: Job) -> tuple[int, str]:
            return (getattr(job, attr), job.id)

        rows = [
            j for j in jobs if principal in j.visible_to and (status is None or j.status in status)
        ]
        rows.sort(key=key, reverse=descending)
        ordered = list(rows)
        backwards = False
        if cursor is not None:
            payload = self._open(cursor)
            if {k: payload.get(k) for k in bound} != bound:
                raise CursorError("invalid-cursor")
            if now - int(payload["iat"]) > CURSOR_TTL_SECONDS:
                raise CursorError("cursor-expired")
            position = (int(payload["pos"][0]), str(payload["pos"][1]))
            backwards = payload["dir"] == "prev"
            rows = [j for j in rows if _sorts_after(key(j), position, descending) != backwards]
            rows = [j for j in rows if key(j) != position]
        chunk = rows[-limit:] if backwards else rows[:limit]
        more_after = bool(chunk) and any(
            _sorts_after(key(j), key(chunk[-1]), descending) for j in ordered
        )
        more_before = bool(chunk) and any(
            _sorts_after(key(chunk[0]), key(j), descending) for j in ordered
        )

        def make(job: Job, direction: str) -> str:
            k = key(job)
            return self._sign({**bound, "pos": [k[0], k[1]], "dir": direction, "iat": now})

        return Page(
            items=[j.id for j in chunk],
            next_cursor=make(chunk[-1], "next") if more_after else None,
            previous_cursor=make(chunk[0], "prev") if more_before else None,
        )


def _sorts_after(a: tuple[int, str], b: tuple[int, str], descending: bool) -> bool:
    return a < b if descending else a > b


@dataclass
class Outcome:
    status: int
    code: str | None = None
    replayed: bool = False
    body: dict[str, Any] | None = None
    retry_after: int | None = None


@dataclass
class _Record:
    job_id: str
    operation: str
    outcome: Outcome
    completed_at: int


@dataclass
class Pending:
    """An open (uncommitted) request: nothing it wrote is visible to other requests."""

    principal: str
    job_id: str
    key: str | None
    outcome: Outcome
    new_status: str | None
    now: int


class StillOpenError(Exception):
    """A request met an open request and the scenario did not say how that one ends."""


class CancelService:
    """Cancellation as the contract specifies it (ADR-014 rev. 4).

    Evaluation order: authentication, CSRF, permission, visibility, idempotency, state.
    Like PostgreSQL, an open request's key record and job change are invisible until it
    commits. A later request that needs the same key or job waits for it: ``first_ends``
    says whether the open request then commits, rolls back or stays open past the
    contention bound (F-027); ``other_ends`` does the same for a different open request
    that holds the job. Both waits share one deadline (rev. 5).
    ``backend/tests/pg_reference.py`` implements the same rules on PostgreSQL;
    ``test_pg_contention.py`` runs the contract scenarios against both.
    """

    TERMINAL_FINISHED = frozenset({"succeeded", "failed"})

    def __init__(self, jobs: dict[str, Job], can_cancel: set[str]) -> None:
        self.jobs = jobs
        self.can_cancel = can_cancel
        self.records: dict[tuple[str, str], _Record] = {}
        self.open: list[Pending] = []
        self.transitions: list[tuple[str, str]] = []  # committed (job_id, new status)

    def cancel(
        self,
        principal: str | None,
        job_id: str,
        *,
        key: str | None = None,
        csrf_ok: bool = True,
        now: int = 0,
        first_ends: str | None = None,
        other_ends: str | None = None,
    ) -> Outcome:
        pending = self._evaluate(principal, job_id, key, csrf_ok, now, first_ends, other_ends)
        if isinstance(pending, Outcome):
            return pending
        self.commit(pending)
        return pending.outcome

    def start(
        self, principal: str, job_id: str, *, key: str | None = None, now: int = 0
    ) -> Pending:
        """Begin a request that stays open until ``commit`` or ``rollback``."""
        pending = self._evaluate(principal, job_id, key, True, now, None, None)
        if isinstance(pending, Outcome):
            raise AssertionError(f"request ended early: {pending}")
        self.open.append(pending)
        return pending

    def commit(self, pending: Pending) -> None:
        if pending in self.open:
            self.open.remove(pending)
        if pending.new_status is not None:
            self.jobs[pending.job_id].status = pending.new_status
            self.transitions.append((pending.job_id, pending.new_status))
        if pending.key is not None:
            self.records[(pending.principal, pending.key)] = _Record(
                pending.job_id, "cancelJob", pending.outcome, pending.now
            )

    def rollback(self, pending: Pending) -> None:
        self.open.remove(pending)  # nothing it wrote remains: the key is free again

    def _wait_for(self, blocking: Pending | None, first_ends: str | None) -> bool:
        """Return False if the bound is reached while ``blocking`` stays open."""
        if blocking is None:
            return True
        match first_ends:
            case "commits":
                self.commit(blocking)
            case "rolls-back":
                self.rollback(blocking)
            case "stays-open":
                return False
            case _:
                raise StillOpenError(str(first_ends))
        return True

    def _evaluate(
        self,
        principal: str | None,
        job_id: str,
        key: str | None,
        csrf_ok: bool,
        now: int,
        first_ends: str | None,
        other_ends: str | None,
    ) -> Pending | Outcome:
        if principal is None:
            return Outcome(401, "unauthenticated")
        if not csrf_ok:
            return Outcome(403, "csrf-failed")
        if principal not in self.can_cancel:
            return Outcome(403, "permission-denied")
        job = self.jobs.get(job_id)
        if job is None or principal not in job.visible_to:
            return Outcome(404, "not-found")
        if key is not None:
            same_key = next(
                (p for p in self.open if (p.principal, p.key) == (principal, key)), None
            )
            if not self._wait_for(same_key, first_ends):
                return Outcome(409, "idempotency-key-in-use", retry_after=RETRY_AFTER_SECONDS)
            record = self.records.get((principal, key))
            if record is not None and now - record.completed_at > REPLAY_TTL_SECONDS:
                record = None  # expired: replaced by this request
            if record is not None:
                if (record.operation, record.job_id) != ("cancelJob", job_id):
                    return Outcome(422, "idempotency-key-reused")
                return Outcome(record.outcome.status, None, True, record.outcome.body)
        same_job = next((p for p in self.open if p.job_id == job_id), None)
        # Both waits fall within one deadline: the job wait uses what is left of it.
        if not self._wait_for(same_job, other_ends or first_ends):
            return Outcome(409, "job-busy", retry_after=RETRY_AFTER_SECONDS)
        if job.status in self.TERMINAL_FINISHED:
            return Outcome(409, "job-finished")  # rolled back: nothing stored
        new_status = {"queued": "cancelled", "running": "cancelling"}.get(job.status)
        if new_status is None and job.status not in ("cancelling", "cancelled"):
            return Outcome(409, "job-not-cancellable")
        body = self._reference(job.id, new_status or job.status)
        return Pending(principal, job_id, key, Outcome(202, body=body), new_status, now)

    @staticmethod
    def _reference(job_id: str, status: str) -> dict[str, Any]:
        return {
            "id": job_id,
            "status": status,
            "is_terminal": status in ("succeeded", "failed", "cancelled"),
            "href": f"/api/v1/jobs/{job_id}",
        }
