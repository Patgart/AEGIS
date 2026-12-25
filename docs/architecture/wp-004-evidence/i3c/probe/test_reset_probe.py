# SPDX-License-Identifier: AGPL-3.0-only
"""DISPOSABLE PROBE (WP-004 I3c discovery, COORD-20261221-PO-012): the proposed host-only key
ring reset (``reset_model``) against the accepted I1-I3b internal identity package, real K1
(synthetic keys), PostgreSQL and the internal HTTP views. Synthetic data only. Not product
code and not part of the identity test suite.

Scenario ids (README): K1 usable ring refused; K2 missing ring end to end; K3 interruption at
every fault point with fail-closed restart and retry; K4 unknown commit result; K5 mismatched
ring; K6 matched and mismatched restore; K7 concurrent sign-in; K8 concurrent host recovery
and the recovery guard; K9 stale worker; K10 repeated run.
"""

from __future__ import annotations

import secrets
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import reset_model
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection

from identity import keyring, recovery, signin
from identity.enrolment import Origin
from identity.models import (
    Account,
    PendingSecondFactor,
    RecoveryCode,
    SecurityEvent,
    SessionRecord,
    TotpDevice,
)
from identity_tests.conftest import Clock
from identity_tests.support import Admin, Browser, code_at, db_conninfo, enrol_admin, make_ring

pytestmark = pytest.mark.usefixtures("reset_events", "key_ring")

ME = "/api/v1/session"


# --- helpers --------------------------------------------------------------------------------


def ring_path() -> Path:
    return Path(settings.AEGIS_IDENTITY_KEYRING_DIR)


def sign_in(browser: Browser, username: str, password: str, **second: str) -> tuple[int, int]:
    """(password-step status, second-step status or 0)."""
    first = browser.send("POST", "/api/v1/session", {"username": username, "password": password})
    if first.status_code != 200 or not second:
        return first.status_code, 0
    return first.status_code, browser.send(
        "POST", "/api/v1/session/second_factor", second
    ).status_code


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    return enrolled


@pytest.fixture
def live(admin: Admin, view_clock: Clock) -> Iterator[dict[str, Any]]:
    """Before the loss: an authenticated browser session, a second account with a session, and
    a pending second-factor context (password verified, second factor not yet given)."""
    browser = Browser("192.0.2.2")
    assert sign_in(
        browser, admin.username, admin.password, totp_code=code_at(admin.secret, view_clock())
    ) == (200, 200)
    view_clock.advance(seconds=30)
    second = recover_as(None, view_clock, new_admin_name="operator2", allow_usable=True)
    other = Browser("192.0.2.3")
    view_clock.advance(seconds=30)
    assert sign_in(
        other, "operator2", second["password"], totp_code=code_at(second["secret"], view_clock())
    ) == (200, 200)
    pending = Browser("192.0.2.4")
    assert sign_in(pending, admin.username, admin.password) == (200, 0)
    view_clock.advance(seconds=30)
    yield {"browser": browser, "other": other, "pending": pending, "second": second}


def recover_as(
    username: str | None,
    clock: Clock,
    *,
    new_admin_name: str | None = None,
    allow_usable: bool = False,
) -> dict[str, Any]:
    """Host recovery (I3a service). ``new_admin_name`` creates a second account directly in
    the probe database (synthetic), which then gets credentials by recovery."""
    if new_admin_name is not None:
        assert allow_usable
        account = Account.objects.create(
            username=new_admin_name, display_name="Synthetic Two", created_at=clock()
        )
        account.set_unusable_password()
        account.save()
        username = new_admin_name
    assert username is not None
    password = "synthetic-reset-" + secrets.token_hex(8)
    prepared = recovery.prepare(username)
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, clock()), clock=clock)
    recovery.commit(prepared, clock=clock)
    clock.advance(seconds=30)
    return {"password": password, "secret": prepared.secret, "codes": prepared.recovery_codes}


def snapshot() -> tuple[Any, ...]:
    return (
        sorted(
            Account.objects.values_list("id", "password", "credential_version", "needs_reenrolment")
        ),
        sorted(TotpDevice.objects.values_list("id", "key_id", "sealed_secret", "last_step")),
        sorted(RecoveryCode.objects.values_list("digest", "key_id", "used_at")),
        sorted(SessionRecord.objects.values_list("session_key_sha256", flat=True)),
        sorted(Session.objects.values_list("session_key", flat=True)),
        sorted(PendingSecondFactor.objects.values_list("id", flat=True)),
        resets(),
    )


