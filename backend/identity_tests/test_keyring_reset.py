# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3c: host-only key ring reset and the recovery guard (ADR-034 D9, DEC-029,
COORD-20261222-PO-002), on PostgreSQL with a real K1 ring (synthetic keys) and the internal
views. K1-K10 port the DEV-053 probe scenarios to ``identity.keyring_reset``; the remaining
tests cover the PO-002 additions (staging validation, wrong active key, overlapping runs,
clock skew, marker retention, filesystem failures, no duplicate invalidation, preconditions,
the terminal command). Real dump/restore is in ``test_keyring_reset_restore.py``.
"""

from __future__ import annotations

import fcntl
import os
import secrets
import shutil
import stat
import sys
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import OperationalError, connection
from psycopg.conninfo import make_conninfo

from identity import keyring, keyring_reset, recovery, signin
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
from identity_tests.support import (
    Admin,
    Browser,
    code_at,
    db_conninfo,
    enrol_admin,
    make_account,
    make_ring,
    write_marker,
)
from identity_tests.terminal import child_env, start

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

ME = "/api/v1/session"
COMPLETED = SecurityEvent.Action.KEYRING_RESET_COMPLETED


class Crash(BaseException):
    """Raised by the test hook: nothing after the point runs (kill, power loss)."""


# --- helpers --------------------------------------------------------------------------------


def ring_path() -> Path:
    return Path(str(getattr(settings, "AEGIS_IDENTITY_KEYRING_DIR")))  # noqa: B009 - dynamic setting


def confirmation() -> str:
    return keyring_reset.installation_id()


def reset(**kwargs: Any) -> keyring_reset.Result:
    return keyring_reset.run(ring_path(), confirmation=confirmation(), **kwargs)


def crash_at(monkeypatch: pytest.MonkeyPatch, point: str) -> None:
    def hook(name: str) -> None:
        if name == point:
            raise Crash(name)

    monkeypatch.setattr(keyring_reset, "hook", hook)


def sign_in(browser: Browser, username: str, password: str, **second: str) -> tuple[int, int]:
    first = browser.send("POST", "/api/v1/session", {"username": username, "password": password})
    if first.status_code != 200 or not second:
        return first.status_code, 0
    done = browser.send("POST", "/api/v1/session/second_factor", second)
    return first.status_code, done.status_code


def recover(username: str, clock: Clock) -> dict[str, Any]:
    password = "synthetic-reset-" + secrets.token_hex(8)
    prepared = recovery.prepare(username)
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, clock()), clock=clock)
    recovery.commit(prepared, clock=clock)
    clock.advance(seconds=30)
    return {"password": password, "secret": prepared.secret, "codes": prepared.recovery_codes}


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", ME).status_code == 204
    view_clock.advance(seconds=30)
    return enrolled


@pytest.fixture
def live(admin: Admin, view_clock: Clock) -> dict[str, Any]:
    """An authenticated session, a second account with a session, a pending context."""
    browser = Browser("192.0.2.2")
    assert sign_in(
        browser, admin.username, admin.password, totp_code=code_at(admin.secret, view_clock())
    ) == (200, 200)
    view_clock.advance(seconds=30)
    make_account("operator2", "synthetic-unused-" + secrets.token_hex(6), view_clock())
    second = recover("operator2", view_clock)
    other = Browser("192.0.2.3")
    assert sign_in(
        other, "operator2", second["password"], totp_code=code_at(second["secret"], view_clock())
    ) == (200, 200)
    pending = Browser("192.0.2.4")
    assert sign_in(pending, admin.username, admin.password) == (200, 0)
    view_clock.advance(seconds=30)
    return {"browser": browser, "other": other, "pending": pending, "second": second}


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
        markers(),
    )


def markers() -> list[tuple[str, str]]:
    return list(
        SecurityEvent.objects.filter(action=COMPLETED)
        .order_by("id")
        .values_list("request_id", "target")
    )


def versions() -> dict[str, int]:
    return {str(a): v for a, v in Account.objects.values_list("id", "credential_version")}


def assert_reset_state(versions_before: dict[str, int], *, contexts: bool = True) -> None:
    """Every factor, context and session gone; re-enrolment mandatory; exactly one marker
    and exactly one version step (no duplicate invalidation). ``contexts=False`` after
    password attempts made since the reset (a correct password still opens a context; it
    can lead nowhere without a factor)."""
    assert not TotpDevice.objects.exists()
    assert not RecoveryCode.objects.exists()
    assert not SessionRecord.objects.exists()
    if contexts:
        assert not PendingSecondFactor.objects.exists()
    rows = list(Account.objects.values_list("id", "credential_version", "needs_reenrolment"))
    assert len(rows) == len(versions_before)
    for account_id, version, needs in rows:
        assert needs
        assert version == versions_before[str(account_id)] + 1
    assert len(markers()) == 1


def ring_files() -> list[str]:
    """Ring-related entries except the reset lock file (created once, never removed)."""
    lock = keyring_reset.lock_file_of(ring_path()).name
    return sorted(
        p.name
        for p in ring_path().parent.iterdir()
        if p.name.startswith(".ring") and p.name != lock
    )


def assert_no_way_in(admin: Admin, live: dict[str, Any], clock: Clock) -> dict[str, int]:
    """Old sessions 401; password + old TOTP, old recovery code or the old context: no
    session (no password-only path). A fresh admission window first (D6)."""
    clock.advance(minutes=16)
    seen = {
        "old-session": live["browser"].get(ME).status_code,
        "old-session-other": live["other"].get(ME).status_code,
    }
    seen["password"], seen["old-totp"] = sign_in(
        Browser("192.0.2.50"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, clock()),
    )
    _, seen["old-recovery-code"] = sign_in(
        Browser("192.0.2.51"), admin.username, admin.password, recovery_code=admin.recovery_codes[0]
    )
    seen["pending-context"] = (
        live["pending"]
        .send(
            "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, clock())}
        )
        .status_code
    )
    assert seen["old-session"] == 401 and seen["old-session-other"] == 401
    # 0: the password stage refused, so no second stage ran (also no session).
    for key in ("old-totp", "old-recovery-code", "pending-context"):
        assert seen[key] in (0, 400, 401, 503), key
    assert not SessionRecord.objects.exists()
    clock.advance(seconds=30)
    return seen


def assert_recovery_works(admin: Admin, clock: Clock) -> None:
    clock.advance(minutes=16)
    fresh = recover(admin.username, clock)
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


def lose_ring() -> None:
    shutil.rmtree(ring_path())


def other_ring() -> None:
    """Replace the ring by a valid ring of another installation or time (mismatched)."""
    shutil.rmtree(ring_path())
    make_ring(ring_path())


# --- K1/K10: refusals and re-runs ------------------------------------------------------------


def test_k1_usable_ring_is_refused_and_nothing_changes(admin: Admin, live: dict[str, Any]) -> None:
    before, files = snapshot(), ring_files()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ring-usable"
    assert snapshot() == before
    assert ring_files() == files


def test_k10_second_run_after_completion_changes_nothing(admin: Admin) -> None:
    lose_ring()
    first = reset()
    before, files = snapshot(), ring_files()
    again = reset()
    assert again.action == "already-complete" and again.key_id == first.key_id
    assert snapshot() == before
    assert ring_files() == files


# --- K2: missing ring end to end ------------------------------------------------------------


def test_k2_missing_ring_fails_closed_then_reset_and_host_recovery(
    admin: Admin, live: dict[str, Any], view_clock: Clock
) -> None:
    lose_ring()
    assert keyring_reset.assess(ring_path()) == "missing"
    assert sign_in(
        Browser("192.0.2.40"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, view_clock()),
    ) == (200, 503)
    view_clock.advance(seconds=30)
    before = versions()
    result = reset()
    assert result.action == "reset" and result.accounts == 2 and result.sessions == 2
    assert keyring.load(ring_path()).active_id == result.key_id
    assert_reset_state(before)
    print("K2 statuses after reset:", assert_no_way_in(admin, live, view_clock))
    assert keyring_reset.assess(ring_path()) == "usable"
    assert_recovery_works(admin, view_clock)


# --- K3: interruption at every point, restart, resume -----------------------------------------

BEFORE_DB = ("staged", "xid-recorded", "before-commit")
AFTER_DB = ("committed", "retired")


@pytest.mark.parametrize("point", BEFORE_DB + AFTER_DB)
def test_k3_interruption_fails_closed_and_resume_completes(
    point: str,
    admin: Admin,
    live: dict[str, Any],
    view_clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if point == "retired":
        other_ring()  # an unusable old ring that must be moved aside
    else:
        lose_ring()
    before, versions_before = snapshot(), versions()
    crash_at(monkeypatch, point)
    with pytest.raises(Crash):
        reset()
    monkeypatch.setattr(keyring_reset, "hook", None)
    connection.close()
    if point in BEFORE_DB:
        assert snapshot() == before, "the database changed before the commit"
        assert (
            sign_in(
                Browser("192.0.2.41"),
                admin.username,
                admin.password,
                totp_code=code_at(admin.secret, view_clock()),
            )[1]
            == 503
        )
    else:
        assert_reset_state(versions_before)
        print(f"K3 {point}: restart statuses", assert_no_way_in(admin, live, view_clock))
    view_clock.advance(seconds=30)
    before_resume = snapshot()
    result = reset()
    assert result.action == ("reset" if point in BEFORE_DB else "activated")
    if point in AFTER_DB:
        assert snapshot() == before_resume, "the resumed activation changed the database"
    assert_reset_state(versions_before, contexts=point in BEFORE_DB)
    assert keyring.load(ring_path()).active_id == result.key_id
    leftover = [n for n in ring_files() if ".reset-" in n]
    assert leftover == [], "staging or transaction files left behind"
    assert_recovery_works(admin, view_clock)


def test_k3_interruption_after_activation_needs_nothing_more(
    admin: Admin, view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    lose_ring()
    crash_at(monkeypatch, "activated")
    with pytest.raises(Crash):
        reset()
    monkeypatch.setattr(keyring_reset, "hook", None)
    assert reset().action == "already-complete"
    assert len(markers()) == 1
    assert_recovery_works(admin, view_clock)


# --- K4: unknown commit result ----------------------------------------------------------------


def _commit_then_fail(monkeypatch: pytest.MonkeyPatch, *, apply: bool) -> None:
    original = connection.commit

    def commit() -> None:
        if apply:
            original()
        raise OperationalError("synthetic: connection lost at COMMIT")

    monkeypatch.setattr(connection, "commit", commit)


def test_k4_unknown_commit_is_reconciled_then_resumed_once(
    admin: Admin, live: dict[str, Any], view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    lose_ring()
    versions_before = versions()
    with monkeypatch.context() as patch:
        _commit_then_fail(patch, apply=True)
        with pytest.raises(keyring_reset.ResetUncertainError) as uncertain:
            reset()
    connection.close()
    ref = uncertain.value
    assert keyring_reset.reconcile(ref.attempt, ref.xid, db_conninfo()) == "committed"
    assert keyring_reset.reconcile("kr1-" + "0" * 32, ref.xid, db_conninfo()) == "unknown"
    result = reset()
    assert result.action == "activated" and result.attempt == ref.attempt
    assert_reset_state(versions_before)
    assert_recovery_works(admin, view_clock)


def test_k4_commit_not_applied_reconciles_as_not_changed_and_retry_starts_over(
    admin: Admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    lose_ring()
    before = snapshot()
    with monkeypatch.context() as patch:
        _commit_then_fail(patch, apply=False)
        with pytest.raises(keyring_reset.ResetUncertainError) as uncertain:
            reset()
    connection.close()
    ref = uncertain.value
    assert keyring_reset.reconcile(ref.attempt, ref.xid, db_conninfo()) == "not-changed"
    assert snapshot() == before
    result = reset()  # the settled, uncommitted staging is discarded first
    assert result.action == "reset" and result.attempt != ref.attempt
    assert not keyring_reset.staging_of(ring_path(), ref.attempt).exists()


# --- K5: mismatched ring --------------------------------------------------------------------


def test_k5_mismatched_ring_fails_closed_and_is_quarantined_by_the_reset(
    admin: Admin, view_clock: Clock
) -> None:
    other_ring()
    assert keyring_reset.assess(ring_path()) == "mismatched"
    assert sign_in(
        Browser("192.0.2.42"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, view_clock()),
    ) == (200, 503)
    result = reset()
    retired = keyring_reset.retired_of(ring_path(), result.attempt)
    assert retired.is_dir() and (retired.stat().st_mode & 0o777) == 0o700
    assert_recovery_works(admin, view_clock)
    assert retired.is_dir(), "the retired ring must never be deleted automatically"


# --- K7: concurrent sign-in -----------------------------------------------------------------


def _session_creator(clock: Clock, address: str, inside: Callable[[], None]) -> Any:
    def create_session(verified: signin.Verified) -> None:
        signin.register_session(
            verified.account,
            "synthetic-session-key-" + secrets.token_hex(8),
            verified.level,
            now=clock(),
            address=address,
            agent="test",
        )
        inside()

    return create_session


def test_k7_sign_in_inside_its_transaction_is_revoked_by_the_later_reset(
    admin: Admin, view_clock: Clock
) -> None:
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.80", clock=view_clock, origin=Origin()
    )
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold() -> None:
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
                create_session=_session_creator(view_clock, "192.0.2.80", hold),
            )
        finally:
            connection.close()

    def reset_thread() -> None:
        try:
            outcome["reset"] = reset(require_exclusive=False)
        except Exception as exc:  # reported below
            outcome["error"] = type(exc).__name__
        finally:
            connection.close()

    a = threading.Thread(target=sign_in_thread)
    a.start()
    assert inside.wait(30)
    other_ring()
    b = threading.Thread(target=reset_thread)
    b.start()
    b.join(1.0)
    assert b.is_alive(), "the reset did not wait for the sign-in transaction"
    release.set()
    a.join(30)
    b.join(30)
    assert "verified" in outcome and "reset" in outcome, outcome
    assert not SessionRecord.objects.exists()
    assert not Session.objects.exists()


def test_k7_lock_order_account_first_no_deadlock(
    admin: Admin, view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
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
                create_session=_session_creator(view_clock, "192.0.2.83", lambda: None),
            )
        except Exception as exc:  # reported below
            outcome["sign-in-error"] = type(exc).__name__
        finally:
            connection.close()

    def reset_thread() -> None:
        try:
            outcome["reset"] = reset(require_exclusive=False)
        except Exception as exc:  # reported below
            outcome["reset-error"] = type(exc).__name__
        finally:
            connection.close()

    monkeypatch.setattr(signin, "_verify_totp", paused)
    a = threading.Thread(target=sign_in_thread)
    a.start()
    assert holding.wait(30)
    other_ring()
    b = threading.Thread(target=reset_thread)
    b.start()
    b.join(1.5)
    release.set()
    a.join(30)
    b.join(30)
    assert "reset-error" not in outcome and "sign-in-error" not in outcome, outcome
    assert not SessionRecord.objects.exists()


def test_k7_sign_in_verified_before_the_reset_cannot_finish_after_it(
    admin: Admin, view_clock: Clock
) -> None:
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.81", clock=view_clock, origin=Origin()
    )
    lose_ring()
    reset(require_exclusive=False)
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


# --- K8: host recovery around the reset, and the guard ---------------------------------------


def test_k8_recovery_prepared_before_the_reset_is_refused_at_commit(
    admin: Admin, view_clock: Clock
) -> None:
    prepared = recovery.prepare(admin.username)
    recovery.set_password(prepared, "synthetic-pass-k8k8", "synthetic-pass-k8k8")
    assert recovery.verify_code(prepared, code_at(prepared.secret, view_clock()), clock=view_clock)
    lose_ring()
    reset()
    before = snapshot()
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recovery.commit(prepared, clock=view_clock)
    assert aborted.value.reason == "account-changed"
    assert snapshot() == before


def test_k8_recovery_between_commit_and_activation_is_refused_with_no_writes(
    admin: Admin, view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_ring()  # old ring stays loadable after the database reset
    crash_at(monkeypatch, "committed")
    with pytest.raises(Crash):
        reset()
    monkeypatch.setattr(keyring_reset, "hook", None)
    before = snapshot()
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recovery.prepare(admin.username)
    assert aborted.value.reason == "keyring-reset-incomplete"
    assert snapshot() == before
    assert reset().action == "activated"
    assert_recovery_works(admin, view_clock)


def test_k8_guard_is_rechecked_inside_the_recovery_transaction(
    admin: Admin, view_clock: Clock
) -> None:
    """A marker that appears between preparation and commit (without a version change, so
    only the guard can stop it): the commit refuses and writes nothing."""
    prepared = recovery.prepare(admin.username)
    recovery.set_password(prepared, "synthetic-pass-k8g1", "synthetic-pass-k8g1")
    assert recovery.verify_code(prepared, code_at(prepared.secret, view_clock()), clock=view_clock)
    SecurityEvent.objects.create(
        occurred_at=view_clock(),
        actor="host",
        action=COMPLETED,
        target="k=" + "0" * 16 + ":a=1:s=0",
        outcome=SecurityEvent.Outcome.SUCCESS,
        request_id="kr1-" + "a" * 32,
    )
    before = snapshot()
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recovery.commit(prepared, clock=view_clock)
    assert aborted.value.reason == "keyring-reset-incomplete"
    assert snapshot() == before


# --- K9: stale worker -----------------------------------------------------------------------


def test_k9_stale_worker_with_the_old_ring_cannot_sign_in(
    admin: Admin, live: dict[str, Any], view_clock: Clock, settings: Any
) -> None:
    other_ring()
    live_ring = ring_path()
    result = reset()
    stale = keyring_reset.retired_of(live_ring, result.attempt)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(stale)
    assert sign_in(
        Browser("192.0.2.90"),
        admin.username,
        admin.password,
        totp_code=code_at(admin.secret, view_clock()),
    )[1] in (400, 401)
    assert live["browser"].get(ME).status_code == 401
    view_clock.advance(minutes=16)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(live_ring)
    fresh = recover(admin.username, view_clock)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(stale)
    assert sign_in(
        Browser("192.0.2.91"),
        admin.username,
        fresh["password"],
        totp_code=code_at(fresh["secret"], view_clock()),
    ) == (200, 503)
    assert not SessionRecord.objects.exists()


# --- PO-002 additions -----------------------------------------------------------------------


def _committed_not_activated(monkeypatch: pytest.MonkeyPatch) -> keyring_reset.Marker:
    lose_ring()
    crash_at(monkeypatch, "committed")
    with pytest.raises(Crash):
        reset()
    monkeypatch.setattr(keyring_reset, "hook", None)
    connection.close()
    marker = keyring_reset.latest_marker()
    assert marker is not None
    return marker


def _corrupt_truncate(staging: Path, kid: str) -> None:
    (staging / f"{kid}.key").write_bytes(b"short")


def _corrupt_mode(staging: Path, kid: str) -> None:
    os.chmod(staging, 0o750)  # noqa: S103 - group-readable on purpose: must be refused


def _corrupt_extra(staging: Path, kid: str) -> None:
    fd = os.open(staging / "extra.key", os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)


def _corrupt_other_key(staging: Path, kid: str) -> None:
    (staging / f"{kid}.key").unlink()
    make_ring(staging)


def _corrupt_symlink(staging: Path, kid: str) -> None:
    target = staging.parent / "elsewhere"
    shutil.move(str(staging), str(target))
    os.symlink(target, staging)


@pytest.mark.parametrize(
    "corrupt",
    [_corrupt_truncate, _corrupt_mode, _corrupt_extra, _corrupt_other_key, _corrupt_symlink],
    ids=["truncated", "group-readable", "extra-file", "other-key", "symlink"],
)
def test_invalid_staging_is_refused_without_further_change(
    admin: Admin, monkeypatch: pytest.MonkeyPatch, corrupt: Callable[[Path, str], None]
) -> None:
    marker = _committed_not_activated(monkeypatch)
    staging = keyring_reset.staging_of(ring_path(), marker.attempt)
    corrupt(staging, marker.key_id)
    before, files = snapshot(), ring_files()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "staging-invalid" and refused.value.after_commit
    assert refused.value.stage == "validate" and not refused.value.unconfirmed  # F-061
    assert snapshot() == before
    assert ring_files() == files
    assert not ring_path().exists()


def test_wrong_active_key_is_refused_by_reset_and_recovery(admin: Admin, view_clock: Clock) -> None:
    lose_ring()
    result = reset()
    extra = make_ring(ring_path())[0]
    write_marker(ring_path(), extra.encode())
    assert keyring_reset.assess(ring_path()) == "mismatched"
    before = snapshot()
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recovery.prepare(admin.username)
    assert aborted.value.reason == "keyring-reset-incomplete"
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ambiguous-state"
    assert snapshot() == before
    write_marker(ring_path(), result.key_id.encode())
    assert_recovery_works(admin, view_clock)


def test_overlapping_resets_are_refused(admin: Admin) -> None:
    lose_ring()
    ring_path().parent.mkdir(exist_ok=True)
    lock_path = keyring_reset.lock_file_of(ring_path())
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset()
        assert refused.value.reason == "reset-in-progress"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    with psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(%s)", [keyring_reset.ADVISORY_KEY])
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset(require_exclusive=False)
        assert refused.value.reason == "reset-in-progress"
    assert not markers()
    assert reset().action == "reset"


def test_marker_order_is_insertion_order_not_wall_clock(admin: Admin, view_clock: Clock) -> None:
    lose_ring()
    reset()
    lose_ring()
    second = reset()
    SecurityEvent.objects.filter(action=COMPLETED, request_id=second.attempt).update(
        occurred_at=view_clock() - timedelta(days=400)
    )
    marker = keyring_reset.latest_marker()
    assert marker is not None and marker.key_id == second.key_id
    assert keyring_reset.assess(ring_path()) == "usable"
    assert_recovery_works(admin, view_clock)


def test_marker_removed_while_activation_is_pending_is_refused(
    admin: Admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retention must never delete the newest completed reset event. If it were deleted
    while the activation is pending, the committed staging is ambiguous: refused, no change."""
    _committed_not_activated(monkeypatch)
    SecurityEvent.objects.filter(action=COMPLETED).delete()
    before, files = snapshot(), ring_files()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ambiguous-state"
    assert snapshot() == before
    assert ring_files() == files


