# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I1: enrolment issue, reissue, expiry, completion and rollback (ADR-034 D1/D2).

Acceptance (design section 4, I1 part): AC-02, AC-03, AC-05, AC-06, AC-07 at service level;
AC-04/AC-50 for the I1 code paths (see test_secrets.py). The tests use the real models and
migrations on PostgreSQL. The second-factor step of completion is a labelled test double
(``RecordingSecondFactor``, ``FailingSecondFactor``): the real TOTP and recovery-code
provisioning is I2.
"""

from __future__ import annotations

import secrets
import threading
from datetime import timedelta

import pytest
from django.contrib.auth.hashers import identify_hasher
from django.db import IntegrityError, connections

from identity import enrolment
from identity.enrolment import (
    EnrolmentCompletedError,
    InvalidInputError,
    SetupFailedError,
    SetupUnavailableError,
    token_digest,
)
from identity.models import Account, EnrolmentState, SecurityEvent
from identity_tests.conftest import Clock

pytestmark = pytest.mark.usefixtures("fresh_state")

PASSWORD = "synthetic correct horse battery 7"  # noqa: S105 - synthetic test value


class RecordingSecondFactor:
    """TEST DOUBLE for the I2 second-factor step: records the account it was given."""

    def __init__(self) -> None:
        self.accounts: list[Account] = []

    def provision(self, account: Account) -> None:
        self.accounts.append(account)


class FailingSecondFactor:
    """TEST DOUBLE: fails after the account row exists, inside the completion transaction."""

    def provision(self, account: Account) -> None:
        raise RuntimeError("injected second-factor failure")


class DuplicateAccountSecondFactor:
    """TEST DOUBLE: provokes a database error after the lock (duplicate username insert)."""

    def provision(self, account: Account) -> None:
        Account.objects.create(
            username=account.username, display_name="dup", created_at=account.created_at
        )


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits, as the host generates it


def row() -> EnrolmentState:
    return EnrolmentState.objects.get(singleton=True)


def complete(context: enrolment.SetupContext, clock: Clock, **kw: object) -> Account:
    args: dict[str, object] = {
        "username": "Admin.One",
        "display_name": "First Administrator",
        "password": PASSWORD,
        "second_factor": RecordingSecondFactor(),
        "clock": clock,
    }
    args.update(kw)
    return enrolment.complete(context, **args)  # type: ignore[arg-type]


# ---- issue and reissue -----------------------------------------------------------------


def test_initial_state_is_open_without_token() -> None:
    r = row()
    assert (r.state, r.token_version, r.token_sha256, r.expires_at) == ("open", 0, None, None)
    assert enrolment.state() == "open"


def test_issue_stores_only_the_digest_and_reissue_supersedes(clock: Clock) -> None:
    first, second = new_token(), new_token()
    issued = enrolment.issue(token_digest(first), clock=clock)
    assert issued.token_version == 1
    assert issued.expires_at == clock.now + timedelta(hours=24)
    assert row().token_sha256 == token_digest(first)
    assert enrolment.begin_setup(first, clock=clock).token_version == 1

    assert enrolment.issue(token_digest(second), timedelta(hours=1), clock=clock).token_version == 2
    with pytest.raises(SetupUnavailableError):
        enrolment.begin_setup(first, clock=clock)  # superseded at the reissue commit
    assert enrolment.begin_setup(second, clock=clock).token_version == 2
    events = list(SecurityEvent.objects.order_by("id").values_list("action", "target", "actor"))
    assert events == [
        ("enrolment-token-issued", "token-version:1", "host"),
        ("enrolment-token-issued", "token-version:2", "host"),
    ]


@pytest.mark.parametrize(
    ("digest", "ttl"),
    [
        ("A" * 64, timedelta(hours=24)),  # uppercase
        ("0" * 63, timedelta(hours=24)),
        ("not-a-digest", timedelta(hours=24)),
        ("0" * 64, timedelta(minutes=59)),
        ("0" * 64, timedelta(hours=72, seconds=1)),
    ],
)
def test_issue_validates_digest_and_lifetime(digest: str, ttl: timedelta, clock: Clock) -> None:
    with pytest.raises(ValueError):
        enrolment.issue(digest, ttl, clock=clock)
    assert row().token_version == 0


def test_wrong_tokens_get_the_same_refusal(clock: Clock) -> None:
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    for wrong in ("", token[:-1], token + "x", token_digest(token), new_token(), "x" * 129):
        with pytest.raises(SetupUnavailableError) as info:
            enrolment.begin_setup(wrong, clock=clock)
        assert str(info.value) == ""  # no reason disclosed


# ---- expiry (controlled clock) ---------------------------------------------------------


def test_token_expiry_refuses_begin_and_completion(clock: Clock) -> None:
    token = new_token()
    enrolment.issue(token_digest(token), timedelta(hours=1), clock=clock)
    clock.advance(minutes=50)
    context = enrolment.begin_setup(token, clock=clock)
    assert context.expires_at == clock.now + timedelta(minutes=10)  # capped by token expiry
    clock.advance(minutes=10)  # exactly at expiry: refused
    with pytest.raises(SetupUnavailableError):
        enrolment.begin_setup(token, clock=clock)
    with pytest.raises(SetupUnavailableError):
        complete(context, clock)
    assert Account.objects.count() == 0
    assert row().state == "open"


def test_setup_context_expires_after_15_minutes(clock: Clock) -> None:
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    context = enrolment.begin_setup(token, clock=clock)
    clock.advance(minutes=15)
    with pytest.raises(SetupUnavailableError):
        complete(context, clock)
    fresh = enrolment.begin_setup(token, clock=clock)  # the token itself is still valid
    assert complete(fresh, clock).username == "admin.one"


# ---- completion ------------------------------------------------------------------------


def test_completion_creates_one_administrator_and_closes_enrolment(clock: Clock) -> None:
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    context = enrolment.begin_setup(token, clock=clock)
    double = RecordingSecondFactor()
    account = complete(context, clock, second_factor=double)

    assert double.accounts == [account]
    stored = Account.objects.get()
    assert (stored.username, stored.display_name, stored.is_active) == (
        "admin.one",
        "First Administrator",
        True,
    )
    assert (stored.credential_version, stored.failed_streak, stored.needs_reenrolment) == (
        1,
        0,
        False,
    )
    assert identify_hasher(stored.password).algorithm == "pbkdf2_sha256"
    assert stored.check_password(PASSWORD)
    r = row()
    assert (r.state, r.token_sha256, r.expires_at, r.completed_at) == (
        "completed",
        None,
        None,
        clock.now,
    )
    assert enrolment.state() == "completed"
    # AC-05: setup does not reopen; the token and any new token are refused.
    with pytest.raises(SetupUnavailableError):
        enrolment.begin_setup(token, clock=clock)
    with pytest.raises(EnrolmentCompletedError):
        enrolment.issue(token_digest(new_token()), clock=clock)
    assert row().token_version == 1
    actions = list(SecurityEvent.objects.order_by("id").values_list("action", "outcome", "actor"))
    assert actions == [
        ("enrolment-token-issued", "success", "host"),
        ("enrolment-completed", "success", str(account.id)),
        ("enrolment-issue-refused", "refused", "host"),
    ]


def test_superseded_context_is_refused_after_reissue(clock: Clock) -> None:
    first, second = new_token(), new_token()
    enrolment.issue(token_digest(first), clock=clock)
    old_context = enrolment.begin_setup(first, clock=clock)
    enrolment.issue(token_digest(second), clock=clock)
    with pytest.raises(SetupUnavailableError) as info:
        complete(old_context, clock)  # the context of the superseded version
    assert type(info.value) is SetupUnavailableError  # a refusal, not a failure
    assert Account.objects.count() == 0
    assert complete(enrolment.begin_setup(second, clock=clock), clock)


@pytest.mark.parametrize(
    ("double", "expected"),
    [
        (FailingSecondFactor(), SetupFailedError),
        (DuplicateAccountSecondFactor(), SetupFailedError),
    ],
)
def test_failure_after_the_lock_rolls_back_everything(
    clock: Clock, double: object, expected: type[Exception]
) -> None:
    """AC-07: nothing is consumed; the same token stays valid and completes afterwards."""
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    before = row()
    context = enrolment.begin_setup(token, clock=clock)
    with pytest.raises(expected):
        complete(context, clock, second_factor=double)
    after = row()
    assert Account.objects.count() == 0
    assert (after.state, after.token_version, after.token_sha256, after.expires_at) == (
        before.state,
        before.token_version,
        before.token_sha256,
        before.expires_at,
    )
    assert SecurityEvent.objects.filter(action="enrolment-completion-failed").count() == 1
    assert complete(context, clock).username == "admin.one"


@pytest.mark.parametrize(
    ("field", "kwargs"),
    [
        ("username", {"username": "bad name"}),
        ("username", {"username": ""}),
        ("username", {"username": "x" * 65}),
        ("username", {"username": "-leading"}),
        ("username", {"username": " admin"}),
        ("username", {"username": "ädmin"}),  # ASCII only
        ("username", {"username": "\uff41dmin"}),  # fullwidth, not normalised into ASCII
        ("display_name", {"display_name": "   "}),
        ("display_name", {"display_name": "bell\x07"}),
        ("display_name", {"display_name": "d" * 151}),
        ("password", {"password": "short pw 1"}),
        ("password", {"password": "eleven char"}),  # 11 characters
        ("password", {"password": "password1234"}),  # common password
        ("password", {"password": "admin.one.admin"}),  # similar to the username
        ("password", {"password": "p" * 257}),
    ],
)
def test_policy_refusals_change_nothing(clock: Clock, field: str, kwargs: dict[str, str]) -> None:
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    context = enrolment.begin_setup(token, clock=clock)
    with pytest.raises(InvalidInputError) as info:
        complete(context, clock, **kwargs)
    assert info.value.field == field
    assert Account.objects.count() == 0 and row().state == "open"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"username": "a" * 64},
        {"display_name": "d" * 150},
        {"password": "q7#Vt2!" + "x" * 249},  # 256 characters
        {"password": "q7#Vt2!mZ9pL"},  # 12 characters
    ],
)
def test_policy_upper_and_lower_bounds_are_accepted(clock: Clock, kwargs: dict[str, str]) -> None:
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    account = complete(enrolment.begin_setup(token, clock=clock), clock, **kwargs)
    if "password" in kwargs:
        assert account.check_password(kwargs["password"])
    assert row().state == "completed"


def test_username_is_folded_and_unique_case_insensitively(clock: Clock) -> None:
    assert enrolment.normalise_username("ADMIN.One") == "admin.one"
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    complete(enrolment.begin_setup(token, clock=clock), clock)
    assert Account.objects.get_by_natural_key("Admin.ONE").username == "admin.one"


def test_database_constraints_hold_without_the_service() -> None:
    with pytest.raises(IntegrityError):
        EnrolmentState.objects.filter(singleton=True).update(state="completed")  # no time
    connections["default"].close()
    with pytest.raises(IntegrityError):
        EnrolmentState.objects.create(singleton=False)


# ---- concurrency (AC-03, AC-06) --------------------------------------------------------


def _run_parallel(targets: list[threading.Thread]) -> None:
    for t in targets:
        t.start()
    for t in targets:
        t.join(timeout=60)
        assert not t.is_alive()


@pytest.mark.parametrize("round_no", range(5))
def test_concurrent_completions_create_exactly_one_administrator(round_no: int) -> None:
    """16 completers with the same valid context start at a barrier: one wins."""
    clock = Clock()
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    context = enrolment.begin_setup(token, clock=clock)
    barrier = threading.Barrier(16)
    results: list[str] = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        try:
            barrier.wait()
            complete(context, clock, username=f"admin{i}")
            outcome = "enrolled"
        except SetupUnavailableError:
            outcome = "refused"
        finally:
            connections.close_all()
        with lock:
            results.append(outcome)

    _run_parallel([threading.Thread(target=worker, args=(i,)) for i in range(16)])
    assert sorted(results) == ["enrolled"] + ["refused"] * 15
    assert Account.objects.count() == 1
    assert row().state == "completed" and row().token_sha256 is None


@pytest.mark.parametrize("round_no", range(10))
def test_reissue_racing_completion_never_accepts_a_superseded_token(round_no: int) -> None:
    """Randomised: completers hold the version-1 token while reissuers replace it."""
    clock = Clock()
    first = new_token()
    enrolment.issue(token_digest(first), clock=clock)
    context = enrolment.begin_setup(first, clock=clock)
    barrier = threading.Barrier(8)
    issued: list[str] = []
    winners: list[int] = []
    lock = threading.Lock()

    def completer(i: int) -> None:
        try:
            barrier.wait()
            complete(context, clock, username=f"admin{i}")
            with lock:
                winners.append(i)
        except SetupUnavailableError:
            pass
        finally:
            connections.close_all()

    def reissuer() -> None:
        token = new_token()
        try:
            barrier.wait()
            enrolment.issue(token_digest(token), clock=clock)
            with lock:
                issued.append(token)
        except EnrolmentCompletedError:
            pass
        finally:
            connections.close_all()

    threads = [threading.Thread(target=completer, args=(i,)) for i in range(5)]
    threads += [threading.Thread(target=reissuer) for _ in range(3)]
    _run_parallel(threads)
    r = row()
    assert len(winners) <= 1
    assert Account.objects.count() == len(winners)
    if winners:
        # The winner held the version-1 token, so it committed before every reissue; the
        # reissues after it were refused, and no token remains valid.
        assert (r.state, r.token_version, r.token_sha256) == ("completed", 1, None)
        assert issued == []
    else:
        assert r.state == "open" and r.token_version == 1 + len(issued) and issued
        for token in [*issued[:-1], first]:
            assert r.token_sha256 != token_digest(token)
        assert r.token_sha256 == token_digest(issued[-1])


def test_reissue_waits_for_an_in_flight_completion_and_is_then_refused(clock: Clock) -> None:
    """Deterministic AC-06: the reissue queues on the row lock and finds ``completed``."""
    token = new_token()
    enrolment.issue(token_digest(token), clock=clock)
    context = enrolment.begin_setup(token, clock=clock)
    holding, release = threading.Event(), threading.Event()
    outcome: dict[str, object] = {}

    class Blocking:
        """TEST DOUBLE: keeps the completion transaction open after the account insert."""

        def provision(self, account: Account) -> None:
            holding.set()
            release.wait(30)

    def completer() -> None:
        try:
            outcome["account"] = complete(context, clock, second_factor=Blocking())
        finally:
            connections.close_all()

    def reissuer() -> None:
        holding.wait(30)
        try:
            enrolment.issue(token_digest(new_token()), clock=clock)
            outcome["reissue"] = "issued"
        except EnrolmentCompletedError:
            outcome["reissue"] = "refused"
        finally:
            connections.close_all()

    c, r_thread = threading.Thread(target=completer), threading.Thread(target=reissuer)
    c.start()
    r_thread.start()
    holding.wait(30)
    r_thread.join(timeout=1.0)
    assert r_thread.is_alive()  # blocked on the enrolment row lock
    release.set()
    c.join(30)
    r_thread.join(30)
    assert outcome["reissue"] == "refused" and isinstance(outcome["account"], Account)
    final = row()
    assert (final.state, final.token_version, final.token_sha256) == ("completed", 1, None)