def resets() -> list[tuple[str, str]]:
    return list(
        SecurityEvent.objects.filter(action=reset_model.COMPLETED).values_list(
            "request_id", "target"
        )
    )


def assert_reset_state(accounts: int, versions_before: dict[str, int]) -> None:
    """Every credential and session of every account is gone; re-enrolment is mandatory."""
    assert not TotpDevice.objects.exists()
    assert not RecoveryCode.objects.exists()
    assert not SessionRecord.objects.exists()
    assert not Session.objects.exists()
    assert not PendingSecondFactor.objects.exists()
    rows = list(Account.objects.values_list("id", "credential_version", "needs_reenrolment"))
    assert len(rows) == accounts
    for account_id, version, needs in rows:
        assert needs
        assert version == versions_before[str(account_id)] + 1
    assert len(resets()) == 1


def versions() -> dict[str, int]:
    return {str(a): v for a, v in Account.objects.values_list("id", "credential_version")}


def assert_no_way_in(admin: Admin, live: dict[str, Any], clock: Clock) -> dict[str, int]:
    """Old sessions are 401; the password alone, the old TOTP and an old recovery code give
    no session (no password-only path). Returns the observed statuses. Starts in a fresh
    admission window so that a 429 cannot hide the answer being tested."""
    clock.advance(minutes=16)
    before = SessionRecord.objects.count()
    seen = {
        "old-session": live["browser"].get(ME).status_code,
        "old-session-other": live["other"].get(ME).status_code,
    }
    first, second = sign_in(
        Browser("192.0.2.50"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, clock()),
    )
    seen["password"], seen["old-totp"] = first, second
    _, seen["old-recovery-code"] = sign_in(
        Browser("192.0.2.51"), admin.username, admin.password, recovery_code=admin.recovery_codes[0]
    )
    pending = live["pending"].send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, clock())}
    )
    seen["pending-context"] = pending.status_code
    assert seen["old-session"] == 401 and seen["old-session-other"] == 401
    assert seen["old-totp"] in (400, 401, 503)
    assert seen["old-recovery-code"] in (400, 401, 503)
    assert seen["pending-context"] in (400, 401, 503)
    assert SessionRecord.objects.count() == before == 0 or SessionRecord.objects.count() == before
    assert (
        not SessionRecord.objects.filter(level="authenticated")
        .exclude(account__totp_devices__state="active")
        .exists()
    )
    clock.advance(seconds=30)
    return seen


def assert_recovery_works(admin: Admin, clock: Clock) -> None:
    """Host recovery after the reset re-enrols the account under the new ring; sign-in works.
    The clock moves past the admission window first: the probe's earlier refused attempts
    used up the account's per-window budget (D6), which is not what is being tested here."""
    clock.advance(minutes=16)
    fresh = recover_as(admin.username, clock)
    assert TotpDevice.objects.get(account__username=admin.username).key_id == (
        keyring.load(ring_path()).active_id
    )
    assert not Account.objects.get(username=admin.username).needs_reenrolment
    assert sign_in(
        Browser("192.0.2.60"),
        admin.username,
        fresh["password"],
        totp_code=code_at(fresh["secret"], clock()),
    ) == (200, 200)


class Faults:
    def __init__(self, at: str) -> None:
        self.at = at

    def __call__(self, point: str) -> None:
        if point == self.at:
            raise reset_model.Interrupted(point)


def lose_ring() -> None:
    shutil.rmtree(ring_path())


# --- K1: a usable ring is refused -----------------------------------------------------------


def test_k1_usable_ring_is_refused_and_nothing_changes(admin: Admin, live: dict[str, Any]) -> None:
    before = snapshot()
    with pytest.raises(reset_model.Refused) as refused:
        reset_model.reset(ring_path())
    assert refused.value.reason == "ring-usable"
    assert snapshot() == before
    assert not list(ring_path().parent.glob(".ring.*"))


# --- K2: missing ring, end to end -----------------------------------------------------------


