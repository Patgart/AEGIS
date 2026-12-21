# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3a, F-055 (COORD-20261221-PO-008): account-first lock order for the second factor.

Host recovery locks the account row (``FOR UPDATE``) and then replaces the TOTP device, the
recovery codes, the sessions and the pending contexts of the account. The second-factor step
must take the account row first as well, and in a mode that already covers its own later
write to the account (``failed_streak``), so that neither recovery nor a second sign-in of
the same account can form a lock cycle with it.

Every test overlaps two transactions on independent PostgreSQL connections (one per thread),
observes the wait in ``pg_locks`` and bounds every wait. Expected in each case: no database
error reaches the caller, no stale session survives a recovery, and a factor is consumed at
most once. Admission runs before the credential transaction and holds no credential lock.
Synthetic data only.
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from typing import Any

import pytest

from identity import recovery, signin
from identity.enrolment import Origin
from identity.models import Account, PendingSecondFactor, RecoveryCode, SessionRecord
from identity_tests.conftest import Clock
from identity_tests.support import Admin, code_at
from identity_tests.test_recovery import (
    admin,  # noqa: F401 - fixture
    assert_recovered_state,
    ready,
    run,
    wait_for_lock_waiter,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

FACTORS = ["totp", "recovery-code"]


def context(who: Admin, clock: Clock, address: str) -> PendingSecondFactor:
    return signin.password_step(
        who.username, who.password, address=address, clock=clock, origin=Origin()
    )


def second_factor(
    pending: PendingSecondFactor,
    who: Admin,
    clock: Clock,
    factor: str,
    address: str,
    *,
    recovery_code: str | None = None,
) -> Callable[[], Any]:
    def create_session(verified: signin.Verified) -> None:
        signin.register_session(
            verified.account,
            "synthetic-session-key-" + secrets.token_hex(8),
            verified.level,
            now=clock(),
            address=address,
            agent="other",
        )

    def step() -> Any:
        return signin.second_factor_step(
            str(pending.id),
            totp_code=code_at(who.secret, clock()) if factor == "totp" else None,
            recovery_code=(recovery_code or who.recovery_codes[0])
            if factor == "recovery-code"
            else None,
            address=address,
            clock=clock,
            origin=Origin(),
            create_session=create_session,
        )

    return step


class Hold:
    """Pause the first call of a wrapped function after it returned, inside its transaction."""

    def __init__(self, original: Callable[..., Any]) -> None:
        self.original = original
        self.inside = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        result = self.original(*args, **kwargs)
        with self._lock:
            self.calls += 1
            first = self.calls == 1
        if first:
            self.inside.set()
            assert self.release.wait(30)
        return result


def factor_function(factor: str) -> str:
    return "_verify_totp" if factor == "totp" else "_redeem_recovery"


def outcome_names(outcome: dict[str, Any]) -> dict[str, str]:
    # Type names only: outcomes may hold synthetic secrets (F-052 diagnostics rule).
    return {key: type(value).__name__ for key, value in outcome.items()}


def used_codes(account_id: str) -> int:
    return RecoveryCode.objects.filter(account_id=account_id).exclude(used_at=None).count()


@pytest.mark.parametrize("factor", FACTORS)
def test_second_factor_holding_its_factor_then_recovery_both_finish(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    factor: str,
) -> None:
    """Order 1: the sign-in has verified its factor (row locked) when recovery starts."""
    pending = context(admin, view_clock, "192.0.2.110")
    prepared = ready(admin.username, view_clock)
    account_id = str(Account.objects.get(username=admin.username).id)
    name = factor_function(factor)
    hold = Hold(getattr(signin, name))
    outcome: dict[str, Any] = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(signin, name, hold)
        first = run(
            second_factor(pending, admin, view_clock, factor, "192.0.2.110"), outcome, "sign-in"
        )
        assert hold.inside.wait(30)
        second = run(lambda: recovery.commit(prepared, clock=view_clock), outcome, "recovery")
        assert wait_for_lock_waiter(), "recovery did not wait for the sign-in transaction"
        hold.release.set()
        first.join(30)
        second.join(30)
    assert not first.is_alive() and not second.is_alive()
    assert outcome_names(outcome) == {"sign-in": "Verified", "recovery": "Result"}
    assert outcome["recovery"].sessions_revoked == 1  # the session of this sign-in
    assert_recovered_state(prepared, account_id)  # no stale session, recovered factor intact
    assert used_codes(account_id) == 0  # the old used code was replaced with the rest


@pytest.mark.parametrize("factor", FACTORS)
def test_recovery_holding_its_commit_then_second_factor_is_refused(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    factor: str,
) -> None:
    """Order 2: recovery holds the account when the sign-in's transaction starts."""
    pending = context(admin, view_clock, "192.0.2.111")
    prepared = ready(admin.username, view_clock)
    account_id = str(Account.objects.get(username=admin.username).id)
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold() -> None:
        inside.set()
        assert release.wait(30)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", hold)
        first = run(lambda: recovery.commit(prepared, clock=view_clock), outcome, "recovery")
        assert inside.wait(30)
        second = run(
            second_factor(pending, admin, view_clock, factor, "192.0.2.111"), outcome, "sign-in"
        )
        assert wait_for_lock_waiter(), "the sign-in did not wait for the recovery transaction"
        release.set()
        first.join(30)
        second.join(30)
    assert not first.is_alive() and not second.is_alive()
    assert outcome_names(outcome) == {
        "recovery": "Result",
        "sign-in": "InvalidCredentialsError",
    }
    assert_recovered_state(prepared, account_id)
    assert used_codes(account_id) == 0  # nothing consumed by the refused sign-in


@pytest.mark.parametrize("factor", FACTORS)
def test_two_sign_ins_with_the_same_factor_consume_it_once(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    factor: str,
) -> None:
    """Two contexts of one account, the same TOTP code or recovery code, overlapping."""
    one = context(admin, view_clock, "192.0.2.112")
    two = context(admin, view_clock, "192.0.2.113")
    account_id = str(Account.objects.get(username=admin.username).id)
    name = factor_function(factor)
    hold = Hold(getattr(signin, name))
    outcome: dict[str, Any] = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(signin, name, hold)
        first = run(second_factor(one, admin, view_clock, factor, "192.0.2.112"), outcome, "one")
        assert hold.inside.wait(30)
        second = run(second_factor(two, admin, view_clock, factor, "192.0.2.113"), outcome, "two")
        assert wait_for_lock_waiter(), "the second sign-in did not wait for the first"
        hold.release.set()
        first.join(30)
        second.join(30)
    assert not first.is_alive() and not second.is_alive()
    assert outcome_names(outcome) == {"one": "Verified", "two": "InvalidCredentialsError"}
    assert SessionRecord.objects.filter(account_id=account_id).count() == 1
    expected_used = 1 if factor == "recovery-code" else 0
    assert used_codes(account_id) == expected_used


def test_two_sign_ins_with_different_recovery_codes_both_finish(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
) -> None:
    """Subsequent writes: both steps reset ``failed_streak`` on the account row. With a shared
    lock taken first and the write afterwards, two steps could each wait for the other."""
    one = context(admin, view_clock, "192.0.2.114")
    two = context(admin, view_clock, "192.0.2.115")
    account_id = str(Account.objects.get(username=admin.username).id)
    hold = Hold(signin._credentials_unchanged)
    outcome: dict[str, Any] = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(signin, "_credentials_unchanged", hold)
        first = run(
            second_factor(
                one,
                admin,
                view_clock,
                "recovery-code",
                "192.0.2.114",
                recovery_code=admin.recovery_codes[1],
            ),
            outcome,
            "one",
        )
        assert hold.inside.wait(30)
        second = run(
            second_factor(
                two,
                admin,
                view_clock,
                "recovery-code",
                "192.0.2.115",
                recovery_code=admin.recovery_codes[2],
            ),
            outcome,
            "two",
        )
        assert wait_for_lock_waiter(), "the second sign-in did not wait for the first"
        hold.release.set()
        first.join(30)
        second.join(30)
    assert not first.is_alive() and not second.is_alive()
    assert outcome_names(outcome) == {"one": "Verified", "two": "Verified"}
    assert SessionRecord.objects.filter(account_id=account_id).count() == 2
    assert used_codes(account_id) == 2
    assert Account.objects.get(id=account_id).failed_streak == 0
