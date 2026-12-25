# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 host-only administrator repair: reference model (COORD-20261222-PO-010, DEC-030).

DESIGN EVIDENCE ONLY. Nothing here is product code; no command, migration, binding table or
event action exists. The model fixes the rules of the proposal in WP-005 design §8.2 so that
synthetic scenarios (``check_repair.py``) can test them, including interleaved (concurrent)
repairs and mutation controls.

State after the R15 migration: accounts (with restrictions) and the platform-administrator
bindings at organisation scope, plus a version that every binding change increments. The R15
report (``r15.evaluate``) decides the starting bindings; the repair never re-reads history.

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
  (``no-r15-disposition``; DEC-030).
- H4 One transaction: lock the binding set and the target account, then revalidate everything
  under the lock (F-066, COORD-20261222-PO-012): H1 (zero bound administrators, the current
  locked proof), the binding version read at preparation (``concurrent-change``), and H3 for
  the *same* account (by id and username: removed ``unknown-account``, substituted or renamed
  ``target-changed``, disabled ``target-inactive``, restricted ``target-restricted``). Only
  then grant, record the event, commit. Of concurrent repairs exactly one grants.
- H5 Every outcome writes one event: ``administrator-repaired`` (success, subject = account,
  actor = host invoker, evidence condition from the R15 report) or ``administrator-repair-
  refused`` (reason class only). Both are new actions: a schema change for later approval.
- H6 Host recovery (ordinary or ``--new-admin``) never changes bindings.
- H7 Last-administrator protection: an ordinary binding removal that would leave no usable
  administrator is refused (``last-administrator``); the repair itself removes nothing.
- H8 Idempotent outcome: after a successful repair a re-run is ``administrator-exists``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

MUTATIONS = (
    "recovery-grants",  # H6 broken: host recovery binds the recovered account
    "no-recheck",  # H4 broken: the commit does not re-check under the lock
    "restricted-is-missing",  # H1 broken: a restricted administrator counts as none
    "last-admin-unprotected",  # H7 broken
    "no-confirmation",  # H2 broken: the typed installation id is not compared
    "no-target-revalidation",  # H4 broken: the commit trusts the target checked at prepare
    "restricted-target",  # H3 broken: a target that must re-enrol is accepted
    "no-r15-disposition",  # H3 broken: no recorded R15 disposition needed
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
class State:
    installation: str
    accounts: dict[str, Account]
    admins: set[str] = field(default_factory=set)  # bound platform administrators
    version: int = 0
    r15_disposition: str | None = None  # the recorded R15 condition (DEC-030), else None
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
    condition: str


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


def prepare(
    state: State,
    *,
    terminal: bool,
    typed: str,
    username: str,
    loginuid: str | None,
    condition: str,
) -> Prepared:
    invoker = invoker_of(loginuid)
    try:
        if not terminal:
            raise Refused("no-terminal")
        if MUTATION != "no-confirmation" and typed.strip() != state.installation:
            raise Refused("not-confirmed")
        if MUTATION != "no-r15-disposition" and state.r15_disposition is None:
            raise Refused("no-r15-disposition")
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
    return Prepared(target.id, target.username, state.version, invoker, condition)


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
        if MUTATION != "no-target-revalidation":
            _revalidate_target(state, prepared)
    except Refused as exc:
        state.events.append(
            ("administrator-repair-refused", prepared.invoker, "", exc.reason)
        )
        raise
    state.admins.add(prepared.target)
    state.version += 1
    state.events.append(
        (
            "administrator-repaired",
            prepared.invoker,
            prepared.target,
            f"evidence={prepared.condition}",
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
