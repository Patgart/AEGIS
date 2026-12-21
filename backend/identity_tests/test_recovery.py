# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3a: host emergency recovery (ADR-034 r3 D9, COORD-20261221-PO-006) on PostgreSQL
with the real K1 key ring, through ``identity.recovery`` and the internal HTTP views.

AC-42 (credentials replaced in one transaction), AC-43 (revocation point is the commit; an
in-flight sign-in cannot create a session afterwards; an abort changes nothing and records
``host-recovery-aborted``), AC-44 (no secret in events or the database in clear), AC-48 (lost
authenticator: sessions revoked, old TOTP and recovery codes refused, new codes work once),
AC-49 (``--new-admin`` only when no account is usable). The terminal command is tested in
``test_recovery_terminal.py``; recovery across gunicorn workers in ``test_workers.py``.
Synthetic data only.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from django.contrib.sessions.models import Session
from django.db import OperationalError, connection, transaction
from psycopg.conninfo import make_conninfo

from identity import recovery, signin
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
    database_text,
    db_conninfo,
    enrol_admin,
    secret_bytes,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")


def new_password() -> str:
    return "synthetic-recovered-" + secrets.token_hex(8)


def sign_in(browser: Browser, username: str, password: str, **second: str) -> Any:
    first = browser.send("POST", "/api/v1/session", {"username": username, "password": password})
    if first.status_code != 200 or not second:
        return first
    return browser.send("POST", "/api/v1/session/second_factor", second)


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    return enrolled


def recover(
    username: str, password: str, clock: Clock, **kwargs: Any
) -> tuple[recovery.Prepared, recovery.Result]:
    prepared = recovery.prepare(username, **kwargs)
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, clock()), clock=clock)
    return prepared, recovery.commit(prepared, clock=clock)


def snapshot() -> tuple[Any, ...]:
    """Everything recovery may change, to prove that an abort changed nothing."""
    return (
        sorted(
            Account.objects.values_list(
                "id", "password", "credential_version", "needs_reenrolment", "failed_streak"
            )
        ),
        sorted(TotpDevice.objects.values_list("id", "state", "sealed_secret", "last_step")),
        sorted(RecoveryCode.objects.values_list("digest", "used_at")),
        sorted(SessionRecord.objects.values_list("session_key_sha256", flat=True)),
        sorted(Session.objects.values_list("session_key", flat=True)),
        sorted(PendingSecondFactor.objects.values_list("id", flat=True)),
    )


def aborted_reasons() -> list[str]:
    return list(
        SecurityEvent.objects.filter(action="host-recovery-aborted").values_list(
            "target", flat=True
        )
    )


# --- AC-42, AC-43, AC-48: success ------------------------------------------------------------