def test_staging_of_an_older_committed_reset_is_refused(admin: Admin) -> None:
    """A staging directory whose attempt has a completed event that is not the newest
    marker cannot be settled as never committed: refused, nothing removed or changed."""
    lose_ring()
    first = reset()
    lose_ring()
    reset()
    staging = keyring_reset.staging_of(ring_path(), first.attempt)
    make_ring(staging)
    before, files = snapshot(), ring_files()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ambiguous-state"
    assert snapshot() == before
    assert ring_files() == files


@pytest.mark.parametrize("kind", ["file", "directory"])
def test_fsync_failure_before_the_commit_is_a_known_no_change(
    kind: str, admin: Admin, monkeypatch: pytest.MonkeyPatch
) -> None:
    lose_ring()
    before = snapshot()
    real_fsync = os.fsync

    def failing(fd: int) -> None:
        is_dir = stat.S_ISDIR(os.fstat(fd).st_mode)
        if is_dir == (kind == "directory"):
            raise OSError(5, "synthetic: fsync failed")
        real_fsync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", failing)
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset()
    assert refused.value.reason == "filesystem-error" and not refused.value.after_commit
    assert snapshot() == before
    assert reset().action == "reset"


def test_rename_failure_at_activation_is_reported_and_resumed_once(
    admin: Admin, view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_ring()
    versions_before = versions()
    real_rename = os.rename
    calls: list[str] = []

    def failing(src: Any, dst: Any) -> None:
        calls.append(str(dst))
        if str(dst) == str(ring_path()):
            raise OSError(28, "synthetic: rename failed")
        real_rename(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", failing)
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset()
    assert refused.value.reason == "filesystem-error" and refused.value.after_commit
    assert refused.value.stage == "rename" and not refused.value.unconfirmed  # F-061
    assert not ring_path().exists()  # old ring already aside: fail closed
    result = reset()
    assert result.action == "activated"
    assert_reset_state(versions_before)
    assert_recovery_works(admin, view_clock)


def test_another_client_connection_refuses_the_reset(admin: Admin) -> None:
    lose_ring()
    with psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True):
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset()
        assert refused.value.reason == "database-in-use"
    assert not markers()


def test_wrong_confirmation_is_refused(admin: Admin) -> None:
    lose_ring()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        keyring_reset.run(ring_path(), confirmation="not-this-installation")
    assert refused.value.reason == "not-confirmed"
    assert not markers()


def test_terminal_command_resets_and_ctrl_c_changes_nothing(admin: Admin) -> None:
    lose_ring()
    ident = confirmation()
    env = child_env(ring_path(), db_conninfo())
    argv = [sys.executable, "-m", "identity.keyring_reset_cmd"]
    connection.close()
    term = start(env, argv)
    term.expect("Type the installation id to confirm: ")
    term.send("\x03")
    assert term.finish() == 1
    stopped = term.shows("outcome: not changed (interrupted)")
    assert stopped
    assert not markers()
    aborted = list(
        SecurityEvent.objects.filter(action=SecurityEvent.Action.KEYRING_RESET_ABORTED).values_list(
            "target", flat=True
        )
    )
    assert aborted == ["interrupted"]
    connection.close()
    term = start(env, argv)
    term.expect("Type the installation id to confirm: ")
    term.line(ident)
    assert term.finish() == 0
    done = term.shows("outcome: key ring reset; accounts to re-enrol: 1; sessions revoked: 0")
    assert done
    assert len(markers()) == 1
