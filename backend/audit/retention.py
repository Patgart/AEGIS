# SPDX-License-Identifier: AGPL-3.0-only
"""Retention rule with pinned events (WP-006 G5, ADR-034 D10, WP-005 §8.1)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from .events import Action, Event, Outcome
from .principal import Principal
from .store import AuditStore, retention_cutoff

RETENTION_PRINCIPAL = Principal("system", "retention")


@dataclass(frozen=True)
class RetentionResult:
    deleted: int
    deleted_by_action: dict[str, int]
    kept_pinned: int
    summary_sequence: int


def pinned_sequences(store: AuditStore, open_refs: frozenset[int] = frozenset()) -> set[int]:
    """Events that retention never deletes.

    - the newest keyring-reset-completed (ADR-034 D10 marker);
    - every enrolment-completed (R15 evidence, WP-005 §8.1);
    - every sequence an open recovery or reset attempt references.
    """
    pins = set(open_refs)
    newest_reset = None
    for row in store.rows():
        if row.event.action is Action.ENROLMENT_COMPLETED:
            pins.add(row.sequence)
        if row.event.action is Action.KEYRING_RESET_COMPLETED:
            newest_reset = row.sequence
    if newest_reset is not None:
        pins.add(newest_reset)
    return pins


def apply_retention(
    store: AuditStore,
    now: datetime,
    *,
    batch_size: int = 1000,
    open_refs: frozenset[int] = frozenset(),
    maintenance: Principal | None = None,
) -> RetentionResult:
    """Delete eligible rows in bounded batches and write one counts-only summary.

    Only the maintenance system principal may call this. The summary event records counts
    per action class and is written after the deletion in the same logical run. In SQL the
    whole run is one SECURITY DEFINER function call (sql/0001_extend_identity_securityevent.sql).
    """
    if maintenance is None:
        maintenance = RETENTION_PRINCIPAL
    if maintenance.kind != "system" or maintenance.actor_id != "retention":
        raise PermissionError("retention requires the maintenance principal")
    cutoff = retention_cutoff(now)
    pins = pinned_sequences(store, open_refs)
    eligible = [r for r in store.rows() if r.event.occurred_at < cutoff and r.sequence not in pins]
    kept_pinned = sum(
        1 for r in store.rows() if r.event.occurred_at < cutoff and r.sequence in pins
    )
    deleted_by_action: Counter[str] = Counter()
    doomed = set()
    for start in range(0, len(eligible), batch_size):
        for row in eligible[start : start + batch_size]:
            doomed.add(row.sequence)
            deleted_by_action[row.event.action.value] += 1
    store._rows = [r for r in store._rows if r.sequence not in doomed]
    summary = Event(
        occurred_at=now,
        principal=maintenance,
        action=Action.AUDIT_RETENTION_APPLIED,
        outcome=Outcome.SUCCESS,
        subject="",
    )
    summary_sequence = store.append(summary)
    return RetentionResult(len(doomed), dict(deleted_by_action), kept_pinned, summary_sequence)