def test_recovery_replaces_everything_and_revokes_every_session(
    admin: Admin, view_clock: Clock
) -> None:
    signed = []
    for i in range(2):
        browser = Browser(f"192.0.2.{20 + i}")
        assert (
            sign_in(
                browser,
                admin.username,
                admin.password,
                totp_code=code_at(admin.secret, view_clock()),
            ).status_code
            == 200
        )
        view_clock.advance(seconds=30)
        signed.append(browser)
    restricted = Browser("192.0.2.25")
    assert (
        sign_in(
            restricted, admin.username, admin.password, recovery_code=admin.recovery_codes[0]
        ).status_code
        == 200
    )
    pending = Browser("192.0.2.26")
    assert sign_in(pending, admin.username, admin.password).status_code == 200  # in flight
    account = Account.objects.get()
    version = account.credential_version
    assert SessionRecord.objects.count() == 3 and PendingSecondFactor.objects.count() == 1

    password = new_password()
    prepared, result = recover(admin.username, password, view_clock)

    assert (result.sessions_revoked, result.created) == (3, False)
    account.refresh_from_db()
    assert account.credential_version == version + 1 and not account.needs_reenrolment
    assert not SessionRecord.objects.exists()
    keys = {b.session_key() for b in [*signed, restricted]}
    assert not Session.objects.filter(session_key__in=keys).exists()  # Django rows too
    assert not PendingSecondFactor.objects.exists()
    for browser in [*signed, restricted]:
        assert browser.get("/api/v1/session").status_code == 401
    # The in-flight context verified the old password: its second factor is refused.
    late = pending.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, view_clock())}
    )
    assert late.status_code == 401
    device = TotpDevice.objects.get()
    assert device.state == "active" and device.last_step == prepared.step
    assert RecoveryCode.objects.filter(used_at=None).count() == 10
    event = SecurityEvent.objects.get(action="host-recovery-completed")
    assert (event.actor, event.outcome, event.target) == (
        "host",
        "success",
        f"{account.id}:sessions=3",
    )

    view_clock.advance(minutes=15)  # a new admission window: the checks below are not throttled
    old_password = sign_in(Browser("192.0.2.30"), admin.username, admin.password)
    assert old_password.status_code == 401
    old_totp = sign_in(
        Browser("192.0.2.31"),
        admin.username,
        password,
        totp_code=code_at(admin.secret, view_clock()),
    )
    assert old_totp.status_code == 401
    old_code = sign_in(
        Browser("192.0.2.32"), admin.username, password, recovery_code=admin.recovery_codes[1]
    )
    assert old_code.status_code == 401
    view_clock.advance(minutes=15)  # and another window for the new credentials
    fresh = Browser("192.0.2.33")
    ok = sign_in(fresh, admin.username, password, totp_code=code_at(prepared.secret, view_clock()))
    assert ok.status_code == 200, ok.content
    assert fresh.get("/api/v1/session").status_code == 200
    once = sign_in(
        Browser("192.0.2.34"), admin.username, password, recovery_code=prepared.recovery_codes[0]
    )
    assert once.status_code == 200 and once.json() == {"next": "enrol_totp"}
    again = sign_in(
        Browser("192.0.2.35"), admin.username, password, recovery_code=prepared.recovery_codes[0]
    )
    assert again.status_code == 401  # each new code works once


def test_the_confirmation_code_cannot_be_replayed_at_sign_in(
    admin: Admin, view_clock: Clock
) -> None:
    password = new_password()
    prepared, _ = recover(admin.username, password, view_clock)
    code = code_at(prepared.secret, view_clock())
    replay = sign_in(Browser("192.0.2.40"), admin.username, password, totp_code=code)
    assert replay.status_code == 401  # the recovery step is the device's last step
    view_clock.advance(seconds=30)
    later = sign_in(
        Browser("192.0.2.41"),
        admin.username,
        password,
        totp_code=code_at(prepared.secret, view_clock()),
    )
    assert later.status_code == 200


def test_recovery_needs_no_admission_slot_and_no_client_address(
    admin: Admin, view_clock: Clock
) -> None:
    for i in range(10):
        sign_in(Browser(f"203.0.113.{i}"), admin.username, "wrong-" + str(i))
    refused = sign_in(Browser("203.0.113.50"), admin.username, admin.password)
    assert refused.status_code == 429  # the account key is spent for this window
    password = new_password()
    _, result = recover(admin.username, password, view_clock)
    assert result.sessions_revoked == 0  # the host path is independent of admission (D9)


# --- AC-49: a new administrator ---------------------------------------------------------------


def test_new_admin_only_when_no_account_is_usable(admin: Admin, view_clock: Clock) -> None:
    with pytest.raises(recovery.RecoveryAbortedError) as busy:
        recovery.prepare("second-admin", new_admin=True)
    assert busy.value.reason == "usable-admin-exists"
    TotpDevice.objects.all().delete()  # the only account lost its authenticator
    with pytest.raises(recovery.RecoveryAbortedError) as taken:
        recovery.prepare(admin.username, new_admin=True)
    assert taken.value.reason == "username-taken"
    password = new_password()
    prepared, result = recover(
        "second-admin", password, view_clock, new_admin=True, display_name="Second Admin"
    )
    assert result.created and result.sessions_revoked == 0
    created = Account.objects.get(username="second-admin")
    assert (created.display_name, created.credential_version) == ("Second Admin", 1)
    view_clock.advance(seconds=30)
    ok = sign_in(
        Browser("192.0.2.50"),
        "second-admin",
        password,
        totp_code=code_at(prepared.secret, view_clock()),
    )
    assert ok.status_code == 200, ok.content
    with pytest.raises(recovery.RecoveryAbortedError) as again:
        recovery.prepare("third-admin", new_admin=True)
    assert again.value.reason == "usable-admin-exists"