def test_k2_missing_ring_fails_closed_then_reset_and_host_recovery(
    admin: Admin, live: dict[str, Any], view_clock: Clock
) -> None:
    lose_ring()
    assert reset_model.assess(ring_path()) == "missing"
    # Fail closed before the reset: the second factor cannot be checked, no password-only path.
    status = sign_in(
        Browser("192.0.2.40"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, view_clock()),
    )
    assert status == (200, 503)
    assert live["browser"].get(ME).status_code == 200  # sessions are not ended by the loss
    view_clock.advance(seconds=30)
    before = versions()
    outcome = reset_model.reset(ring_path())
    assert outcome.state == "reset" and outcome.accounts == 2 and outcome.sessions == 2
    assert keyring.load(ring_path()).active_id == outcome.key_id
    assert_reset_state(2, before)
    seen = assert_no_way_in(admin, live, view_clock)
    print("K2 statuses after reset:", seen)
    assert reset_model.assess(ring_path()) == "usable"
    assert_recovery_works(admin, view_clock)
    # The other account stays locked out until it is recovered too.
    assert sign_in(
        Browser("192.0.2.61"),
        "operator2",
        live["second"]["password"],
        totp_code=code_at(live["second"]["secret"], view_clock()),
    )[1] in (400, 401)


# --- K3/K4: interruption on both sides of every durable change ------------------------------

BEFORE_DB = ("assessed", "staged-partial", "staged", "before-commit")
AFTER_DB = ("committed", "retired")


@pytest.mark.parametrize("point", BEFORE_DB + AFTER_DB)
def test_k3_interruption_fails_closed_and_retry_completes(
    point: str, admin: Admin, live: dict[str, Any], view_clock: Clock
) -> None:
    lose_ring()
    if point == "retired":
        make_ring(ring_path())  # an unusable old ring must exist to be moved away
    before = snapshot()
    versions_before = versions()
    with pytest.raises(reset_model.Interrupted):
        reset_model.reset(ring_path(), hook=Faults(point))
    if point in BEFORE_DB:
        assert snapshot() == before, "the database changed before the commit"
        assert reset_model.assess(ring_path()) == "missing"
        # Restart: unchanged, still fail closed (503), no password-only path.
        assert sign_in(
            Browser("192.0.2.41"),
            admin.username,
            admin.password,
            totp_code=code_at(admin.secret, view_clock()),
        ) == (200, 503)
    else:
        assert_reset_state(2, versions_before)
        assert reset_model.assess(ring_path()) in ("missing", "mismatched")
        print(f"K3 {point}: restart statuses", assert_no_way_in(admin, live, view_clock))
    view_clock.advance(seconds=30)
    # The refused attempts above may leave anonymous Django sessions and password-verified
    # contexts created AFTER the reset; the retry must not change the database at all.
    before_retry = snapshot()
    outcome = reset_model.reset(ring_path())
    assert outcome.state == ("reset" if point in BEFORE_DB else "activated-only")
    if point in BEFORE_DB:
        assert_reset_state(2, versions_before)
    else:
        assert snapshot() == before_retry
    assert keyring.load(ring_path()).active_id == outcome.key_id
    assert not list(ring_path().parent.glob(".ring.reset-*")), "stale staging left behind"
    assert_no_way_in(admin, live, view_clock)
    assert_recovery_works(admin, view_clock)


def test_k3_interruption_after_activation_needs_nothing_more(
    admin: Admin, live: dict[str, Any], view_clock: Clock
) -> None:
    lose_ring()
    with pytest.raises(reset_model.Interrupted):
        reset_model.reset(ring_path(), hook=Faults("activated"))
    again = reset_model.reset(ring_path())
    assert again.state == "already-complete"
    assert len(resets()) == 1
    assert_recovery_works(admin, view_clock)


def test_k4_unknown_commit_result_is_reconciled_then_resumed(
    admin: Admin, live: dict[str, Any], view_clock: Clock
) -> None:
    lose_ring()
    versions_before = versions()
    with pytest.raises(reset_model.Uncertain) as uncertain:
        reset_model.reset(ring_path(), hook=Faults("commit-unknown"))
    connection.close()
    assert reset_model.reconcile(uncertain.value.attempt, uncertain.value.xid, db_conninfo()) == (
        "committed"
    )
    assert reset_model.reconcile("kr1-" + "0" * 32, uncertain.value.xid, db_conninfo()) == (
        "unknown"
    )
    outcome = reset_model.reset(ring_path())
    assert outcome.state == "activated-only" and outcome.attempt == uncertain.value.attempt
    assert_reset_state(2, versions_before)
    assert_recovery_works(admin, view_clock)


