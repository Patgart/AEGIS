# SPDX-License-Identifier: AGPL-3.0-only
"""R15 evidence rule (COORD-20261222-PO-007, DEC-030): which existing local accounts are
*proven* prior administrators when WP-005 roles are introduced. Design evidence only: pure
Python, no Django, no database. The input has the shape of the actual I1-I3c rows (see
``test_r15_real_events.py``, which feeds it rows produced by the real identity code).

Rules (README):

- E1: only ``enrolment-completed`` with outcome ``success`` is evidence. ``host-recovery-completed``
  never is: ordinary and ``--new-admin`` recovery write the same action and target shape
  (DEC-030: rejected as evidence; no implicit grant via recovery).
- E2: exactly one such event in the store; two or more is ``ambiguous``; none is ``missing``.
- E3: the enrolment row is ``completed`` and the event target is ``token-version:<n>`` with the
  row's current token version; otherwise ``superseded``.
- E4: the event actor is the id of an existing account; otherwise ``superseded`` (the
  enrolled account no longer exists, or the history does not belong to these accounts).
- E5: that account's ``created_at`` equals the row's ``completed_at`` and the event time, and
  no other account has the same ``created_at``; otherwise ``superseded`` (times differ) or
  ``ambiguous`` (another account shares it).
- E6: restrictions are kept: a proven account that is inactive or must re-enrol is bound, but
  stays unable to act until its restriction is lifted by the existing procedures.
- E7: nobody proven: no binding at all, reported as ``no-administrator`` (resolution only by an
  explicit, audited host grant: proposal, not built).

Missing, ambiguous or superseded evidence binds nobody and is reported (DEC-030).
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime

#: Mutation controls for ``check_r15.py`` / the real-event probe (each must be caught).
MUTATIONS = (
    "recovery-counts",  # E1 broken: host-recovery-completed accepted as evidence
    "any-enrolment-event",  # E2 broken: first of several events accepted
    "ignore-token-version",  # E3 broken
    "ignore-times",  # E5 broken
    "drop-restrictions",  # E6 broken: proven but restricted accounts bound unrestricted
)
MUTATION = os.environ.get("AEGIS_R15_MUTATION", "")

TOKEN_TARGET = re.compile(r"^token-version:([0-9]{1,18})$")


@dataclass(frozen=True)
class EventRow:
    """``identity_securityevent`` columns used by the rule."""

    id: int
    occurred_at: datetime
    actor: str
    action: str
    target: str
    outcome: str


@dataclass(frozen=True)
class EnrolmentRow:
    """``identity_enrolmentstate`` (singleton) columns used by the rule."""

    state: str
    token_version: int
    completed_at: datetime | None


@dataclass(frozen=True)
class AccountRow:
    """``identity_account`` columns used by the rule."""

    id: str
    created_at: datetime
    is_active: bool
    needs_reenrolment: bool


@dataclass
class Report:
    """Outcome of the evaluation: who is bound, with which restrictions, and why not."""

    proven: str | None = None  # account id
    restricted: tuple[str, ...] = ()  # restrictions kept on the proven account
    condition: str = "missing"  # proven / missing / ambiguous / superseded
    reasons: list[str] = field(default_factory=list)
    evidence_event: int | None = None

    @property
    def bindings(self) -> dict[str, list[str]]:
        """account id -> bindings (``platform_administrator`` at organisation scope)."""
        return {self.proven: ["platform_administrator@organisation"]} if self.proven else {}

    @property
    def no_administrator(self) -> bool:
        return self.proven is None


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def evaluate(events: list[EventRow], enrolment: EnrolmentRow, accounts: list[AccountRow]) -> Report:
    report = Report()
    actions = {"enrolment-completed"}
    if MUTATION == "recovery-counts":
        actions.add("host-recovery-completed")
    evidence = [e for e in events if e.action in actions and e.outcome == "success"]
    recovery_only = [e for e in events if e.action == "host-recovery-completed"]
    if recovery_only:
        report.reasons.append(
            f"E1: {len(recovery_only)} host-recovery-completed event(s) ignored (not evidence)"
        )
    if not evidence:
        report.reasons.append("E2: no enrolment-completed event")
        return report
    if len(evidence) > 1 and MUTATION != "any-enrolment-event":
        report.condition = "ambiguous"
        report.reasons.append(f"E2: {len(evidence)} evidence events")
        return report
    event = sorted(evidence, key=lambda e: e.id)[0]
    report.evidence_event = event.id
    target = TOKEN_TARGET.match(event.target)
    if enrolment.state != "completed" or enrolment.completed_at is None:
        report.condition = "superseded"
        report.reasons.append(f"E3: enrolment row is {enrolment.state!r}, not completed")
        return report
    if MUTATION != "ignore-token-version" and (
        target is None or int(target.group(1)) != enrolment.token_version
    ):
        report.condition = "superseded"
        report.reasons.append("E3: event token version differs from the enrolment row")
        return report
    by_id = {a.id: a for a in accounts}
    account = by_id.get(event.actor) if _is_uuid(event.actor) else None
    if account is None:
        report.condition = "superseded"
        report.reasons.append("E4: the event actor is not an existing account")
        return report
    if MUTATION != "ignore-times":
        if not (account.created_at == enrolment.completed_at == event.occurred_at):
            report.condition = "superseded"
            report.reasons.append("E5: creation, completion and event times differ")
            return report
        same_time = [a for a in accounts if a.created_at == enrolment.completed_at]
        if len(same_time) != 1:
            report.condition = "ambiguous"
            report.reasons.append(f"E5: {len(same_time)} accounts created at completion time")
            return report
    report.proven = account.id
    report.condition = "proven"
    if MUTATION != "drop-restrictions":
        report.restricted = tuple(
            name
            for name, on in (
                ("inactive", not account.is_active),
                ("needs-reenrolment", account.needs_reenrolment),
            )
            if on
        )
    return report


def can_act(report: Report, account_id: str, permission: str = "users.manage") -> bool:
    """Whether the account may use an administrator permission after the migration (E6)."""
    return report.proven == account_id and not report.restricted