def test_new_admin_is_refused_while_setup_is_open(view_clock: Clock) -> None:
    with pytest.raises(recovery.RecoveryAbortedError) as refused:
        recovery.prepare("first-admin", new_admin=True)
    assert refused.value.reason == "setup-open"
    assert not Account.objects.exists()


def test_new_admin_rechecks_under_the_lock(admin: Admin, view_clock: Clock) -> None:
    TotpDevice.objects.all().delete()
    first = recovery.prepare("admin-one", new_admin=True)
    second = recovery.prepare("admin-two", new_admin=True)
    for prepared in (first, second):
        recovery.set_password(prepared, "synthetic-pass-" + "x" * 8, "synthetic-pass-" + "x" * 8)
        assert recovery.verify_code(
            prepared, code_at(prepared.secret, view_clock()), clock=view_clock
        )
    recovery.commit(first, clock=view_clock)
    with pytest.raises(recovery.RecoveryAbortedError) as late:
        recovery.commit(second, clock=view_clock)
    assert late.value.reason == "usable-admin-exists"
    assert not Account.objects.filter(username="admin-two").exists()


# --- AC-43: aborts change nothing --------------------------------------------------------------


@pytest.mark.parametrize(
    ("step", "reason"),
    [
        ("mismatch", "password-mismatch"),
        ("policy", "password-policy"),
        ("wrong-code", "code-not-verified"),
        ("unknown", "unknown-account"),
        ("no-ring", "key-ring-unavailable"),
        ("bad-marker", "key-ring-unavailable"),
    ],
)
def test_aborted_recovery_changes_nothing(
    admin: Admin, view_clock: Clock, key_ring: Path, step: str, reason: str
) -> None:
    browser = Browser("192.0.2.60")
    signed = sign_in(
        browser, admin.username, admin.password, totp_code=code_at(admin.secret, view_clock())
    )
    assert signed.status_code == 200, signed.content
    before = snapshot()
    with pytest.raises(recovery.RecoveryAbortedError) as stopped:
        if step == "unknown":
            recovery.prepare("nobody")
        if step == "no-ring":
            for path in key_ring.iterdir():
                path.unlink()
        if step == "bad-marker":
            (key_ring / "active").write_bytes(b"\xff\xfe")
            (key_ring / "active").chmod(0o600)
        prepared = recovery.prepare(admin.username)
        if step == "mismatch":
            recovery.set_password(prepared, "synthetic-pass-aaaa", "synthetic-pass-bbbb")
        if step == "policy":
            recovery.set_password(prepared, "password1234", "password1234")
        recovery.set_password(prepared, "synthetic-pass-cccc", "synthetic-pass-cccc")
        if step == "wrong-code":
            wrong = f"{(int(code_at(prepared.secret, view_clock())) + 1) % 10**6:06d}"
            assert not recovery.verify_code(prepared, wrong, clock=view_clock)
        recovery.commit(prepared, clock=view_clock)
    assert stopped.value.reason == reason
    recovery.abort(stopped.value.reason, clock=view_clock)
    assert snapshot() == before
    assert browser.get("/api/v1/session").status_code == 200  # the session still works
    assert aborted_reasons() == [reason]
    assert not SecurityEvent.objects.filter(action="host-recovery-completed").exists()