def test_k4_rolled_back_attempt_reconciles_as_not_changed(admin: Admin) -> None:
    lose_ring()
    xids: list[int] = []

    def capture(point: str) -> None:
        if point == "before-commit":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_current_xact_id()::text")
                xids.append(int(cursor.fetchone()[0]))
            raise reset_model.Interrupted(point)

    with pytest.raises(reset_model.Interrupted):
        reset_model.reset(ring_path(), hook=capture)
    assert reset_model.reconcile("kr1-" + "1" * 32, xids[0], db_conninfo()) == "not-changed"


# --- K5: a valid ring that does not hold the database's keys --------------------------------


def test_k5_mismatched_ring_fails_closed_and_may_be_reset(
    admin: Admin, live: dict[str, Any], view_clock: Clock, tmp_path: Path
) -> None:
    lose_ring()
    make_ring(ring_path())  # a valid ring of another installation or time
    assert reset_model.assess(ring_path()) == "mismatched"
    assert sign_in(
        Browser("192.0.2.42"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, view_clock()),
    ) == (200, 503)
    view_clock.advance(seconds=30)
    outcome = reset_model.reset(ring_path())
    assert outcome.state == "reset"
    retired = reset_model.retired_of(ring_path(), outcome.attempt)
    assert retired.is_dir(), "the replaced ring is kept, not destroyed"
    assert_recovery_works(admin, view_clock)


# --- K6: matched and mismatched restore -----------------------------------------------------


def _tables() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() AND "
            "(tablename LIKE 'identity\\_%%' OR tablename = 'django_session') ORDER BY 1"
        )
        return [r[0] for r in cursor.fetchall()]


def dump() -> dict[str, bytes]:
    """Table-level logical copy of every identity table and the sessions (a stand-in for the
    product's pg_dump backup; the local pg_dump 16 cannot dump PostgreSQL 18)."""
    connection.ensure_connection()
    raw: Any = connection.connection
    data = {}
    with raw.cursor() as cursor:
        for table in _tables():
            with cursor.copy(f"COPY {table} TO STDOUT") as copy:
                data[table] = b"".join(bytes(chunk) for chunk in copy)
    return data


