# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 host-only administrator repair: reference model (COORD-20261222-PO-010, DEC-030).

DESIGN EVIDENCE ONLY. Nothing here is product code; no command, migration, binding table or
event action exists. The model fixes the rules of the proposal in WP-005 design §8.2 so that
synthetic scenarios (``check_repair.py``) can test them, including interleaved (concurrent)
repairs and mutation controls.

State after the R15 migration: accounts (with restrictions) and the platform-administrator
bindings at organisation scope, plus a version that every binding change increments. The R15
report (``r15.evaluate``) decides the starting bindings and is recorded as a protected row in
the same database (DEC-030/032, 2026-12-22). The repair takes the condition from that row only;
it re-reads the R15 evidence to refuse a row that no longer matches it, never to grant.

Rules (H1-H8):

- H1 The repair exists only for **no bound administrator at all**. A bound administrator who is
  restricted (inactive, must re-enrol) is not a loss: refused ``restricted-administrator``; the
  operator lifts the restriction (host recovery re-enrols, reactivation), never a new grant.
  A usable bound administrator: ``administrator-exists``.
- H2 Host-only and explicit: a terminal, the installation id typed back, and the target account
  named by its username; the invoker identity is the kernel login uid (``uid:<n>``) or
  ``uid:unknown`` (DEC-030 P1), never an environment variable.
- H3 The target must exist, be active and carry no restriction (``unknown-account``,
  ``target-inactive``, ``target-restricted``; DEC-030: an account that must re-enrol is
  recovered first, then repaired). The repair also needs the recorded R15 disposition
  (``no-r15-disposition``; DEC-030), valid under D1-D5.
- H4 One transaction: lock the binding set and the target account, then revalidate everything
  under the lock (F-066, COORD-20261222-PO-012): H1 (zero bound administrators, the current
  locked proof), the binding version read at preparation (``concurrent-change``), and H3 for
  the *same* account (by id and username: removed ``unknown-account``, substituted or renamed
  ``target-changed``, disabled ``target-inactive``, restricted ``target-restricted``), and the
  disposition (D1-D5, and the same row as at preparation: ``r15-disposition-changed``). Only
  then grant, record the event, commit. Of concurrent repairs exactly one grants.
- H5 Every outcome writes one event: ``administrator-repaired`` (success, subject = account,
  actor = host invoker, evidence condition from the R15 report) or ``administrator-repair-
  refused`` (reason class only). Both are new actions: a schema change for later approval.
- H6 Host recovery (ordinary or ``--new-admin``) never changes bindings.
- H7 Last-administrator protection: an ordinary binding removal that would leave no usable
  administrator is refused (``last-administrator``); the repair itself removes nothing.
- H8 Idempotent outcome: after a successful repair a re-run is ``administrator-exists``.

Disposition row (D1-D5, DEC-030/032 of 2026-12-22):

- D1 Append-only and versioned. Only the host migration role writes; the application role is
  refused (``writer-refused``). The newest row governs. Recording a row never binds anybody.
- D2 Provenance: the row names the installation, the rule version, the evidence event and the
  SHA-256 of the canonical evidence. Another installation is ``r15-disposition-foreign``.
- D3 Integrity: a digest over the other columns, and the condition must be what the rule gives
  for the evidence; otherwise ``r15-disposition-invalid``. The digest is unkeyed: it detects
  corruption and partial edits. Protection against a writer rests on D1.
- D4 Staleness: a row of another rule version, or evidence that changed since, is
  ``r15-disposition-stale``. The way out is a new host evaluation, which appends a row.
  Account restrictions are not evidence, so lifting one does not make a row stale.
- D5 No condition is accepted from the caller, an option or a host file.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "r15"))
import r15

RULE = "R15/1"  # version of the evidence rule E1-E7
MIGRATION_ROLE = "host-migration"

MUTATIONS = (
    "recovery-grants",  # H6 broken: host recovery binds the recovered account
    "no-recheck",  # H4 broken: the commit does not re-check under the lock
    "restricted-is-missing",  # H1 broken: a restricted administrator counts as none
    "last-admin-unprotected",  # H7 broken
    "no-confirmation",  # H2 broken: the typed installation id is not compared
    "no-target-revalidation",  # H4 broken: the commit trusts the target checked at prepare
    "restricted-target",  # H3 broken: a target that must re-enrol is accepted
    "no-r15-disposition",  # H3 broken: no recorded R15 disposition needed
    "app-writes-disposition",  # D1 broken: any role may record a disposition
    "oldest-disposition",  # D1 broken: a superseded row governs
    "foreign-disposition",  # D2 broken: the installation is not compared
    "no-disposition-integrity",  # D3 broken: neither digest nor condition is checked
    "stale-disposition",  # D4 broken: changed evidence is not noticed
    "old-rule-disposition",  # D4 broken: the rule version is not compared
    "disposition-not-relocked",  # H4 broken: the commit trusts the row read at prepare
)
MUTATION = os.environ.get("AEGIS_REPAIR_MUTATION", "")