@pytest.mark.parametrize("failure", ["audit", "database", "interrupt"])
def test_failure_inside_the_transaction_rolls_everything_back(
    admin: Admin, view_clock: Clock, failure: str
) -> None:
    browser = Browser("192.0.2.61")
    signed = sign_in(
        browser, admin.username, admin.password, totp_code=code_at(admin.secret, view_clock())
    )
    assert signed.status_code == 200, signed.content
    prepared = recovery.prepare(admin.username)
    recovery.set_password(prepared, "synthetic-pass-dddd", "synthetic-pass-dddd")
    assert recovery.verify_code(prepared, code_at(prepared.secret, view_clock()), clock=view_clock)
    before = snapshot()

    with pytest.MonkeyPatch.context() as patch:  # undone before the checks; view_clock stays
        if failure == "audit":
            original = SecurityEvent.objects.create

            def failing_create(**kwargs: Any) -> Any:
                if kwargs.get("action") == "host-recovery-completed":
                    raise RuntimeError("audit sink down (synthetic)")
                return original(**kwargs)

            patch.setattr(SecurityEvent.objects, "create", failing_create)
        else:
            error: BaseException = (
                KeyboardInterrupt()
                if failure == "interrupt"
                else RuntimeError("synthetic db error")
            )

            def failing_revoke(records: list[SessionRecord]) -> int:
                raise error

            patch.setattr(recovery, "revoke", failing_revoke)

        if failure == "interrupt":
            with pytest.raises(KeyboardInterrupt):
                recovery.commit(prepared, clock=view_clock)
        else:
            with pytest.raises(recovery.RecoveryAbortedError) as stopped:
                recovery.commit(prepared, clock=view_clock)
            assert stopped.value.reason == "database-error"
    assert snapshot() == before
    assert browser.get("/api/v1/session").status_code == 200
    assert not SecurityEvent.objects.filter(action="host-recovery-completed").exists()


def test_a_second_run_on_a_changed_account_is_refused(admin: Admin, view_clock: Clock) -> None:
    first = recovery.prepare(admin.username)
    second = recovery.prepare(admin.username)
    for prepared in (first, second):
        recovery.set_password(prepared, "synthetic-pass-eeee", "synthetic-pass-eeee")
        assert recovery.verify_code(
            prepared, code_at(prepared.secret, view_clock()), clock=view_clock
        )
    recovery.commit(first, clock=view_clock)
    after_first = snapshot()
    with pytest.raises(recovery.RecoveryAbortedError) as stale:
        recovery.commit(second, clock=view_clock)
    assert stale.value.reason == "account-changed"
    assert snapshot() == after_first


def test_abort_reason_is_bounded_and_the_event_failure_is_contained(
    view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    recovery.abort("free text with a secret-ish value", clock=view_clock)
    assert aborted_reasons() == ["database-error"]

    def broken(**kwargs: Any) -> Any:
        raise RuntimeError("audit sink down (synthetic)")

    monkeypatch.setattr(SecurityEvent.objects, "create", broken)
    recovery.abort("interrupted", clock=view_clock)  # does not raise


# --- AC-43: races with sign-in and re-enrolment ---------------------------------------------


def test_sign_in_holding_the_credential_check_is_revoked_by_the_later_commit(
    admin: Admin, view_clock: Clock
) -> None:
    """The session transaction holds ``FOR SHARE`` on the account; recovery's ``FOR UPDATE``
    waits for it, then revokes the session it created (commit order, D9)."""
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.70", clock=view_clock, origin=Origin()
    )
    prepared = recovery.prepare(admin.username)
    recovery.set_password(prepared, "synthetic-pass-ffff", "synthetic-pass-ffff")
    assert recovery.verify_code(prepared, code_at(prepared.secret, view_clock()), clock=view_clock)
    inside = threading.Event()
    release = threading.Event()
    outcome: dict[str, Any] = {}

    def create_session(verified: signin.Verified) -> None:
        signin.register_session(
            verified.account,
            "synthetic-session-key-" + secrets.token_hex(8),
            verified.level,
            now=view_clock(),
            address="192.0.2.70",
            agent="other",
        )
        inside.set()
        assert release.wait(30)

    def sign_in_thread() -> None:
        try:
            outcome["verified"] = signin.second_factor_step(
                str(pending.id),
                totp_code=code_at(admin.secret, view_clock()),
                recovery_code=None,
                address="192.0.2.70",
                clock=view_clock,
                origin=Origin(),
                create_session=create_session,
            )
        finally:
            connection.close()

    def recovery_thread() -> None:
        try:
            outcome["result"] = recovery.commit(prepared, clock=view_clock)
        finally:
            connection.close()

    a = threading.Thread(target=sign_in_thread)
    a.start()
    assert inside.wait(30)
    b = threading.Thread(target=recovery_thread)
    b.start()
    b.join(1.0)
    assert b.is_alive(), "recovery did not wait for the sign-in transaction"
    release.set()
    a.join(30)
    b.join(30)
    assert "verified" in outcome and outcome["result"].sessions_revoked == 1
    assert not SessionRecord.objects.exists()