def restore(data: dict[str, bytes]) -> None:
    connection.ensure_connection()
    raw: Any = connection.connection
    with raw.transaction(), raw.cursor() as cursor:
        cursor.execute("TRUNCATE " + ", ".join(data) + " CASCADE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        order = sorted(data, key=lambda t: (t != "identity_account", t))
        for table in order:
            with cursor.copy(f"COPY {table} FROM STDIN") as copy:
                copy.write(data[table])


def backup_ring(name: str, tmp_path: Path) -> Path:
    target = tmp_path / f"backup-{name}"
    shutil.copytree(ring_path(), target)
    return target


def put_ring(source: Path) -> None:
    if ring_path().exists():
        shutil.rmtree(ring_path())
    shutil.copytree(source, ring_path())


def test_k6_matched_restore_works_and_mismatched_restore_fails_closed(
    admin: Admin, live: dict[str, Any], view_clock: Clock, tmp_path: Path
) -> None:
    d1, k1 = dump(), backup_ring("k1", tmp_path)  # backup set 1, before the loss
    lose_ring()
    reset_model.reset(ring_path())
    d2, k2 = dump(), backup_ring("k2", tmp_path)  # after the reset, before re-enrolment
    fresh = recover_as(admin.username, view_clock)
    d3 = dump()  # after host recovery under the new ring
    results: dict[str, Any] = {}

    def attempt(label: str, password: str, secret: bytes) -> None:
        view_clock.advance(minutes=16)  # a fresh admission window for each restore case
        results[label] = (
            reset_model.assess(ring_path()),
            sign_in(
                Browser("192.0.2.70"),
                admin.username,
                password,
                totp_code=code_at(secret, view_clock()),
            ),
        )
        view_clock.advance(seconds=30)

    restore(d1)
    put_ring(k1)
    attempt("D1+K1 matched (pre-loss)", admin.password, admin.secret)
    restore(d3)
    put_ring(k2)
    attempt("D3+K2 matched (post-recovery)", fresh["password"], fresh["secret"])
    restore(d1)
    put_ring(k2)
    attempt("D1+K2 mismatched", admin.password, admin.secret)
    restore(d3)
    put_ring(k1)
    attempt("D3+K1 mismatched", fresh["password"], fresh["secret"])
    restore(d2)
    put_ring(k1)
    attempt("D2+K1 mismatched (reset, not re-enrolled)", admin.password, admin.secret)
    print("K6 restore results:", results)
    assert results["D1+K1 matched (pre-loss)"] == ("usable", (200, 200))
    assert results["D3+K2 matched (post-recovery)"] == ("usable", (200, 200))
    assert results["D1+K2 mismatched"] == ("mismatched", (200, 503))
    assert results["D3+K1 mismatched"] == ("mismatched", (200, 503))
    assert results["D2+K1 mismatched (reset, not re-enrolled)"][0] == "mismatched"
    assert results["D2+K1 mismatched (reset, not re-enrolled)"][1][1] in (400, 401)


# --- K7: concurrent sign-in -----------------------------------------------------------------


def test_k7_sign_in_inside_its_transaction_is_revoked_by_the_later_reset(
    admin: Admin, view_clock: Clock
) -> None:
    """A sign-in holding the account lock: the reset waits, then revokes what it created."""
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.80", clock=view_clock, origin=Origin()
    )
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def create_session(verified: signin.Verified) -> None:
        signin.register_session(
            verified.account,
            "synthetic-session-key-" + secrets.token_hex(8),
            verified.level,
            now=view_clock(),
            address="192.0.2.80",
            agent="probe",
        )
        inside.set()
        assert release.wait(30)

    def sign_in_thread() -> None:
        try:
            outcome["verified"] = signin.second_factor_step(
                str(pending.id),
                totp_code=code_at(admin.secret, view_clock()),
                recovery_code=None,
                address="192.0.2.80",
                clock=view_clock,
                origin=Origin(),
                create_session=create_session,
            )
        finally:
            connection.close()

    def reset_thread() -> None:
        try:
            outcome["reset"] = reset_model.reset(ring_path())
        except Exception as exc:
            outcome["error"] = type(exc).__name__
        finally:
            connection.close()

    a = threading.Thread(target=sign_in_thread)
    a.start()
    assert inside.wait(30)
    # The ring is usable here, so model the loss as "ring replaced by an empty valid ring".
    shutil.rmtree(ring_path())
    make_ring(ring_path())
    b = threading.Thread(target=reset_thread)
    b.start()
    b.join(1.0)
    assert b.is_alive(), "the reset did not wait for the sign-in transaction"
    release.set()
    a.join(30)
    b.join(30)
    assert "verified" in outcome and outcome.get("reset") is not None, outcome
    assert not SessionRecord.objects.exists()
    assert not Session.objects.exists()


def test_k7_lock_order_account_first_no_deadlock(admin: Admin, view_clock: Clock) -> None:
    """A second-factor step holds the account (F-055) and is about to lock the TOTP device.
    The reset must queue behind it on the account row; a reset that touched the device rows
    first would deadlock with it (PostgreSQL aborts one side)."""
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.83", clock=view_clock, origin=Origin()
    )
    holding, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}
    original = signin._verify_totp

    def paused(*args: Any, **kwargs: Any) -> bool:
        holding.set()
        assert release.wait(30)
        return original(*args, **kwargs)

    def sign_in_thread() -> None:
        try:
            outcome["verified"] = signin.second_factor_step(
                str(pending.id),
                totp_code=code_at(admin.secret, view_clock()),
                recovery_code=None,
                address="192.0.2.83",
                clock=view_clock,
                origin=Origin(),
                create_session=lambda verified: signin.register_session(
                    verified.account,
                    "synthetic-session-key-" + secrets.token_hex(8),
                    verified.level,
                    now=view_clock(),
                    address="192.0.2.83",
                    agent="probe",
                ),
            )
        except Exception as exc:
            outcome["sign-in-error"] = type(exc).__name__
        finally:
            connection.close()

    def reset_thread() -> None:
        try:
            outcome["reset"] = reset_model.reset(ring_path())
        except Exception as exc:
            outcome["reset-error"] = type(exc).__name__
        finally:
            connection.close()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(signin, "_verify_totp", paused)
        a = threading.Thread(target=sign_in_thread)
        a.start()
        assert holding.wait(30)
        shutil.rmtree(ring_path())
        make_ring(ring_path())  # replaced by a valid ring without the device's key
        b = threading.Thread(target=reset_thread)
        b.start()
        b.join(1.5)
        release.set()
        a.join(30)
        b.join(30)
    print(
        "K7 lock order outcome:",
        {k: v if isinstance(v, str) else type(v).__name__ for k, v in outcome.items()},
    )
    assert "reset-error" not in outcome and "sign-in-error" not in outcome, outcome
    assert not SessionRecord.objects.exists()


