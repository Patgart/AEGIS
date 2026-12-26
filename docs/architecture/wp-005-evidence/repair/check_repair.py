# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic scenarios for the host-only administrator repair (COORD-20261222-PO-010).

Starts from rows evaluated by the R15 rule (../r15/r15.py) and checks rules H1-H8 and
D1-D5 of repair.py, then re-runs every scenario under each mutation: each mutation must make at least
one scenario fail. Standard library only, explicit UTF-8, no database.

    python3 -X warn_default_encoding -W error::EncodingWarning -I -B check_repair.py
"""

from __future__ import annotations

import copy
import inspect
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "r15"))
import r15
import repair
from repair import MIGRATION_ROLE, Account, Disposition, Evidence, Refused, State

T0 = datetime(2026, 1, 1, tzinfo=UTC)
ADMIN = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
INSTALL = "synthetic-installation"


def evidence(kind: str) -> Evidence:
    """Synthetic rows for the starting points, evaluated by the real R15 rule."""
    accounts = [
        r15.AccountRow(ADMIN, T0, kind != "inactive", kind == "restricted"),
        r15.AccountRow(OTHER, T0 + timedelta(days=1), True, False),
    ]
    enrol = r15.EnrolmentRow("completed", 1, T0)
    ok = r15.EventRow(1, T0, ADMIN, "enrolment-completed", "token-version:1", "success")
    events = {
        "proven": [ok],
        "restricted": [ok],
        "inactive": [ok],
        "missing": [],
        "ambiguous": [
            ok,
            r15.EventRow(
                2, T0, OTHER, "enrolment-completed", "token-version:1", "success"
            ),
        ],
        "superseded": [
            r15.EventRow(
                1, T0, ADMIN, "enrolment-completed", "token-version:2", "success"
            )
        ],
        "recovery-only": [
            r15.EventRow(
                1,
                T0,
                "host",
                "host-recovery-completed",
                f"{ADMIN}:sessions=0",
                "success",
            )
        ],
    }[kind]
    return Evidence(events, enrol, accounts)


def state(kind: str) -> tuple[State, r15.Report]:
    rows = evidence(kind)
    report = rows.evaluate()
    s = State(
        INSTALL,
        {
            ADMIN: Account(
                ADMIN,
                "admin",
                active=kind != "inactive",
                needs_reenrolment=kind == "restricted",
            ),
            OTHER: Account(OTHER, "other"),
        },
        admins=set(report.bindings),
        evidence=rows,
    )
    repair.record_disposition(s, role=MIGRATION_ROLE)
    return s, report


def run_repair(s: State, username: str = "other", **kw: object) -> None:
    args = {
        "terminal": True,
        "typed": INSTALL,
        "loginuid": "1000",
    }
    args.update(kw)
    prepared = repair.prepare(s, username=username, **args)  # type: ignore[arg-type]
    repair.commit(s, prepared)


def refused(call: Callable[[], object]) -> str:
    try:
        call()
    except Refused as exc:
        return exc.reason
    return "granted"


SCENARIOS: dict[str, Callable[[], None]] = {}


def scenario(name: str) -> Callable[[Callable[[], None]], Callable[[], None]]:
    def add(fn: Callable[[], None]) -> Callable[[], None]:
        SCENARIOS[name] = fn
        return fn

    return add


def expect(cond: bool, what: str) -> None:
    if not cond:
        raise AssertionError(what)


for kind in ("missing", "ambiguous", "superseded", "recovery-only"):

    def _no_provenance(kind: str = kind) -> None:
        s, report = state(kind)
        expect(report.no_administrator and not s.admins, f"R15 {kind}: nobody bound")
        expect(refused(lambda: run_repair(s)) == "granted", "repair grants")
        expect(
            s.admins == {OTHER} and s.version == 1, "exactly the named account bound"
        )
        expect(
            s.events[-1]
            == (
                "administrator-repaired",
                "uid:1000",
                OTHER,
                f"evidence={report.condition}#1",
            ),
            "event",
        )

    scenario(f"H1 no proven administrator ({kind}): repair grants the named account")(
        _no_provenance
    )

for kind, reason in (
    ("restricted", "restricted-administrator"),
    ("inactive", "restricted-administrator"),
    ("proven", "administrator-exists"),
):

    def _blocked(kind: str = kind, reason: str = reason) -> None:
        s, _report = state(kind)
        expect(s.admins == {ADMIN}, "R15 bound the proven account")
        expect(refused(lambda: run_repair(s)) == reason, f"refused {reason}")
        expect(s.admins == {ADMIN} and s.version == 0, "no change")
        expect(
            s.events == [("administrator-repair-refused", "uid:1000", "", reason)],
            "refusal event",
        )

    scenario(f"H1 {kind} administrator: repair refused ({reason})")(_blocked)


@scenario("H1 restricted administrator: lifted by host recovery, never by a grant")
def _restricted_recovery() -> None:
    s, _report = state("restricted")
    repair.host_recovery(s, "admin")
    expect(
        s.usable_admins() == {ADMIN} and s.version == 0,
        "recovery lifts the restriction, binds nothing new",
    )


@scenario("H2 wrong confirmation, no terminal: refused, no change")
def _confirmation() -> None:
    s, _report = state("missing")
    expect(
        refused(lambda: run_repair(s, typed="other-installation")) == "not-confirmed",
        "not-confirmed",
    )
    expect(
        refused(lambda: run_repair(s, terminal=False)) == "no-terminal",
        "no-terminal",
    )
    expect(not s.admins and s.version == 0, "no change")


@scenario("H2 invoker: login uid, explicit unknown, never an asserted name")
def _invoker() -> None:
    expect(repair.invoker_of("1000") == "uid:1000", "uid")
    expect(repair.invoker_of("4294967295") == "uid:unknown", "unset login uid")
    expect(repair.invoker_of(None) == "uid:unknown", "unreadable")
    expect(repair.invoker_of("root") == "uid:unknown", "not a number")


@scenario(
    "H3 unknown, inactive or restricted target refused; recover first, then repair"
)
def _targets() -> None:
    s, _report = state("missing")
    expect(
        refused(lambda: run_repair(s, username="nobody")) == "unknown-account",
        "unknown",
    )
    s.accounts[OTHER].active = False
    expect(refused(lambda: run_repair(s)) == "target-inactive", "inactive target")
    s.accounts[OTHER].active, s.accounts[OTHER].needs_reenrolment = True, True
    expect(
        refused(lambda: run_repair(s)) == "target-restricted",
        "pending re-enrolment refused (DEC-030)",
    )
    expect(not s.admins and s.version == 0, "no grant")
    repair.host_recovery(s, "other")  # recover first ...
    expect(refused(lambda: run_repair(s)) == "granted", "... then repair")
    expect(s.admins == {OTHER} and s.usable_admins() == {OTHER}, "usable at once")


@scenario("H3 no recorded R15 disposition: refused, no change")
def _no_disposition() -> None:
    s, _report = state("missing")
    s.dispositions.clear()
    expect(
        refused(lambda: run_repair(s)) == "no-r15-disposition",
        "no-r15-disposition",
    )
    expect(not s.admins and s.version == 0, "no change")


def _prepared(s: State) -> repair.Prepared:
    return repair.prepare(
        s,
        terminal=True,
        typed=INSTALL,
        username="other",
        loginuid="1000",
    )


def _remove(s: State) -> None:
    del s.accounts[OTHER]


def _substitute(s: State) -> None:
    del s.accounts[OTHER]  # removed, and another account created with the same name
    s.accounts["id-impostor"] = Account("id-impostor", "other")


def _rename_swap(s: State) -> None:
    s.accounts[OTHER].username = "renamed"  # the name now belongs to another account
    s.accounts["id-impostor"] = Account("id-impostor", "other")


def _rename(s: State) -> None:
    s.accounts[OTHER].username = "renamed"


def _disable(s: State) -> None:
    s.accounts[OTHER].active = False


def _restrict(s: State) -> None:
    s.accounts[OTHER].needs_reenrolment = True


def _bind_restricted(s: State) -> None:
    s.accounts["id-x"] = Account("id-x", "x", needs_reenrolment=True)
    s.admins.add("id-x")  # an ordinary binding change: a restricted administrator
    s.version += 1


def _bind_usable(s: State) -> None:
    s.accounts["id-y"] = Account("id-y", "y")
    s.admins.add("id-y")
    s.version += 1


def _bind_and_unbind(s: State) -> None:
    s.accounts["id-z"] = Account("id-z", "z")
    s.admins.add("id-z")
    s.version += 1
    s.admins.discard("id-z")
    s.version += 1  # back to zero administrators, but the version moved


for change, reason, label in (
    (_remove, "unknown-account", "target removed"),
    (_substitute, "target-changed", "target substituted (same name, new account)"),
    (_rename_swap, "target-changed", "target renamed, name taken by another account"),
    (_rename, "target-changed", "target renamed"),
    (_disable, "target-inactive", "target disabled"),
    (_restrict, "target-restricted", "target restricted (must re-enrol)"),
    (_bind_restricted, "restricted-administrator", "restricted administrator bound"),
    (_bind_usable, "administrator-exists", "usable administrator bound"),
    (_bind_and_unbind, "concurrent-change", "binding added and removed again"),
):

    def _between(
        change: Callable[[State], None] = change, reason: str = reason
    ) -> None:
        s, _report = state("missing")
        prepared = _prepared(s)
        change(s)
        after = (set(s.admins), s.version)
        expect(refused(lambda: repair.commit(s, prepared)) == reason, reason)
        expect((set(s.admins), s.version) == after, "no grant, no version step")
        expect(OTHER not in s.admins and "id-impostor" not in s.admins, "no grant")
        expect(
            s.events[-1] == ("administrator-repair-refused", "uid:1000", "", reason),
            "refusal event with the reason class",
        )

    scenario(f"H4 F-066 between prepare and commit: {label}: refused ({reason})")(
        _between
    )


@scenario("H4 concurrent repairs: exactly one grants")
def _concurrent() -> None:
    s, _report = state("missing")
    s.accounts["id-third"] = Account("id-third", "third")
    first = repair.prepare(
        s,
        terminal=True,
        typed=INSTALL,
        username="other",
        loginuid="1000",
    )
    second = repair.prepare(
        s,
        terminal=True,
        typed=INSTALL,
        username="third",
        loginuid="1001",
    )
    repair.commit(s, first)  # holds and releases the binding lock
    expect(
        refused(lambda: repair.commit(s, second))
        in ("administrator-exists", "concurrent-change"),
        "second refused",
    )
    expect(s.admins == {OTHER} and s.version == 1, "one grant")


@scenario("H4 concurrent repair and ordinary binding change: version re-check refuses")
def _concurrent_edit() -> None:
    s, _report = state("missing")
    prepared = repair.prepare(
        s,
        terminal=True,
        typed=INSTALL,
        username="other",
        loginuid="1000",
    )
    s.version += (
        1  # an unrelated binding change committed in between (no administrator added)
    )
    expect(
        refused(lambda: repair.commit(s, prepared)) == "concurrent-change",
        "concurrent-change",
    )
    expect(not s.admins, "no grant")


def _reseal(row: Disposition, **change: object) -> Disposition:
    """A changed row with a recomputed digest: what a writer could store (D3 limit)."""
    changed = replace(row, **change)  # type: ignore[arg-type]
    return replace(changed, row_digest=changed.computed_digest())


def _corrupt(s: State) -> None:
    s.dispositions[-1] = replace(s.dispositions[-1], condition="ambiguous")


def _forged_condition(s: State) -> None:
    s.dispositions[-1] = _reseal(s.dispositions[-1], condition="ambiguous")


def _foreign(s: State) -> None:
    s.dispositions[-1] = _reseal(s.dispositions[-1], installation="other-installation")


def _old_rule(s: State) -> None:
    s.dispositions[-1] = _reseal(s.dispositions[-1], rule="R15/0")


def _rows(s: State) -> Evidence:
    assert s.evidence is not None
    return s.evidence


def _evidence_added(s: State) -> None:
    _rows(s).events.append(
        r15.EventRow(9, T0, ADMIN, "enrolment-completed", "token-version:1", "success")
    )


for damage, reason, label in (
    (_corrupt, "r15-disposition-invalid", "row edited without its digest"),
    (_forged_condition, "r15-disposition-invalid", "condition the evidence denies"),
    (_foreign, "r15-disposition-foreign", "row of another installation"),
    (_old_rule, "r15-disposition-stale", "row of an older rule version"),
    (_evidence_added, "r15-disposition-stale", "evidence changed since the row"),
):

    def _bad_row(
        damage: Callable[[State], None] = damage, reason: str = reason
    ) -> None:
        s, _report = state("missing")
        damage(s)
        expect(refused(lambda: run_repair(s)) == reason, f"prepare: {reason}")
        expect(not s.admins and s.version == 0, "no change")
        expect(
            s.events == [("administrator-repair-refused", "uid:1000", "", reason)],
            "refusal event",
        )
        s, _report = state("missing")
        prepared = _prepared(s)
        damage(s)
        expect(
            refused(lambda: repair.commit(s, prepared)) == reason, f"commit: {reason}"
        )
        expect(not s.admins and s.version == 0, "no grant at commit")

    scenario(f"D2-D4 {label}: refused at prepare and commit ({reason})")(_bad_row)


@scenario("D1 only the host migration role records; recording binds nobody")
def _writer() -> None:
    s, _report = state("missing")
    before = list(s.dispositions)
    expect(
        refused(lambda: repair.record_disposition(s, role="aegis_app"))
        == "writer-refused",
        "writer-refused",
    )
    expect(s.dispositions == before, "no row added")
    s, _report = state("proven")
    s.admins.clear()
    repair.record_disposition(s, role=MIGRATION_ROLE)
    expect(not s.admins and s.version == 0, "a proven re-evaluation does not bind")


@scenario("D1/D4 stale row: a new host evaluation appends the governing row")
def _re_evaluate() -> None:
    s, _report = state("superseded")
    first = s.dispositions[0]
    _rows(s).events.clear()  # the evidence event is gone
    expect(refused(lambda: run_repair(s)) == "r15-disposition-stale", "stale")
    repair.record_disposition(s, role=MIGRATION_ROLE)
    expect(s.dispositions[0] == first and len(s.dispositions) == 2, "history kept")
    expect(refused(lambda: run_repair(s)) == "granted", "repair after re-evaluation")
    expect(s.events[-1][3] == "evidence=missing#2", "event names the governing row")


@scenario("D1/H4 row superseded between prepare and commit: r15-disposition-changed")
def _superseded_between() -> None:
    s, _report = state("missing")
    prepared = _prepared(s)
    repair.record_disposition(s, role=MIGRATION_ROLE)
    expect(
        refused(lambda: repair.commit(s, prepared)) == "r15-disposition-changed",
        "r15-disposition-changed",
    )
    expect(not s.admins and s.version == 0, "no grant")


@scenario("D2 restore: row and evidence return together and match")
def _restore() -> None:
    s, _report = state("superseded")
    dump = copy.deepcopy(s)
    _rows(s).events.clear()
    repair.record_disposition(s, role=MIGRATION_ROLE)
    expect(refused(lambda: run_repair(dump)) == "granted", "restored database repairs")
    expect(dump.events[-1][3] == "evidence=superseded#1", "the restored row governs")
    mixed, _report = state("superseded")
    mixed.dispositions = list(s.dispositions)  # a newer record kept beside the restore
    expect(
        refused(lambda: run_repair(mixed)) == "r15-disposition-stale",
        "a record from outside the restored database is refused",
    )


@scenario("D4 lifting a restriction is not an evidence change")
def _restriction_not_evidence() -> None:
    s, _report = state("restricted")
    rows = _rows(s)
    rows.accounts[0] = replace(rows.accounts[0], needs_reenrolment=False)
    repair.host_recovery(s, "admin")
    expect(refused(lambda: run_repair(s)) == "administrator-exists", "not stale")


@scenario("D5 no condition can be supplied by the caller")
def _no_caller_condition() -> None:
    parameters = inspect.signature(repair.prepare).parameters
    expect(
        set(parameters) == {"state", "terminal", "typed", "username", "loginuid"},
        "prepare takes no condition or disposition",
    )


for flag in (False, True):

    def _recovery(flag: bool = flag) -> None:
        s, _report = state("missing")
        repair.host_recovery(s, "admin")
        if flag:
            repair.host_recovery(s, "fresh", new_admin=True)
        expect(not s.admins and s.version == 0, "recovery bound nobody")
        expect(
            refused(lambda: run_repair(s)) == "granted",
            "only the repair grants",
        )

    scenario(f"H6 host recovery{' --new-admin' if flag else ''} never grants")(
        _recovery
    )


@scenario("H7 last usable administrator cannot be removed; H8 re-run refused")
def _last_admin() -> None:
    s, _report = state("missing")
    run_repair(s)
    expect(
        refused(lambda: repair.remove_binding(s, OTHER)) == "last-administrator",
        "last-administrator",
    )
    expect(s.admins == {OTHER}, "still bound")
    expect(
        refused(lambda: run_repair(s, username="admin")) == "administrator-exists",
        "re-run refused",
    )


def run_all() -> list[str]:
    problems = []
    for name, fn in SCENARIOS.items():
        try:
            fn()
        except AssertionError as exc:
            problems.append(f"{name}: {exc}")
    return problems


def main() -> int:
    if os.environ.get("AEGIS_REPAIR_MUTATION"):
        problems = run_all()
        print(f"{len(problems)} scenario(s) failed")
        return 1 if problems else 0
    problems = run_all()
    for name in SCENARIOS:
        print(
            ("FAIL " if any(p.startswith(name + ":") for p in problems) else "PASS ")
            + name
        )
    ok = not problems
    for mutation in repair.MUTATIONS:
        out = subprocess.run(
            [
                sys.executable,
                "-X",
                "warn_default_encoding",
                "-W",
                "error::EncodingWarning",
                "-I",
                "-B",
                __file__,
            ],
            env={**os.environ, "AEGIS_REPAIR_MUTATION": mutation},
            capture_output=True,
            text=True,
            check=False,
            encoding="utf-8",
        )
        caught = out.returncode == 1
        print(
            f"{'PASS' if caught else 'FAIL'} mutation {'caught' if caught else 'NOT caught'}: {mutation} ({out.stdout.strip()})"
        )
        ok = ok and caught
    print(
        f"scenarios: {len(SCENARIOS)}; WP-005 repair model check: {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