def test_sign_in_that_verified_before_the_commit_cannot_finish_after_it(
    admin: Admin, view_clock: Clock
) -> None:
    pending = signin.password_step(
        admin.username, admin.password, address="192.0.2.71", clock=view_clock, origin=Origin()
    )
    recover(admin.username, new_password(), view_clock)
    with pytest.raises(signin.InvalidCredentialsError):
        signin.second_factor_step(
            str(pending.id),
            totp_code=code_at(admin.secret, view_clock()),
            recovery_code=None,
            address="192.0.2.71",
            clock=view_clock,
            origin=Origin(),
            create_session=lambda verified: None,
        )
    assert not SessionRecord.objects.exists()


def test_reenrolment_in_progress_is_cancelled_by_recovery(admin: Admin, view_clock: Clock) -> None:
    browser = Browser("192.0.2.72")
    restricted = sign_in(
        browser, admin.username, admin.password, recovery_code=admin.recovery_codes[0]
    )
    assert restricted.status_code == 200
    start = browser.send("POST", "/api/v1/session/totp")
    assert start.status_code == 200
    pending_secret = secret_bytes(start.json()["secret"])
    recover(admin.username, new_password(), view_clock)
    confirm = browser.send(
        "POST", "/api/v1/session/totp/confirm", {"totp_code": code_at(pending_secret, view_clock())}
    )
    assert confirm.status_code == 401
    assert list(TotpDevice.objects.values_list("state", flat=True)) == ["active"]


# --- AC-44: secrets stay out of events, logs and the database --------------------------------


def test_recovery_secrets_appear_nowhere(
    admin: Admin, view_clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    password = new_password()
    prepared, _ = recover(admin.username, password, view_clock)
    recovery.abort("interrupted", clock=view_clock)
    canaries = [password, prepared.secret_text, prepared.secret.hex()]
    canaries += prepared.recovery_codes + [c.replace("-", "") for c in prepared.recovery_codes]
    logs = "\n".join(r.getMessage() for r in caplog.records)
    stored = database_text()
    for canary in canaries:
        assert canary not in logs
        assert canary not in stored
    assert "secret=" not in repr(prepared) and password not in repr(prepared)
    assert prepared.secret_text not in repr(prepared)


# --- F-053 (PO-007): known rollback, confirmed success and unknown result --------------------


def ready(username: str, clock: Clock) -> recovery.Prepared:
    prepared = recovery.prepare(username, clock=clock)
    password = new_password()
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, clock()), clock=clock)
    return prepared


def test_database_failure_during_preparation_is_a_known_no_change(
    admin: Admin, view_clock: Clock
) -> None:
    before = snapshot()
    with pytest.MonkeyPatch.context() as patch:

        def broken(*args: Any, **kwargs: Any) -> Any:
            raise OperationalError("synthetic: database unreachable")

        patch.setattr(Account.objects, "filter", broken)
        with pytest.raises(recovery.RecoveryAbortedError) as refused:
            recovery.prepare(admin.username, clock=view_clock)
    assert refused.value.reason == "database-error"
    assert snapshot() == before


