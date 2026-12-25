# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic cases for the R15 evidence rule (``r15.py``), with mutation controls.

    python3 -X warn_default_encoding -W error::EncodingWarning -I -B check_r15.py

Each case is a small store shaped like the real rows: identity events, the enrolment row and
the accounts. Expected results are stated per case; every mutation in ``r15.MUTATIONS`` must
change at least one result. Design evidence only (COORD-20261222-PO-007).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import r15  # noqa: E402
from r15 import AccountRow, EnrolmentRow, EventRow  # noqa: E402

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
A = "11111111-1111-4111-8111-111111111111"  # enrolled administrator
B = "22222222-2222-4222-8222-222222222222"  # ordinary account, recovered
C = "33333333-3333-4333-8333-333333333333"  # created by host recovery --new-admin


def ev(
    i: int, action: str, actor: str, target: str, at: datetime, outcome: str = "success"
) -> EventRow:
    return EventRow(i, at, actor, action, target, outcome)


def acct(i: str, at: datetime, active: bool = True, reenrol: bool = False) -> AccountRow:
    return AccountRow(i, at, active, reenrol)


DONE = EnrolmentRow("completed", 1, T0)
ENROLLED = ev(2, "enrolment-completed", A, "token-version:1", T0)
ISSUED = ev(1, "enrolment-token-issued", "host", "token-version:1", T0 - timedelta(minutes=5))
LATER = T0 + timedelta(days=3)


@dataclass(frozen=True)
class Case:
    id: str
    text: str
    events: tuple[EventRow, ...]
    enrolment: EnrolmentRow
    accounts: tuple[AccountRow, ...]
    condition: str
    proven: str | None
    restricted: tuple[str, ...] = ()


CASES = [
    Case("R15-01", "enrolled administrator", (ISSUED, ENROLLED), DONE, (acct(A, T0),), "proven", A),
    Case(
        "R15-02",
        "ordinary recovery of another account does not promote it",
        (ISSUED, ENROLLED, ev(3, "host-recovery-completed", "host", f"{B}:sessions=1", LATER)),
        DONE,
        (acct(A, T0), acct(B, T0 + timedelta(days=1))),
        "proven",
        A,
    ),
    Case(
        "R15-03",
        "--new-admin recovery (same action and target shape) does not promote",
        (ISSUED, ENROLLED, ev(3, "host-recovery-completed", "host", f"{C}:sessions=0", LATER)),
        DONE,
        (acct(A, T0), acct(C, LATER)),
        "proven",
        A,
    ),
    Case(
        "R15-04",
        "recovery of the enrolled administrator keeps the proof",
        (ISSUED, ENROLLED, ev(3, "host-recovery-completed", "host", f"{A}:sessions=2", LATER)),
        DONE,
        (acct(A, T0),),
        "proven",
        A,
    ),
    Case(
        "R15-05",
        "only recovery events (enrolment event gone, e.g. retention): missing",
        (ev(3, "host-recovery-completed", "host", f"{C}:sessions=0", LATER),),
        DONE,
        (acct(A, T0), acct(C, LATER)),
        "missing",
        None,
    ),
    Case(
        "R15-06",
        "fresh installation, nothing enrolled: missing",
        (),
        EnrolmentRow("open", 0, None),
        (),
        "missing",
        None,
    ),
    Case(
        "R15-07",
        "two enrolment-completed events: ambiguous",
        (ISSUED, ENROLLED, ev(3, "enrolment-completed", B, "token-version:1", T0)),
        DONE,
        (acct(A, T0), acct(B, T0 + timedelta(seconds=1))),
        "ambiguous",
        None,
    ),
    Case(
        "R15-08",
        "event token version differs from the row: superseded",
        (ISSUED, replace(ENROLLED, target="token-version:2")),
        replace(DONE, token_version=3),
        (acct(A, T0),),
        "superseded",
        None,
    ),
    Case(
        "R15-09",
        "enrolment row not completed (restored older row): superseded",
        (ISSUED, ENROLLED),
        EnrolmentRow("open", 1, None),
        (acct(A, T0),),
        "superseded",
        None,
    ),
    Case(
        "R15-10",
        "actor is not an existing account: superseded",
        (ISSUED, replace(ENROLLED, actor=B)),
        DONE,
        (acct(A, T0),),
        "superseded",
        None,
    ),
    Case(
        "R15-11",
        "actor is not an account id (anonymous): superseded",
        (ISSUED, replace(ENROLLED, actor="anonymous")),
        DONE,
        (acct(A, T0),),
        "superseded",
        None,
    ),
    Case(
        "R15-12",
        "account created after the completion (recreated): superseded",
        (ISSUED, ENROLLED),
        DONE,
        (acct(A, LATER),),
        "superseded",
        None,
    ),
    Case(
        "R15-13",
        "another account created at the same instant: ambiguous",
        (ISSUED, ENROLLED),
        DONE,
        (acct(A, T0), acct(B, T0)),
        "ambiguous",
        None,
    ),
    Case(
        "R15-14",
        "a non-success enrolment-completed row is no evidence: missing",
        (ISSUED, replace(ENROLLED, outcome="failed")),
        DONE,
        (acct(A, T0),),
        "missing",
        None,
    ),
    Case(
        "R15-15",
        "proven but deactivated: bound, still unable to act",
        (ISSUED, ENROLLED),
        DONE,
        (acct(A, T0, active=False),),
        "proven",
        A,
        ("inactive",),
    ),
    Case(
        "R15-16",
        "proven but must re-enrol (after a key ring reset): bound, unable to act",
        (
            ISSUED,
            ENROLLED,
            ev(4, "keyring-reset-completed", "host", "k=0123456789abcdef:a=1:s=0", LATER),
        ),
        DONE,
        (acct(A, T0, reenrol=True),),
        "proven",
        A,
        ("needs-reenrolment",),
    ),
]