@dataclass
class Account:
    id: str
    username: str
    active: bool = True
    needs_reenrolment: bool = False

    @property
    def restrictions(self) -> tuple[str, ...]:
        return tuple(
            n
            for n, on in (
                ("inactive", not self.active),
                ("needs-reenrolment", self.needs_reenrolment),
            )
            if on
        )


@dataclass
class Evidence:
    """The rows the R15 rule reads (``r15.py``), in the same database as the disposition."""

    events: list[r15.EventRow]
    enrolment: r15.EnrolmentRow
    accounts: list[r15.AccountRow]

    def digest(self) -> str:
        """Canonical SHA-256 of what decides the condition; restrictions are left out (D4)."""
        events = sorted(
            (e for e in self.events if e.action == "enrolment-completed"),
            key=lambda e: e.id,
        )
        actors = {e.actor for e in events}
        accounts = sorted(
            (a.id, a.created_at.isoformat())
            for a in self.accounts
            if a.id in actors or a.created_at == self.enrolment.completed_at
        )
        completed = self.enrolment.completed_at
        return _sha256(
            {
                "events": [
                    {**asdict(e), "occurred_at": e.occurred_at.isoformat()}
                    for e in events
                ],
                "enrolment": [
                    self.enrolment.state,
                    self.enrolment.token_version,
                    completed.isoformat() if completed else None,
                ],
                "accounts": accounts,
            }
        )

    def evaluate(self) -> r15.Report:
        return r15.evaluate(self.events, self.enrolment, self.accounts)


def _sha256(value: object) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Disposition:
    """One recorded R15 outcome (D1-D3). ``row_digest`` covers every other column."""

    sequence: int
    rule: str
    installation: str
    condition: str
    evidence_event: int | None
    evidence_digest: str
    row_digest: str = ""

    def computed_digest(self) -> str:
        columns = asdict(self)
        del columns["row_digest"]
        return _sha256(columns)


@dataclass
class State:
    installation: str
    accounts: dict[str, Account]
    admins: set[str] = field(default_factory=set)  # bound platform administrators
    version: int = 0
    evidence: Evidence | None = None  # the identity rows R15 reads
    dispositions: list[Disposition] = field(default_factory=list)  # append-only (D1)
    events: list[tuple[str, str, str, str]] = field(
        default_factory=list
    )  # action, actor, subject, detail

    def usable_admins(self) -> set[str]:
        return {a for a in self.admins if not self.accounts[a].restrictions}


class Refused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Prepared:
    target: str
    username: str
    version: int
    invoker: str
    disposition: Disposition | None  # None only under a mutation


def invoker_of(loginuid: str | None) -> str:
    """P1: the kernel login uid when set and readable, else explicit unknown."""
    if (
        loginuid is None
        or not loginuid.strip().isdigit()
        or loginuid.strip() == "4294967295"
    ):
        return "uid:unknown"
    return f"uid:{int(loginuid)}"


def _blocking(state: State) -> str | None:
    if MUTATION == "restricted-is-missing":
        return "administrator-exists" if state.usable_admins() else None
    if state.usable_admins():
        return "administrator-exists"
    if state.admins:
        return "restricted-administrator"
    return None


def record_disposition(state: State, *, role: str) -> Disposition:
    """D1: the host migration evaluates R15 and appends the outcome; it binds nobody here."""
    if MUTATION != "app-writes-disposition" and role != MIGRATION_ROLE:
        raise Refused("writer-refused")
    if state.evidence is None:
        raise Refused("no-evidence-rows")
    report = state.evidence.evaluate()
    row = Disposition(
        sequence=max((d.sequence for d in state.dispositions), default=0) + 1,
        rule=RULE,
        installation=state.installation,
        condition=report.condition,
        evidence_event=report.evidence_event,
        evidence_digest=state.evidence.digest(),
    )
    row = Disposition(**{**asdict(row), "row_digest": row.computed_digest()})
    state.dispositions.append(row)
    return row