def _terminate_own_backend() -> None:
    """Disconnect the recovery transaction's connection before its COMMIT is sent."""
    pid = connection.connection.info.backend_pid
    other = psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True)
    with other:
        other.execute("SELECT pg_terminate_backend(%s)", [pid])


def test_disconnect_at_commit_is_uncertain_then_reconciled_as_not_changed(
    admin: Admin, view_clock: Clock
) -> None:
    before = snapshot()
    prepared = ready(admin.username, view_clock)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", _terminate_own_backend)
        with pytest.raises(recovery.RecoveryUncertainError) as unknown:
            recovery.commit(prepared, clock=view_clock)
    assert unknown.value.cause == "commit-not-acknowledged"
    assert prepared.reference is not None
    check = recovery.reconcile(prepared.reference, admin.username)
    assert check.status == "not-changed"
    assert snapshot() == before  # the server rolled the unacknowledged transaction back
    assert aborted_reasons() == []  # nothing appended while the result was unknown


@pytest.mark.parametrize("ending", ["lost-acknowledgement", "interrupt-after-commit"])
def test_failure_right_after_an_applied_commit_reconciles_as_recovered(
    admin: Admin, view_clock: Clock, ending: str
) -> None:
    """The COMMIT took effect, but the caller saw an error or an interrupt afterwards."""
    browser = Browser("192.0.2.80")
    assert (
        sign_in(
            browser, admin.username, admin.password, totp_code=code_at(admin.secret, view_clock())
        ).status_code
        == 200
    )
    prepared = ready(admin.username, view_clock)

    def after_commit() -> None:
        if ending == "lost-acknowledgement":
            raise OperationalError("synthetic: acknowledgement lost")
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", lambda: transaction.on_commit(after_commit))
        with pytest.raises(recovery.RecoveryUncertainError) as unknown:
            recovery.commit(prepared, clock=view_clock)
    expected = {
        "lost-acknowledgement": "commit-not-acknowledged",
        "interrupt-after-commit": "interrupted-at-commit",
    }
    assert unknown.value.cause == expected[ending]
    assert prepared.reference is not None
    check = recovery.reconcile(prepared.reference, admin.username)
    assert (check.status, check.credential_version, check.sessions_revoked) == (
        "recovered",
        prepared.credential_version + 1,
        1,
    )
    assert not SessionRecord.objects.exists()
    assert aborted_reasons() == []


def test_reconcile_tells_a_later_change_apart(admin: Admin, view_clock: Clock) -> None:
    first, _ = recover(admin.username, new_password(), view_clock)
    view_clock.advance(seconds=31)
    second, _ = recover(admin.username, new_password(), view_clock)
    assert first.reference is not None and second.reference is not None
    check = recovery.reconcile(first.reference, admin.username)
    assert (check.status, check.credential_version, check.sessions_revoked) == (
        "superseded",
        3,
        0,
    )
    check = recovery.reconcile(second.reference, admin.username)
    assert (check.status, check.credential_version) == ("recovered", 3)


# --- F-054 (PO-007): re-enrolment writes serialised with recovery ----------------------------


def signed_in_record(admin: Admin, clock: Clock) -> SessionRecord:
    account = Account.objects.get(username=admin.username)
    return signin.register_session(
        account,
        "synthetic-session-key-" + secrets.token_hex(8),
        "authenticated",
        now=clock(),
        address="192.0.2.90",
        agent="other",
    )


def wait_for_lock_waiter(timeout: float = 20.0) -> bool:
    """True once another connection waits for a row lock (deterministic ordering check)."""
    deadline = time.monotonic() + timeout
    with psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True) as probe:
        while time.monotonic() < deadline:
            row = probe.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted AND locktype IN "
                "('transactionid', 'tuple')"
            ).fetchone()
            if row and row[0] > 0:
                return True
            time.sleep(0.05)
    return False


def run(fn: Callable[[], Any], outcome: dict[str, Any], key: str) -> threading.Thread:
    def body() -> None:
        try:
            outcome[key] = fn()
        except BaseException as exc:
            outcome[key] = exc
        finally:
            connection.close()

    thread = threading.Thread(target=body)
    thread.start()
    return thread


