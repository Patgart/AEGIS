# SPDX-License-Identifier: AGPL-3.0-only
"""In-memory reference of the audit store rules (insert-only, guards, failure semantics).

The PostgreSQL implementation must satisfy the same rules. The draft migration
sql/0001_extend_identity_securityevent.sql carries the grants and the guard; the
disposable-database proof is docs/architecture/wp-006-evidence/audit-sql-proof.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .events import Action, Event, Outcome, WriteMode, write_mode
from .principal import Principal

# Actions only the host installer or the maintenance system may write (insert guard).
HOST_ONLY_ACTIONS = frozenset(
    {
        Action.KEY_ROTATED,
        Action.KEYRING_RESET_COMPLETED,
        Action.ENROLMENT_COMPLETED,
        Action.AUDIT_RETENTION_APPLIED,
        Action.IDENTITY_AVAILABILITY_CHANGED,
    }
)
RETENTION_DAYS = 90


class AuditWriteError(RuntimeError):
    """The audit row could not be written. The caller decides by WriteMode."""


class GuardError(PermissionError):
    """The principal may not write this action."""


@dataclass
class _Row:
    sequence: int
    event: Event


@dataclass
class AuditStore:
    """Append-only event list. No update or delete method exists by design."""

    _rows: list[_Row] = field(default_factory=list)
    _next: int = 1
    fail_next_write: bool = False  # injected failure for tests

    # --- writes -----------------------------------------------------------------
    def append(self, event: Event) -> int:
        if self.fail_next_write:
            self.fail_next_write = False
            raise AuditWriteError("audit write failed")
        if event.action in HOST_ONLY_ACTIONS and event.principal.kind not in ("host", "system"):
            raise GuardError("action is restricted to host or system principals")
        sequence = self._next
        self._next += 1
        self._rows.append(_Row(sequence, event))
        return sequence

    def record(self, event: Event) -> int | None:
        """Best-effort write for refusals and failures. Returns None if it could not be written."""
        try:
            return self.append(event)
        except AuditWriteError:
            return None

    def apply_change[T](self, event: Event, change: Callable[[], T]) -> T:
        """Success of a state change: run change(), then write the event in the same unit.

        If the audit write fails, the change is rolled back and AuditWriteError is raised
        (WP-006 §4, F-062 pattern). change() receives no store access and must be pure
        with respect to the store snapshot.
        """
        if write_mode(event.action, event.outcome) is not WriteMode.SAME_TRANSACTION:
            raise ValueError("apply_change is only for same-transaction success events")
        snapshot = (list(self._rows), self._next)
        result = change()
        try:
            self.append(event)
        except AuditWriteError, GuardError:
            self._rows, self._next = snapshot
            raise
        return result

    # --- reads ------------------------------------------------------------------
    def rows(self) -> list[_Row]:
        return list(self._rows)

    def count_by_action(self) -> Counter[Action]:
        return Counter(r.event.action for r in self._rows)

    def __len__(self) -> int:
        return len(self._rows)


def sign_in_failed(
    store: AuditStore, when: datetime, address: str | None, request_id: str = ""
) -> int | None:
    """Failed sign-in: anonymous actor, account never named as actor (P3)."""
    event = Event(
        occurred_at=when,
        principal=Principal("anonymous", ""),
        action=Action.SIGN_IN_FAILED,
        outcome=Outcome.FAILURE,
        subject="",
        client_address=address,
        request_id=request_id,
    )
    return store.record(event)


def retention_cutoff(now: datetime) -> datetime:
    return now - timedelta(days=RETENTION_DAYS)