def _current_disposition(state: State) -> Disposition | None:
    """The governing row, or a refusal when it is missing, corrupt, foreign or stale."""
    if not state.dispositions:
        if MUTATION == "no-r15-disposition":
            return None
        raise Refused("no-r15-disposition")
    pick = min if MUTATION == "oldest-disposition" else max
    row = pick(state.dispositions, key=lambda d: d.sequence)
    integrity = MUTATION != "no-disposition-integrity"
    if integrity and row.row_digest != row.computed_digest():
        raise Refused("r15-disposition-invalid")
    if MUTATION != "foreign-disposition" and row.installation != state.installation:
        raise Refused("r15-disposition-foreign")
    if MUTATION != "old-rule-disposition" and row.rule != RULE:
        raise Refused("r15-disposition-stale")
    if MUTATION != "stale-disposition" and (
        state.evidence is None or state.evidence.digest() != row.evidence_digest
    ):
        raise Refused("r15-disposition-stale")
    if integrity and state.evidence is not None:
        report = state.evidence.evaluate()
        if (report.condition, report.evidence_event) != (
            row.condition,
            row.evidence_event,
        ):
            raise Refused("r15-disposition-invalid")
    return row


def prepare(
    state: State,
    *,
    terminal: bool,
    typed: str,
    username: str,
    loginuid: str | None,
) -> Prepared:
    invoker = invoker_of(loginuid)
    try:
        if not terminal:
            raise Refused("no-terminal")
        if MUTATION != "no-confirmation" and typed.strip() != state.installation:
            raise Refused("not-confirmed")
        disposition = _current_disposition(state)
        blocking = _blocking(state)
        if blocking:
            raise Refused(blocking)
        target = next(
            (a for a in state.accounts.values() if a.username == username), None
        )
        if target is None:
            raise Refused("unknown-account")
        _check_target(target)
    except Refused as exc:
        state.events.append(("administrator-repair-refused", invoker, "", exc.reason))
        raise
    return Prepared(target.id, target.username, state.version, invoker, disposition)


def _check_target(target: Account) -> None:
    if not target.active:
        raise Refused("target-inactive")
    if MUTATION != "restricted-target" and target.needs_reenrolment:
        raise Refused("target-restricted")


def _revalidate_target(state: State, prepared: Prepared) -> None:
    """F-066: the same account, still eligible, read under the lock."""
    account = state.accounts.get(prepared.target)
    if account is None:
        named = any(a.username == prepared.username for a in state.accounts.values())
        raise Refused("target-changed" if named else "unknown-account")
    if account.username != prepared.username:
        raise Refused("target-changed")
    if any(
        a.username == prepared.username and a.id != prepared.target
        for a in state.accounts.values()
    ):
        raise Refused("target-changed")
    _check_target(account)


def commit(state: State, prepared: Prepared) -> None:
    """The single transaction (H4): the caller holds the binding lock for its duration."""
    try:
        if MUTATION != "no-recheck":
            blocking = _blocking(state)
            if blocking:
                raise Refused(blocking)
            if state.version != prepared.version:
                raise Refused("concurrent-change")
        if (
            MUTATION != "disposition-not-relocked"
            and _current_disposition(state) != prepared.disposition
        ):
            raise Refused("r15-disposition-changed")
        if MUTATION != "no-target-revalidation":
            _revalidate_target(state, prepared)
    except Refused as exc:
        state.events.append(
            ("administrator-repair-refused", prepared.invoker, "", exc.reason)
        )
        raise
    recorded = prepared.disposition
    state.admins.add(prepared.target)
    state.version += 1
    state.events.append(
        (
            "administrator-repaired",
            prepared.invoker,
            prepared.target,
            f"evidence={recorded.condition}#{recorded.sequence}"
            if recorded
            else "evidence=unrecorded",
        )
    )


def host_recovery(state: State, username: str, *, new_admin: bool = False) -> str:
    """Restores credentials (and with ``new_admin`` creates an account); never binds (H6)."""
    account = next((a for a in state.accounts.values() if a.username == username), None)
    if account is None:
        if not new_admin:
            raise Refused("unknown-account")
        account = Account(f"id-{username}", username)
        state.accounts[account.id] = account
    account.needs_reenrolment = False
    if MUTATION == "recovery-grants":
        state.admins.add(account.id)
        state.version += 1
    state.events.append(("host-recovery-completed", "host", account.id, ""))
    return account.id


def remove_binding(state: State, account_id: str) -> None:
    """Ordinary administration (WP-005 R12): never leaves no usable administrator (H7)."""
    remaining = {a for a in state.usable_admins() if a != account_id}
    if (
        MUTATION != "last-admin-unprotected"
        and account_id in state.admins
        and not remaining
    ):
        raise Refused("last-administrator")
    state.admins.discard(account_id)
    state.version += 1