def test_k7_sign_in_verified_before_the_reset_cannot_finish_after_it(
    admin: Admin, view_clock: Clock
) -> None:
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.81", clock=view_clock, origin=Origin()
    )
    lose_ring()
    reset_model.reset(ring_path())
    with pytest.raises(signin.InvalidCredentialsError):
        signin.second_factor_step(
            str(pending.id),
            totp_code=code_at(admin.secret, view_clock()),
            recovery_code=None,
            address="192.0.2.81",
            clock=view_clock,
            origin=Origin(),
            create_session=lambda verified: None,
        )
    assert not SessionRecord.objects.exists()


# --- K8: concurrent host recovery and the recovery guard ------------------------------------


def test_k8_recovery_prepared_before_the_reset_is_refused_at_commit(
    admin: Admin, view_clock: Clock
) -> None:
    prepared = recovery.prepare(admin.username)
    recovery.set_password(prepared, "synthetic-pass-k8k8", "synthetic-pass-k8k8")
    assert recovery.verify_code(prepared, code_at(prepared.secret, view_clock()), clock=view_clock)
    lose_ring()
    reset_model.reset(ring_path())
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recovery.commit(prepared, clock=view_clock)
    assert aborted.value.reason == "account-changed"
    assert not TotpDevice.objects.exists()


def test_k8_recovery_between_commit_and_activation_is_refused_by_the_guard(
    admin: Admin, view_clock: Clock
) -> None:
    """Old (mismatched but loadable) ring still in place after the database reset. DEV-053
    showed that unguarded I3a recovery sealed under the old key there; since DEV-054 the real
    recovery code carries the guard (``keyring-reset-incomplete``, ADR-034 D9), so this
    discovery scenario now asserts the refusal with no writes, then the resumed activation."""
    shutil.rmtree(ring_path())
    make_ring(ring_path())
    with pytest.raises(reset_model.Interrupted):
        reset_model.reset(ring_path(), hook=Faults("committed"))
    assert reset_model.assess(ring_path()) == "mismatched"  # guard condition: refuse recovery
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recover_as(admin.username, view_clock)
    assert aborted.value.reason == "keyring-reset-incomplete"
    assert not TotpDevice.objects.exists()
    outcome = reset_model.reset(ring_path())
    assert outcome.state == "activated-only"
    view_clock.advance(seconds=30)
    assert_recovery_works(admin, view_clock)


# --- K9: stale worker -----------------------------------------------------------------------


def test_k9_stale_worker_with_the_old_ring_cannot_sign_in_or_seal(
    admin: Admin, live: dict[str, Any], view_clock: Clock, settings: Any
) -> None:
    """A worker (container) still bound to the replaced ring directory after activation."""
    shutil.rmtree(ring_path())
    make_ring(ring_path())
    live_ring = ring_path()
    outcome = reset_model.reset(live_ring)
    stale = reset_model.retired_of(live_ring, outcome.attempt)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(stale)
    assert sign_in(
        Browser("192.0.2.90"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, view_clock()),
    )[1] in (400, 401)
    assert live["browser"].get(ME).status_code == 401
    view_clock.advance(seconds=30)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(live_ring)
    fresh = recover_as(admin.username, view_clock)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(stale)
    assert sign_in(
        Browser("192.0.2.91"),
        admin.username,
        fresh["password"],
        totp_code=code_at(fresh["secret"], view_clock()),
    ) == (200, 503)
    assert not SessionRecord.objects.exists()


# --- K10: repeated run ----------------------------------------------------------------------


def test_k10_second_run_after_completion_changes_nothing(admin: Admin) -> None:
    lose_ring()
    first = reset_model.reset(ring_path())
    before = snapshot()
    again = reset_model.reset(ring_path())
    assert again.state == "already-complete" and again.key_id == first.key_id
    assert snapshot() == before
