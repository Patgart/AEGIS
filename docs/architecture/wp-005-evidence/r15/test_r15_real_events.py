# SPDX-License-Identifier: AGPL-3.0-only
"""R15 on rows written by the real I1-I3c identity code (COORD-20261222-PO-007).

Synthetic accounts on a disposable PostgreSQL database with a synthetic K1 ring. The accounts
are created by enrolment, host recovery ``--new-admin`` and a key ring reset. The test reads
the actual ``identity_securityevent``, ``identity_enrolmentstate`` and ``identity_account``
rows and gives them to ``r15.evaluate``. It shows the following:

- the field mapping (actor, target and time of ``enrolment-completed``, the account's
  ``created_at`` and the row's ``completed_at``) holds on real rows;
- both recovery paths write the same ``host-recovery-completed`` shape, so recovery cannot be
  evidence, and neither recovery path promotes an account;
- the restrictions of a reset are kept.

Not product code; nothing here is a migration.
"""

from __future__ import annotations

import re
import secrets
import shutil
from pathlib import Path

import pytest
import r15
from django.conf import settings

from identity import keyring_reset, recovery
from identity.models import Account, EnrolmentState, SecurityEvent
from identity_tests.conftest import Clock
from identity_tests.support import Admin, Browser, code_at, enrol_admin

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

RECOVERY_TARGET = re.compile(r"^[0-9a-f-]{36}:sessions=[0-9]+$")


def rows() -> tuple[list[r15.EventRow], r15.EnrolmentRow, list[r15.AccountRow]]:
    events = [
        r15.EventRow(int(e.pk), e.occurred_at, e.actor, e.action, e.target, e.outcome)
        for e in SecurityEvent.objects.order_by("id")
    ]
    row = EnrolmentState.objects.get()
    enrolment = r15.EnrolmentRow(row.state, int(row.token_version), row.completed_at)
    accounts = [
        r15.AccountRow(str(a.id), a.created_at, a.is_active, a.needs_reenrolment)
        for a in Account.objects.order_by("created_at")
    ]
    return events, enrolment, accounts


def recover(username: str, clock: Clock, *, new_admin: bool = False) -> None:
    password = "".join(("synthetic", "-r15-", secrets.token_hex(8)))  # synthetic, never a real secret
    prepared = recovery.prepare(username, new_admin=new_admin, display_name="Synthetic")
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, clock()), clock=clock)
    recovery.commit(prepared, clock=clock)
    clock.advance(seconds=31)


def lose_the_only_administrator(admin: Admin) -> None:
    """Synthetic stand-in for a lost authenticator: the enrolled account cannot sign in."""
    Account.objects.filter(username=admin.username).update(needs_reenrolment=True)


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    enrolled = enrol_admin(Browser("192.0.2.1"), view_clock())
    view_clock.advance(seconds=31)
    return enrolled


def test_enrolled_administrator_is_proven_from_real_rows(admin: Admin) -> None:
    events, enrolment, accounts = rows()
    completed = [e for e in events if e.action == "enrolment-completed"]
    account = Account.objects.get(username=admin.username)
    assert len(completed) == 1
    # The mapping the rule relies on, on real rows:
    assert completed[0].actor == str(account.id)
    assert completed[0].target == f"token-version:{enrolment.token_version}"
    assert completed[0].occurred_at == account.created_at == enrolment.completed_at
    report = r15.evaluate(events, enrolment, accounts)
    print("R15 real: enrolment ->", report.condition, report.reasons)
    assert report.proven == str(account.id) and r15.can_act(report, str(account.id))


def test_recovery_paths_write_the_same_shape_and_never_promote(
    admin: Admin, view_clock: Clock
) -> None:
    lose_the_only_administrator(admin)  # --new-admin needs no usable account (D9)
    recover("second-admin", view_clock, new_admin=True)  # creates an account
    recover("second-admin", view_clock)  # ordinary recovery of that account
    recover(admin.username, view_clock)  # ordinary recovery of the enrolled administrator
    events, enrolment, accounts = rows()
    recovered = [e for e in events if e.action == "host-recovery-completed"]
    assert len(recovered) == 3
    shapes = {(e.actor, bool(RECOVERY_TARGET.match(e.target)), e.outcome) for e in recovered}
    assert shapes == {("host", True, "success")}, "a recovery path is distinguishable"
    report = r15.evaluate(events, enrolment, accounts)
    print("R15 real: after recoveries ->", report.condition, report.reasons)
    first = str(Account.objects.get(username=admin.username).id)
    second = str(Account.objects.get(username="second-admin").id)
    assert report.proven == first
    assert set(report.bindings) == {first}
    assert not r15.can_act(report, second)


def test_reset_restrictions_are_kept(admin: Admin, view_clock: Clock) -> None:
    ring = Path(str(getattr(settings, "AEGIS_IDENTITY_KEYRING_DIR")))  # noqa: B009
    shutil.rmtree(ring)
    keyring_reset.run(ring, confirmation=keyring_reset.installation_id())
    events, enrolment, accounts = rows()
    report = r15.evaluate(events, enrolment, accounts)
    print("R15 real: after key ring reset ->", report.condition, report.restricted)
    first = str(Account.objects.get(username=admin.username).id)
    assert report.proven == first and report.restricted == ("needs-reenrolment",)
    assert not r15.can_act(report, first)


def test_lost_enrolment_event_binds_nobody(admin: Admin, view_clock: Clock) -> None:
    """Retention or a damaged store: without the enrolment event nobody is proven, even with
    a recovery history; the result is reported as no administrator."""
    lose_the_only_administrator(admin)
    recover("second-admin", view_clock, new_admin=True)
    SecurityEvent.objects.filter(action="enrolment-completed").delete()
    report = r15.evaluate(*rows())
    print("R15 real: enrolment event lost ->", report.condition, report.reasons)
    assert report.condition == "missing" and report.no_administrator and not report.bindings
