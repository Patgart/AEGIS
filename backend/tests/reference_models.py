# SPDX-License-Identifier: AGPL-3.0-only
"""Executable reference models of two contract rules (ADR-014 rev. 3). Test-only.

They pin the meaning of the contract text with fixtures before any endpoint exists, and
they are the oracle for the runtime tests of the later jobs implementation:

- ``KeysetPager``: live keyset pagination with an ``id`` tie-breaker (F-026).
- ``CancelService``: cancellation with authorisation before any idempotency lookup (F-025).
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


@dataclass
class _Record:
    job_id: str
    operation: str
    outcome: Outcome | None  # None while the first request is still open
    stored_at: int


class CancelService:
    """Evaluation order: authentication, CSRF, permission, visibility, idempotency, state."""

    TERMINAL_FINISHED = frozenset({"succeeded", "failed"})

    def __init__(self, jobs: dict[str, Job], can_cancel: set[str]) -> None:
        self.jobs = jobs
        self.can_cancel = can_cancel
        self.records: dict[tuple[str, str], _Record] = {}

    def cancel(
        self,
        principal: str | None,
        job_id: str,
        *,
        key: str | None = None,
        csrf_ok: bool = True,
        now: int = 0,
        hold_open: bool = False,
    ) -> Outcome:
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
            record = self.records.get((principal, key))
            if record is not None and now - record.stored_at > REPLAY_TTL_SECONDS:
                del self.records[(principal, key)]
                record = None
            if record is not None:
                if (record.operation, record.job_id) != ("cancelJob", job_id):
                    return Outcome(422, "idempotency-key-reused")
                if record.outcome is None:
                    return Outcome(409, "idempotency-key-in-use")
                return Outcome(record.outcome.status, None, True, record.outcome.body)
            self.records[(principal, key)] = _Record(job_id, "cancelJob", None, now)
        outcome = self._transition(job)
        if key is not None:
            if hold_open:
                return outcome  # simulates a request still in progress
            if outcome.status == 202:
                self.records[(principal, key)].outcome = outcome
            else:
                del self.records[(principal, key)]  # release: only 202 is stored
        return outcome

    def finish_open(self, principal: str, key: str) -> None:
        record = self.records[(principal, key)]
        job = self.jobs[record.job_id]
        record.outcome = Outcome(202, body=self._reference(job))

    def _transition(self, job: Job) -> Outcome:
        if job.status in self.TERMINAL_FINISHED:
            return Outcome(409, "job-finished")
        if job.status == "queued":
            job.status = "cancelled"
        elif job.status == "running":
            job.status = "cancelling"
        elif job.status not in ("cancelling", "cancelled"):
            return Outcome(409, "job-not-cancellable")
        return Outcome(202, body=self._reference(job))

    @staticmethod
    def _reference(job: Job) -> dict[str, Any]:
        return {
            "id": job.id,
            "status": job.status,
            "is_terminal": job.status in ("succeeded", "failed", "cancelled"),
            "href": f"/api/v1/jobs/{job.id}",
        }