def run_cases() -> list[str]:
    problems = []
    for case in CASES:
        got = r15.evaluate(list(case.events), case.enrolment, list(case.accounts))
        actual = (got.condition, got.proven, got.restricted)
        expected = (case.condition, case.proven, case.restricted)
        if actual != expected:
            problems.append(f"{case.id}: expected {expected}, got {actual}")
        # Nobody but the proven account is bound, and no restricted account can act.
        bound = set(got.bindings)
        if bound - ({case.proven} if case.proven else set()):
            problems.append(f"{case.id}: unexpected bindings {sorted(bound)}")
        for account in case.accounts:
            allowed = r15.can_act(got, account.id)
            should = account.id == case.proven and not case.restricted
            if allowed != should:
                problems.append(f"{case.id}: can_act({account.id[:8]}) = {allowed}")
        if case.proven is None and not got.no_administrator:
            problems.append(f"{case.id}: no-administrator not reported")
    return problems


def main() -> int:
    r15.MUTATION = ""
    problems = run_cases()
    for case in CASES:
        got = r15.evaluate(list(case.events), case.enrolment, list(case.accounts))
        who = "A" if got.proven == A else "-"
        print(
            f"{case.id} {got.condition:<10} proven={who} restricted={list(got.restricted)}"
            f" | {case.text} | {'; '.join(got.reasons) or 'ok'}"
        )
    print(f"cases: {len(CASES)}; problems: {len(problems)}")
    for p in problems:
        print("FAIL", p)
    failed = bool(problems)
    for mutation in r15.MUTATIONS:
        r15.MUTATION = mutation
        caught = run_cases()
        r15.MUTATION = ""
        if caught:
            print(f"PASS mutation caught: {mutation} ({len(caught)} case(s), e.g. {caught[0]})")
        else:
            print(f"FAIL mutation NOT caught: {mutation}")
            failed = True
    print("R15 evidence check:", "FAIL" if failed else "PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