def assert_recovered_state(prepared: recovery.Prepared, account_id: str) -> None:
    from identity import keyring

    devices = list(TotpDevice.objects.filter(account_id=account_id))
    assert [d.state for d in devices] == ["active"]  # no stale pending device
    ring = keyring.load()
    opened = keyring.open_sealed(ring, "totp", account_id, devices[0].sealed_secret)
    assert opened == prepared.secret  # the recovered device was not replaced
    assert RecoveryCode.objects.filter(account_id=account_id).count() == 10
    assert not SessionRecord.objects.filter(account_id=account_id).exists()  # none resurrected


@pytest.mark.parametrize("operation", ["start", "confirm"])
def test_reenrolment_holding_the_lock_finishes_first_then_recovery_replaces_it(
    admin: Admin, view_clock: Clock, operation: str
) -> None:
    record = signed_in_record(admin, view_clock)
    pending = None
    if operation == "confirm":
        pending = signin.start_totp_enrolment(record, now=view_clock())
    prepared = ready(admin.username, view_clock)
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold(_: str) -> None:
        inside.set()
        assert release.wait(30)

    def reenrol() -> Any:
        if operation == "start":
            return signin.start_totp_enrolment(record, now=view_clock())
        assert pending is not None
        return signin.confirm_totp_enrolment(
            record,
            code_at(secret_bytes(pending.secret), view_clock()),
            address="192.0.2.90",
            clock=view_clock,
            origin=Origin(),
            rotate_session=lambda: "synthetic-rotated-" + secrets.token_hex(8),
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(signin, "after_session_lock", hold)
        first = run(reenrol, outcome, "reenrol")
        assert inside.wait(30)
        second = run(lambda: recovery.commit(prepared, clock=view_clock), outcome, "recovery")
        assert wait_for_lock_waiter(), "recovery did not wait for the re-enrolment transaction"
        assert second.is_alive()
        release.set()
        first.join(30)
        second.join(30)
    # Compare type names only: the outcomes hold synthetic secrets that a failure report
    # would otherwise print (F-052 diagnostics rule).
    finished = type(outcome["reenrol"]).__name__
    assert finished in {"NewTotp", "list"}
    assert type(outcome["recovery"]).__name__ == "Result"
    assert outcome["recovery"].sessions_revoked == 1
    assert_recovered_state(prepared, str(record.account.pk))


@pytest.mark.parametrize("operation", ["start", "confirm"])
def test_reenrolment_after_a_recovery_commit_is_refused_and_writes_nothing(
    admin: Admin, view_clock: Clock, operation: str
) -> None:
    record = signed_in_record(admin, view_clock)
    pending = None
    if operation == "confirm":
        pending = signin.start_totp_enrolment(record, now=view_clock())
    prepared = ready(admin.username, view_clock)
    inside, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold() -> None:
        inside.set()
        assert release.wait(30)

    def reenrol() -> Any:
        if operation == "start":
            return signin.start_totp_enrolment(record, now=view_clock())
        assert pending is not None
        return signin.confirm_totp_enrolment(
            record,
            code_at(secret_bytes(pending.secret), view_clock()),
            address="192.0.2.90",
            clock=view_clock,
            origin=Origin(),
            rotate_session=lambda: "synthetic-rotated-" + secrets.token_hex(8),
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(recovery, "before_commit", hold)
        first = run(lambda: recovery.commit(prepared, clock=view_clock), outcome, "recovery")
        assert inside.wait(30)
        second = run(reenrol, outcome, "reenrol")
        assert wait_for_lock_waiter(), "re-enrolment did not wait for the recovery transaction"
        release.set()
        first.join(30)
        second.join(30)
    refused = type(outcome["reenrol"]).__name__
    assert type(outcome["recovery"]).__name__ == "Result"
    assert refused == "SessionRevokedError"
    assert_recovered_state(prepared, str(record.account.pk))
