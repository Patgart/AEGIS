# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3a, F-053 (COORD-20261221-PO-008, DEC-029): the result of an unacknowledged
recovery commit is established for exactly that attempt, or reported as unknown.

``identity.recovery.reconcile`` correlates success through the attempt reference (stored in
the ``request_id`` of the attempt's own events) and the PostgreSQL transaction id of its
commit (``pg_xact_status``, which reads the commit log rather than a snapshot), and waits
with a bound for that transaction to settle. Each test overlaps transactions on independent
PostgreSQL connections (one per thread) and asserts the command's lines and exit codes
(``identity.recover._reconcile`` and ``_check``), the security events, and the credentials.
Synthetic data only.
"""

from __future__ import annotations

import threading
from typing import Any

import psycopg
import pytest
from django.db import OperationalError, connection, transaction
from django.utils import timezone
from psycopg.conninfo import make_conninfo

from identity import keyring, recover, recovery
from identity.models import Account, EnrolmentState, SecurityEvent, TotpDevice
from identity_tests.conftest import Clock
from identity_tests.support import Admin, code_at, db_conninfo
from identity_tests.test_recovery import (
    admin,  # noqa: F401 - fixture
    ready,
    run,
    snapshot,
    wait_for_lock_waiter,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

UNCERTAIN = "commit-not-acknowledged"


def events(action: str) -> list[tuple[str, str]]:
    return list(
        SecurityEvent.objects.filter(action=action)
        .order_by("occurred_at", "id")
        .values_list("target", "request_id")
    )


def active_secret(username: str) -> bytes:
    account = Account.objects.get(username=username)
    device = TotpDevice.objects.get(account=account, state="active")
    return keyring.open_sealed(keyring.load(), "totp", str(account.id), device.sealed_secret)


def terminate(pid: int) -> None:
    with psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True) as other:
        other.execute("SELECT pg_terminate_backend(%s)", [pid])


class Held:
    """``before_commit`` hook: the attempt's transaction is complete but not committed; the
    test decides when it may go on and can disconnect it meanwhile."""

    def __init__(self) -> None:
        self.inside = threading.Event()
        self.release = threading.Event()
        self.pid = 0

    def __call__(self) -> None:
        self.pid = connection.connection.info.backend_pid
        self.inside.set()
        assert self.release.wait(30)


def commit_in_thread(
    prepared: recovery.Prepared, clock: Clock, outcome: dict[str, Any], key: str
) -> threading.Thread:
    return run(lambda: recovery.commit(prepared, clock=clock), outcome, key)


def names(outcome: dict[str, Any]) -> dict[str, str]:
    # Type names only: outcomes may hold synthetic secrets (F-052 diagnostics rule).
    return {key: type(value).__name__ for key, value in outcome.items()}


def cli_reconcile(
    prepared: recovery.Prepared, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    status = recover._reconcile(prepared, UNCERTAIN)
    return status, capsys.readouterr().out


def cli_check(
    username: str, reference: recovery.Reference, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    status = recover._check(username, reference)
    return status, capsys.readouterr().out


def assert_unknown_output(out: str, prepared: recovery.Prepared) -> None:
    assert f"outcome: unknown ({UNCERTAIN}; attempt reference: {prepared.reference})" in out
    assert "Do not run recovery again yet" in out
    assert f"--check {prepared.reference}" in out
    assert "not changed" not in out and "recovered" not in out


# --- overlapping attempts that share a starting version -------------------------------------


def test_rolled_back_attempt_is_not_confirmed_by_an_overlapping_one(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A holds the account and is disconnected at its commit; B, prepared from the same
    version after A began, waits for the lock and then completes. A is not changed, B is
    recovered; neither is confirmed by the other's evidence."""
    a = ready(admin.username, view_clock)
    view_clock.advance(seconds=1)
    b = ready(admin.username, view_clock)
    assert a.credential_version == b.credential_version
    held = Held()
    outcome: dict[str, Any] = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", held)
        first = commit_in_thread(a, view_clock, outcome, "a")
        assert held.inside.wait(30)
        patch.setattr(recovery, "before_commit", None)
        second = commit_in_thread(b, view_clock, outcome, "b")
        assert wait_for_lock_waiter(), "B did not wait for A's account lock"
        terminate(held.pid)
        second.join(30)
        held.release.set()
        first.join(30)
    assert names(outcome) == {"a": "RecoveryUncertainError", "b": "Result"}
    assert a.reference is not None and b.reference is not None
    assert a.reference.xid != b.reference.xid
    assert recovery.reconcile(a.reference, admin.username).status == "not-changed"
    status, out = cli_reconcile(a, capsys)
    assert status == 1 and "outcome: not changed (database-error)" in out
    assert events("host-recovery-aborted") == [("database-error", a.attempt)]
    status, out = cli_check(admin.username, b.reference, capsys)
    assert status == 0 and "check: recovered (credential version 2; sessions revoked" in out
    status, out = cli_check(admin.username, a.reference, capsys)
    assert status == 1 and "check: not changed" in out
    completed = events("host-recovery-completed")
    assert [attempt for _, attempt in completed] == [b.attempt]
    found = active_secret(admin.username) == b.secret
    assert found, "credentials are not B's"


def test_committed_attempt_is_confirmed_and_the_overlapping_one_refused(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    a = ready(admin.username, view_clock)
    b = ready(admin.username, view_clock)
    held = Held()
    outcome: dict[str, Any] = {}

    def lost_ack() -> None:
        held()

        def raise_after_commit() -> None:
            raise OperationalError("synthetic: acknowledgement lost")

        transaction.on_commit(raise_after_commit)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", lost_ack)
        first = commit_in_thread(a, view_clock, outcome, "a")
        assert held.inside.wait(30)
        patch.setattr(recovery, "before_commit", None)
        second = commit_in_thread(b, view_clock, outcome, "b")
        assert wait_for_lock_waiter(), "B did not wait for A's account lock"
        held.release.set()
        first.join(30)
        second.join(30)
    assert names(outcome) == {"a": "RecoveryUncertainError", "b": "RecoveryAbortedError"}
    assert outcome["b"].reason == "account-changed"
    assert a.reference is not None
    status, out = cli_reconcile(a, capsys)
    assert status == 0 and "outcome: recovered; sessions revoked at commit: 0" in out
    assert events("host-recovery-aborted") == []
    found = active_secret(admin.username) == a.secret
    assert found, "credentials are not A's"


# --- delayed commit and delayed rollback ------------------------------------------------------


def test_unsettled_commit_is_unknown_then_confirmed_once_committed(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = snapshot()
    a = ready(admin.username, view_clock)
    held = Held()
    outcome: dict[str, Any] = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", held)
        patch.setattr(recovery, "SETTLE_WAIT", 0.5)
        first = commit_in_thread(a, view_clock, outcome, "a")
        assert held.inside.wait(30)
        assert a.reference is not None
        status, out = cli_reconcile(a, capsys)  # still in progress at the bound
        assert status == 3
        assert_unknown_output(out, a)
        status, out = cli_check(admin.username, a.reference, capsys)
        assert status == 3 and "check: unknown (still-in-progress)" in out
        assert snapshot() == before  # nothing visible yet
        waiting: dict[str, Any] = {}
        patch.setattr(recovery, "SETTLE_WAIT", 20.0)
        ref = a.reference
        checker = run(lambda: recovery.reconcile(ref, admin.username), waiting, "c")
        held.release.set()
        first.join(30)
        checker.join(30)
    assert names(outcome) == {"a": "Result"}
    assert (waiting["c"].status, waiting["c"].credential_version) == ("recovered", 2)
    assert events("host-recovery-aborted") == []  # no false abort while unknown


def test_unsettled_rollback_is_unknown_then_not_changed_once_aborted(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = snapshot()
    a = ready(admin.username, view_clock)
    held = Held()
    outcome: dict[str, Any] = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", held)
        first = commit_in_thread(a, view_clock, outcome, "a")
        assert held.inside.wait(30)
        assert a.reference is not None
        quick = recovery.reconcile(a.reference, admin.username, wait=0.3)
        assert (quick.status, quick.cause) == ("unknown", "still-in-progress")
        waiting: dict[str, Any] = {}
        ref = a.reference
        checker = run(lambda: recovery.reconcile(ref, admin.username, wait=20.0), waiting, "c")
        terminate(held.pid)
        checker.join(30)
        held.release.set()
        first.join(30)
    assert names(outcome) == {"a": "RecoveryUncertainError"}
    assert waiting["c"].status == "not-changed"
    assert snapshot() == before
    status, out = cli_reconcile(a, capsys)
    assert status == 1 and "outcome: not changed (database-error)" in out
    assert events("host-recovery-aborted") == [("database-error", a.attempt)]


# --- new administrator, missing evidence, later change, unavailable database ------------------


def test_new_admin_after_a_lost_acknowledgement_is_confirmed(
    view_clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    EnrolmentState.objects.update(state=EnrolmentState.COMPLETED, completed_at=timezone.now())
    prepared = recovery.prepare("rescue", new_admin=True, clock=view_clock)
    password = "synthetic-new-admin-" + "k" * 8
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, view_clock()), clock=view_clock)

    def lost_ack() -> None:
        def raise_after_commit() -> None:
            raise OperationalError("synthetic: acknowledgement lost")

        transaction.on_commit(raise_after_commit)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", lost_ack)
        with pytest.raises(recovery.RecoveryUncertainError):
            recovery.commit(prepared, clock=view_clock)
    assert prepared.reference is not None and prepared.reference.version_before == 0
    status, out = cli_reconcile(prepared, capsys)
    assert status == 0 and "outcome: recovered; sessions revoked at commit: 0" in out
    status, out = cli_check("rescue", prepared.reference, capsys)
    assert status == 0 and "check: recovered (credential version 1; " in out
    created = Account.objects.get(username="rescue")
    works = created.check_password(password)
    assert works and created.credential_version == 1
    assert events("host-recovery-aborted") == []


def test_committed_attempt_without_its_evidence_is_unknown(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A committed transaction alone does not prove this attempt's result."""
    a = ready(admin.username, view_clock)
    recovery.commit(a, clock=view_clock)
    SecurityEvent.objects.filter(request_id=a.attempt).delete()  # simulate lost evidence
    assert a.reference is not None
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "SETTLE_WAIT", 0.5)
        status, out = cli_reconcile(a, capsys)
        assert status == 3
        assert_unknown_output(out, a)
        status, out = cli_check(admin.username, a.reference, capsys)
    assert status == 3 and "check: unknown (missing-evidence)" in out
    assert events("host-recovery-aborted") == []


def test_subsequent_change_is_reported_as_superseded(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = ready(admin.username, view_clock)
    recovery.commit(first, clock=view_clock)
    view_clock.advance(seconds=31)
    second = ready(admin.username, view_clock)
    recovery.commit(second, clock=view_clock)
    assert first.reference is not None and second.reference is not None
    status, out = cli_check(admin.username, first.reference, capsys)
    assert status == 4
    assert "check: recovered, then changed again (credential version now 3; " in out
    assert "no longer current" in out
    status, out = cli_check(admin.username, second.reference, capsys)
    assert status == 0 and "check: recovered (credential version 3; " in out


def test_reference_of_another_account_is_unknown(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    a = ready(admin.username, view_clock)
    recovery.commit(a, clock=view_clock)
    assert a.reference is not None
    status, out = cli_check("someone-else", a.reference, capsys)
    assert status == 3 and "check: unknown (other-account)" in out


@pytest.mark.parametrize("where", ["automatic", "check"])
def test_unavailable_database_is_unknown_and_records_nothing(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
    where: str,
) -> None:
    a = ready(admin.username, view_clock)
    recovery.commit(a, clock=view_clock)
    assert a.reference is not None
    events_before = SecurityEvent.objects.count()

    def unreachable(*args: Any, **kwargs: Any) -> Any:
        raise OperationalError("synthetic: database unreachable")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "_xact_status", unreachable)
        if where == "automatic":
            status, out = cli_reconcile(a, capsys)
            assert status == 3
            assert_unknown_output(out, a)
        else:
            status, out = cli_check(admin.username, a.reference, capsys)
            assert status == 3
            assert "check: unknown (database unavailable: OperationalError)" in out
    assert SecurityEvent.objects.count() == events_before  # no abort, nothing appended


# --- prior event readability -----------------------------------------------------------------


def test_events_written_before_attempt_references_stay_readable_and_confirm_nothing(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
) -> None:
    """A DEV-047/048 completion event (no attempt reference) for the same account and
    version step does not confirm a rolled-back attempt; its target still parses."""
    account = Account.objects.get(username=admin.username)
    SecurityEvent.objects.create(
        occurred_at=view_clock(),
        actor="host",
        action=SecurityEvent.Action.HOST_RECOVERY_COMPLETED,
        target=f"{account.id}:sessions=2",
        outcome=SecurityEvent.Outcome.SUCCESS,
    )
    SecurityEvent.objects.create(
        occurred_at=view_clock(),
        actor="host",
        action=SecurityEvent.Action.HOST_RECOVERY_ABORTED,
        target="interrupted",
        outcome=SecurityEvent.Outcome.REFUSED,
    )
    a = ready(admin.username, view_clock)

    def disconnect() -> None:
        terminate(connection.connection.info.backend_pid)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", disconnect)
        with pytest.raises(recovery.RecoveryUncertainError):
            recovery.commit(a, clock=view_clock)
    assert a.reference is not None
    assert recovery.reconcile(a.reference, admin.username).status == "not-changed"
    legacy = SecurityEvent.objects.get(action="host-recovery-completed")
    assert recovery._parse_target(legacy.target) == (str(account.id), 2)
    assert legacy.request_id == ""


def test_reference_round_trip_and_bounds() -> None:
    reference = recovery.Reference(recovery.new_attempt(), 18446744073709551615, 7)
    assert recovery.Reference.parse(str(reference)) == reference
    assert len(reference.attempt) <= 64  # fits the bounded request_id field
    for bad in ["", "1", "hr1-xyz.1.1", f"{reference.attempt}.0.1", f"{reference.attempt}.1"]:
        with pytest.raises(ValueError):
            recovery.Reference.parse(bad)


# --- PO-010 follow-up: transaction status no longer kept (NULL) ------------------------------


@pytest.mark.parametrize("evidence", [True, False])
def test_expired_transaction_status_is_decided_by_the_attempt_event_alone(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    capsys: pytest.CaptureFixture[str],
    evidence: bool,
) -> None:
    """``pg_xact_status`` is NULL once the transaction is older than the commit log kept:
    the attempt's own completion event is positive evidence; without it the result stays
    unknown (never "not changed")."""
    a = ready(admin.username, view_clock)
    recovery.commit(a, clock=view_clock)
    assert a.reference is not None
    if not evidence:
        SecurityEvent.objects.filter(request_id=a.attempt).delete()
    events_before = SecurityEvent.objects.count()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "_xact_status", lambda xid: None)
        check = recovery.reconcile(a.reference, admin.username, wait=0.2)
        status, out = cli_check(admin.username, a.reference, capsys)
        auto, auto_out = cli_reconcile(a, capsys)
    if evidence:
        assert (check.status, check.credential_version) == ("recovered", 2)
        assert status == 0 and "check: recovered (credential version 2; " in out
        assert auto == 0 and "outcome: recovered; sessions revoked at commit: 0" in auto_out
    else:
        assert (check.status, check.cause) == ("unknown", "status-unavailable")
        assert status == 3 and "check: unknown (status-unavailable)" in out
        assert auto == 3
        assert_unknown_output(auto_out, a)
    assert SecurityEvent.objects.count() == events_before  # no abort written either way
