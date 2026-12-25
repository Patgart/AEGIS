# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3a: the host recovery command ``python -m identity.recover`` on a pseudo-terminal
(ADR-034 r3 D9; AC-42, AC-43, AC-44, AC-49; PO-007 F-052, F-053), against the test database
and a real K1 ring.

The command runs as its own process with the pty as its controlling terminal, as an operator
would run it. The test types the password, checks that echo is off while it does, reads the
TOTP secret and the recovery codes from the transcript, types a code from that secret, and
watches ``/proc/<pid>/cmdline`` and ``/proc/<pid>/environ`` while the command runs.

Diagnostics rule (F-052): secrets are only compared through booleans asserted with fixed
messages (``identity_tests/terminal.py``); failure reports use the short traceback style
(``conftest.py``). Synthetic data only.
"""

from __future__ import annotations

import re
import secrets
import subprocess
import termios
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest
from django.db import OperationalError, connection, transaction
from django.utils import timezone
from psycopg.conninfo import make_conninfo

from identity import keyring, recover, recovery, totp
from identity.models import Account, EnrolmentState, RecoveryCode, SecurityEvent, TotpDevice
from identity.signin import TOTP_PURPOSE
from identity_tests.support import code_at, db_conninfo, make_account, secret_bytes
from identity_tests.terminal import (
    BACKEND,
    Terminal,
    child_env,
    faulty_recover_argv,
    recover_argv,
    start,
)

pytestmark = pytest.mark.usefixtures("fresh_state")

OLD_PASSWORD = "synthetic-old-pass-" + "q" * 6


def env(ring: Path, **override: str) -> dict[str, str]:
    return child_env(ring, {**db_conninfo(), **override})


def setup_done() -> None:
    EnrolmentState.objects.update(
        state=EnrolmentState.COMPLETED,
        token_sha256=None,
        expires_at=None,
        completed_at=timezone.now(),
    )


@pytest.fixture
def operator(key_ring: Path) -> Account:
    setup_done()
    account, _ = make_account("operator", OLD_PASSWORD, timezone.now())
    created: Account = account
    return created


def shown_secret(term: Terminal) -> bytes:
    match = re.search(r"secret: ([A-Z2-7]+)", term.transcript)
    found = match is not None
    assert found, "no TOTP secret shown"
    assert match is not None
    return secret_bytes(match.group(1))


def shown_codes(term: Terminal) -> list[str]:
    pattern = r"^  ([A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4})\r?$"
    return re.findall(pattern, term.transcript, re.M)


def echo_is_off(term: Terminal) -> bool:
    return not termios.tcgetattr(term.fd)[3] & termios.ECHO


def type_password(term: Terminal, first: str, second: str | None = None) -> None:
    term.expect("New password: ")
    hidden = echo_is_off(term)
    assert hidden, "echo is on at the first password prompt"
    term.line(first)
    term.expect("Repeat the new password: ")
    hidden = echo_is_off(term)
    assert hidden, "echo is on at the second password prompt"
    term.line(second if second is not None else first)


def state() -> tuple[Any, ...]:
    return (
        sorted(Account.objects.values_list("id", "password", "credential_version")),
        sorted(TotpDevice.objects.values_list("sealed_secret", "last_step")),
        sorted(RecoveryCode.objects.values_list("digest", flat=True)),
    )


def aborted() -> list[str]:
    return list(
        SecurityEvent.objects.filter(action="host-recovery-aborted").values_list(
            "target", flat=True
        )
    )


def assert_no_leak(term: Terminal, *values: str) -> None:
    shown = term.shows_any(list(values))
    assert not shown, "a typed secret appears in the transcript (echo)"
    observed = term.observed()
    assert observed, "argv and environment were not observed"
    exposed = term.argv_or_environment_contains(list(values))
    assert not exposed, "a typed secret appears in argv or the environment"


def finish_recovery(term: Terminal, password: str) -> tuple[bytes, list[str]]:
    type_password(term, password)
    term.expect("Current code from the new authenticator: ")
    secret = shown_secret(term)
    term.line(code_at(secret, timezone.now()))
    term.expect("press Enter to replace the credentials: ")
    return secret, shown_codes(term)


# --- AC-42, AC-44, AC-48; F-052 normal hidden input --------------------------------------


def test_recover_existing_account_on_a_terminal(operator: Account, key_ring: Path) -> None:
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(env(key_ring), recover_argv("operator"))
    secret, codes = finish_recovery(term, password)
    term.line("")
    assert term.finish() == 0
    reported = term.shows("outcome: recovered; sessions revoked at commit: 0")
    assert reported, "success outcome line missing"
    assert_no_leak(term, password)
    own = any("identity.recover" in sample for sample in term.seen)
    assert own, "the samples are not from the command"

    account = Account.objects.get(id=operator.id)
    new_ok = account.check_password(password)
    old_ok = account.check_password(OLD_PASSWORD)
    assert new_ok and not old_ok, "password not replaced"
    assert account.credential_version == 2
    ring = keyring.load()
    device = TotpDevice.objects.get(account=account, state="active")
    same = keyring.open_sealed(ring, TOTP_PURPOSE, str(account.id), device.sealed_secret) == secret
    assert same, "stored TOTP secret differs from the one shown"
    assert len(codes) == 10
    stored = set(RecoveryCode.objects.filter(account=account).values_list("digest", flat=True))
    digests = set()
    for shown in codes:
        plain = totp.normalise_recovery_code(shown)
        if plain is not None:
            digests.add(keyring.recovery_digest(ring, ring.active_id, str(account.id), plain))
    matches = digests == stored
    assert matches, "shown recovery codes differ from the stored digests"
    event = SecurityEvent.objects.get(action="host-recovery-completed")
    assert event.target == f"{account.id}:sessions=0"


def test_new_admin_on_a_terminal(operator: Account, key_ring: Path) -> None:
    TotpDevice.objects.all().delete()  # no usable account left
    password = "synthetic-admin-" + secrets.token_hex(8)
    argv = recover_argv("--new-admin", "rescue-admin", "--display-name", "Rescue Admin")
    term = start(env(key_ring), argv)
    finish_recovery(term, password)
    term.line("")
    assert term.finish() == 0
    assert_no_leak(term, password)
    created = Account.objects.get(username="rescue-admin")
    works = created.check_password(password)
    assert created.display_name == "Rescue Admin" and works


# --- F-052: echo control that fails or does not take effect -----------------------------


@pytest.mark.parametrize(
    ("fault", "prompt"),
    [
        ("fail-1", "first"),
        ("keep-echo-1", "first"),
        ("fail-3", "second"),
        ("keep-echo-3", "second"),
    ],
)
def test_echo_control_failure_refuses_before_reading(
    operator: Account, key_ring: Path, fault: str, prompt: str
) -> None:
    before = state()
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(env(key_ring), faulty_recover_argv(fault, "operator"))
    if prompt == "second":
        term.expect("New password: ")
        term.line(password)
    term.expect("outcome: not changed (echo-unavailable)")
    assert term.finish() == 1
    if prompt == "first":
        asked = term.shows("New password: ")
        assert not asked, "the first prompt was shown although echo could not be disabled"
    asked_again = term.shows("Repeat the new password: ")
    assert not asked_again, "the second prompt was shown although echo could not be disabled"
    fallback = term.shows("may be echoed") or term.shows("Traceback")
    assert not fallback, "fallback warning or traceback in the transcript"
    assert_no_leak(term, password)
    assert state() == before
    assert aborted() == ["echo-unavailable"]


# --- AC-43: every early ending changes nothing --------------------------------------------


@pytest.mark.parametrize(
    ("ending", "reason"),
    [
        ("mismatch", "password-mismatch"),
        ("wrong-codes", "code-not-verified"),
        ("ctrl-c-password", "interrupted"),
        ("ctrl-d-code", "interrupted"),
        ("ctrl-c-before-commit", "interrupted"),
    ],
)
def test_early_endings_change_nothing(
    operator: Account, key_ring: Path, ending: str, reason: str
) -> None:
    before = state()
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(env(key_ring), recover_argv("operator"))
    if ending == "ctrl-c-password":
        term.expect("New password: ")
        term.send("synthetic-partial")
        term.send("\x03")
    elif ending == "mismatch":
        type_password(term, password, password + "-different")
    else:
        type_password(term, password)
        term.expect("Current code from the new authenticator: ")
        if ending == "wrong-codes":
            secret = shown_secret(term)
            wrong = f"{(int(code_at(secret, timezone.now())) + 500_000) % 10**6:06d}"
            for _ in range(3):
                term.line(wrong)
                time.sleep(0.2)
        elif ending == "ctrl-d-code":
            term.send("\x04")
        else:
            term.line(code_at(shown_secret(term), timezone.now()))
            term.expect("press Enter to replace the credentials: ")
            term.send("\x03")
    assert term.finish() == 1
    reported = term.shows(f"outcome: not changed ({reason})")
    assert reported, "not-changed outcome line missing"
    assert_no_leak(term, password, password + "-different", "synthetic-partial")
    assert state() == before
    assert aborted() == [reason]


def test_missing_key_ring_stops_before_any_prompt(operator: Account, key_ring: Path) -> None:
    before = state()
    for path in key_ring.iterdir():
        path.unlink()
    term = start(env(key_ring), recover_argv("operator"))
    assert term.finish() == 1
    reported = term.shows("outcome: not changed (key-ring-unavailable)")
    asked = term.shows("New password")
    assert reported and not asked, "missing ring not refused before the prompts"
    assert state() == before


def test_refuses_without_a_terminal(operator: Account, key_ring: Path) -> None:
    """A password cannot be piped in: stdin and stdout must be a terminal."""
    before = state()
    piped = subprocess.run(
        recover_argv("operator"),
        input="synthetic-piped-pass\nsynthetic-piped-pass\n",
        capture_output=True,
        text=True,
        env=env(key_ring),
        cwd=BACKEND,
        timeout=120,
        check=False,
    )
    assert piped.returncode == 1
    reported = "outcome: not changed (no-terminal)" in piped.stdout
    assert reported, "no-terminal outcome line missing"
    assert state() == before


# --- F-053: database failure before the prompts; interruption during the commit -----------


def test_database_unavailable_before_the_prompts_is_a_bounded_refusal(
    operator: Account, key_ring: Path
) -> None:
    with socket_closed_port() as port:
        term = start(env(key_ring, port=str(port)), recover_argv("operator"))
        assert term.finish() == 1
    reported = term.shows("outcome: not changed (database-error)")
    assert reported, "database-error outcome line missing"
    asked = term.shows("New password")
    raw = term.shows("Traceback") or term.shows("connection failed")
    assert not asked and not raw, "prompt shown or unbounded error output"


class socket_closed_port:  # noqa: N801 - used as a context manager
    """A local TCP port with nothing listening (bound, then closed)."""

    def __enter__(self) -> int:
        import socket

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return int(probe.getsockname()[1])

    def __exit__(self, *exc: object) -> None:
        return None


def test_interrupt_during_the_commit_is_held_until_the_outcome_is_known(
    operator: Account, key_ring: Path
) -> None:
    """Ctrl-C while the commit waits for the account lock does not leave an unknown result:
    the commit finishes and its confirmed outcome is reported."""
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(env(key_ring), recover_argv("operator"))
    finish_recovery(term, password)
    with psycopg.connect(make_conninfo(**db_conninfo())) as blocker:
        blocker.execute(
            "SELECT id FROM identity_account WHERE id = %s FOR UPDATE", [str(operator.id)]
        )
        term.line("")
        assert wait_for_waiter(), "the recovery commit did not wait for the account lock"
        term.send("\x03")
        time.sleep(0.5)
        blocker.rollback()
    assert term.finish() == 0
    reported = term.shows("outcome: recovered; sessions revoked at commit: 0")
    held = term.shows("held until the outcome was known")
    assert reported and held, "interrupt during the commit not handled"
    account = Account.objects.get(id=operator.id)
    works = account.check_password(password)
    assert works and account.credential_version == 2
    assert aborted() == []


def wait_for_waiter(timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    with psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True) as probe:
        while time.monotonic() < deadline:
            row = probe.execute("SELECT count(*) FROM pg_locks WHERE NOT granted").fetchone()
            if row and row[0] > 0:
                return True
            time.sleep(0.05)
    return False


# --- F-053: outcome reporting (in process, with commit faults) ----------------------------


def prepared_for(username: str) -> recovery.Prepared:
    prepared = recovery.prepare(username)
    password = "synthetic-new-" + secrets.token_hex(8)
    recovery.set_password(prepared, password, password)
    found = recovery.verify_code(prepared, code_at(prepared.secret, timezone.now()))
    assert found, "confirmation code not accepted"
    return prepared


def _disconnect() -> None:
    pid = connection.connection.info.backend_pid
    with psycopg.connect(make_conninfo(**db_conninfo()), autocommit=True) as other:
        other.execute("SELECT pg_terminate_backend(%s)", [pid])


def _lost_ack() -> None:
    def raise_after_commit() -> None:
        raise OperationalError("synthetic: acknowledgement lost")

    transaction.on_commit(raise_after_commit)


@pytest.mark.parametrize(
    ("fault", "reconcilable", "code", "line", "aborted_events"),
    [
        ("disconnect", True, 1, "outcome: not changed (database-error)", ["database-error"]),
        ("lost-ack", True, 0, "outcome: recovered; sessions revoked at commit: 0", []),
        (
            "lost-ack",
            False,
            3,
            "outcome: unknown (commit-not-acknowledged; attempt reference: ",
            [],
        ),
        (
            "disconnect",
            False,
            3,
            "outcome: unknown (commit-not-acknowledged; attempt reference: ",
            [],
        ),
    ],
)
def test_outcome_is_reported_only_when_known(
    operator: Account,
    key_ring: Path,
    capsys: pytest.CaptureFixture[str],
    fault: str,
    reconcilable: bool,
    code: int,
    line: str,
    aborted_events: list[str],
) -> None:
    prepared = prepared_for("operator")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            recovery, "before_commit", _disconnect if fault == "disconnect" else _lost_ack
        )
        if not reconcilable:

            def unreachable(*args: Any, **kwargs: Any) -> Any:
                raise OperationalError("synthetic: database unreachable")

            patch.setattr(recovery, "reconcile", unreachable)
        status = recover._commit(prepared)
    out = capsys.readouterr().out
    assert status == code
    assert line in out
    reference = prepared.reference
    assert reference is not None
    if code == 3:
        assert f"attempt reference: {reference})" in out
        assert "Do not run recovery again yet" in out
        assert f"python -m identity.recover operator --check {reference}" in out
        assert "not changed" not in out and "recovered" not in out
    assert aborted() == aborted_events
    attempts = set(
        SecurityEvent.objects.filter(action__startswith="host-recovery-").values_list(
            "request_id", flat=True
        )
    )
    assert attempts <= {prepared.attempt}  # every event names this attempt
    applied = Account.objects.get(id=operator.id).credential_version == 2
    assert applied == (fault == "lost-ack")


def aborted_xid() -> int:
    """The id of a real transaction that rolled back (synthetic, nothing written)."""
    with psycopg.connect(make_conninfo(**db_conninfo())) as other:
        row = other.execute("SELECT pg_current_xact_id()::text").fetchone()
        assert row is not None
        other.rollback()
    return int(row[0])


def test_check_reports_the_result_without_changing_anything(
    operator: Account, key_ring: Path
) -> None:
    prepared = prepared_for("operator")
    recovery.commit(prepared)
    before = state()
    events = SecurityEvent.objects.count()

    def check(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            recover_argv("operator", "--check", *argv),
            capture_output=True,
            text=True,
            env=env(key_ring),
            cwd=BACKEND,
            timeout=120,
            check=False,
        )

    done = check(str(prepared.reference))
    assert done.returncode == 0
    assert "check: recovered (credential version 2; sessions revoked at commit: 0)" in done.stdout
    rolled_back = recovery.Reference(recovery.new_attempt(), aborted_xid(), 2)
    same = check(str(rolled_back))
    assert same.returncode == 1
    assert "check: not changed (this attempt's transaction rolled back)" in same.stdout
    malformed = check("1")
    assert malformed.returncode == 2
    assert "not a recovery attempt reference" in malformed.stderr
    assert state() == before
    assert SecurityEvent.objects.count() == events  # read-only: no event either


def test_check_with_the_database_unavailable_is_unknown(operator: Account, key_ring: Path) -> None:
    prepared = prepared_for("operator")
    recovery.commit(prepared)
    with socket_closed_port() as port:
        result = subprocess.run(
            recover_argv("operator", "--check", str(prepared.reference)),
            capture_output=True,
            text=True,
            env=env(key_ring, port=str(port)),
            cwd=BACKEND,
            timeout=120,
            check=False,
        )
    assert result.returncode == 3
    assert "check: unknown (database unavailable: OperationalError)" in result.stdout
    assert "Do not run recovery again yet" in result.stdout
    assert "Traceback" not in result.stdout + result.stderr
