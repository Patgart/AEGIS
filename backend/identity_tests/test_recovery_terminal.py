# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3a: the host recovery command ``python -m identity.recover`` on a pseudo-terminal
(ADR-034 r3 D9; AC-42, AC-43, AC-44, AC-49), against the test database and a real K1 ring.

The command runs as its own process with the pty as its controlling terminal, as an operator
would run it. The test types the password (echo off), reads the TOTP secret and the recovery
codes from the transcript, types a code from that secret, and watches ``/proc/<pid>/cmdline``
and ``/proc/<pid>/environ`` while the command runs. Synthetic data only.
"""

from __future__ import annotations

import os
import pty
import re
import secrets
import select
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone
from psycopg.conninfo import make_conninfo

from identity import keyring, totp
from identity.models import Account, EnrolmentState, RecoveryCode, SecurityEvent, TotpDevice
from identity.signin import TOTP_PURPOSE
from identity_tests.support import code_at, make_account, secret_bytes

pytestmark = pytest.mark.usefixtures("fresh_state")

BACKEND = Path(__file__).resolve().parents[1]
OLD_PASSWORD = "synthetic-old-pass-" + "q" * 6


def child_env(ring: Path) -> dict[str, str]:
    db = connection.settings_dict
    params = {
        "host": db["HOST"],
        "port": db["PORT"],
        "user": db["USER"],
        "password": db["PASSWORD"],
        "dbname": db["NAME"],
    }
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(BACKEND),
        "DJANGO_SETTINGS_MODULE": "apidev.identity_settings",
        "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND)]),
        "AEGIS_TEST_PG_DSN": make_conninfo(**{k: str(v) for k, v in params.items() if v}),
        "AEGIS_IDENTITY_KEYRING_DIR": str(ring),
    }


@dataclass
class Terminal:
    pid: int
    fd: int
    transcript: str = ""
    seen: list[str] = field(default_factory=list)  # cmdline and environ samples

    def _observe(self) -> None:
        for name in ("cmdline", "environ"):
            try:
                with open(f"/proc/{self.pid}/{name}", "rb") as handle:
                    self.seen.append(handle.read().decode(errors="replace"))
            except OSError:
                pass

    def expect(self, text: str, timeout: float = 60.0) -> str:
        deadline = time.monotonic() + timeout
        while text not in self.transcript:
            self._observe()
            if time.monotonic() > deadline:
                raise AssertionError(f"no {text!r} in transcript:\n{self.transcript}")
            ready, _, _ = select.select([self.fd], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(self.fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    raise AssertionError(f"terminal closed before {text!r}:\n{self.transcript}")
                self.transcript += chunk.decode(errors="replace")
        return self.transcript

    def send(self, data: str) -> None:
        self._observe()
        os.write(self.fd, data.encode())

    def line(self, data: str) -> None:
        self.send(data + "\r")

    def finish(self, timeout: float = 60.0) -> int:
        deadline = time.monotonic() + timeout
        while True:
            ready, _, _ = select.select([self.fd], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(self.fd, 4096)
                except OSError:
                    chunk = b""
                if chunk:
                    self.transcript += chunk.decode(errors="replace")
                    continue
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                os.close(self.fd)
                return os.waitstatus_to_exitcode(status)
            if time.monotonic() > deadline:
                os.kill(self.pid, signal.SIGKILL)
                raise AssertionError(f"command did not end:\n{self.transcript}")


def start(ring: Path, *args: str) -> Terminal:
    env = child_env(ring)
    argv = [sys.executable, "-m", "identity.recover", *args]
    pid, fd = pty.fork()
    if pid == 0:  # the child: the pty is its controlling terminal
        os.chdir(BACKEND)
        os.execve(sys.executable, argv, env)  # noqa: S606 - fixed interpreter and arguments
    return Terminal(pid, fd)


def setup_done() -> None:
    EnrolmentState.objects.update(
        state=EnrolmentState.COMPLETED,
        token_sha256=None,
        expires_at=None,
        completed_at=timezone.now(),
    )


@pytest.fixture
def operator(key_ring: Path) -> tuple[Account, bytes]:
    setup_done()
    return make_account("operator", OLD_PASSWORD, timezone.now())


def shown_secret(transcript: str) -> bytes:
    match = re.search(r"secret: ([A-Z2-7]+)", transcript)
    assert match, transcript
    return secret_bytes(match.group(1))


def shown_codes(transcript: str) -> list[str]:
    return re.findall(r"^  ([A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4}-[A-Z2-7]{4})\r?$", transcript, re.M)


def type_password(term: Terminal, first: str, second: str | None = None) -> None:
    term.expect("New password: ")
    term.line(first)
    term.expect("Repeat the new password: ")
    term.line(second if second is not None else first)


def state() -> tuple[Any, ...]:
    return (
        sorted(Account.objects.values_list("id", "password", "credential_version")),
        sorted(TotpDevice.objects.values_list("sealed_secret", "last_step")),
        sorted(RecoveryCode.objects.values_list("digest", flat=True)),
    )


def assert_no_password_leak(term: Terminal, password: str) -> None:
    assert password not in term.transcript  # echo off
    assert term.seen, "argv and environment were not observed"
    for sample in term.seen:
        assert password not in sample


# --- AC-42, AC-44, AC-48 --------------------------------------------------------------------


def test_recover_existing_account_on_a_terminal(
    operator: tuple[Account, bytes], key_ring: Path
) -> None:
    account, old_secret = operator
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(key_ring, "operator")
    type_password(term, password)
    term.expect("Current code from the new authenticator: ")
    secret = shown_secret(term.transcript)
    term.line(code_at(secret, timezone.now()))
    term.expect("press Enter to replace the credentials: ")
    codes = shown_codes(term.transcript)
    term.line("")
    assert term.finish() == 0
    assert "outcome: changed (sessions revoked: 0)" in term.transcript
    assert_no_password_leak(term, password)
    assert "identity.recover" in "".join(term.seen)  # the samples are from the command

    account.refresh_from_db()
    assert account.check_password(password) and not account.check_password(OLD_PASSWORD)
    assert account.credential_version == 2
    ring = keyring.load()
    device = TotpDevice.objects.get(account=account, state="active")
    assert keyring.open_sealed(ring, TOTP_PURPOSE, str(account.id), device.sealed_secret) == secret
    assert secret != old_secret
    assert len(codes) == 10
    stored = set(RecoveryCode.objects.filter(account=account).values_list("digest", flat=True))
    for shown in codes:
        plain = totp.normalise_recovery_code(shown)
        assert plain is not None
        digest = keyring.recovery_digest(ring, ring.active_id, str(account.id), plain)
        assert digest in stored
    event = SecurityEvent.objects.get(action="host-recovery-completed")
    assert event.target == f"{account.id}:sessions=0"


def test_new_admin_on_a_terminal(operator: tuple[Account, bytes], key_ring: Path) -> None:
    TotpDevice.objects.all().delete()  # no usable account left
    password = "synthetic-admin-" + secrets.token_hex(8)
    term = start(key_ring, "--new-admin", "rescue-admin", "--display-name", "Rescue Admin")
    type_password(term, password)
    term.expect("Current code from the new authenticator: ")
    term.line(code_at(shown_secret(term.transcript), timezone.now()))
    term.expect("press Enter to replace the credentials: ")
    term.line("")
    assert term.finish() == 0
    assert_no_password_leak(term, password)
    created = Account.objects.get(username="rescue-admin")
    assert created.display_name == "Rescue Admin" and created.check_password(password)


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
    operator: tuple[Account, bytes], key_ring: Path, ending: str, reason: str
) -> None:
    before = state()
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(key_ring, "operator")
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
            secret = shown_secret(term.transcript)
            wrong = f"{(int(code_at(secret, timezone.now())) + 500_000) % 10**6:06d}"
            for _ in range(3):
                term.line(wrong)
                time.sleep(0.2)
        elif ending == "ctrl-d-code":
            term.send("\x04")
        else:
            term.line(code_at(shown_secret(term.transcript), timezone.now()))
            term.expect("press Enter to replace the credentials: ")
            term.send("\x03")
    assert term.finish() == 1
    assert f"outcome: not changed ({reason})" in term.transcript
    assert_no_password_leak(term, password)
    assert "synthetic-partial" not in term.transcript
    assert state() == before
    assert list(
        SecurityEvent.objects.filter(action="host-recovery-aborted").values_list(
            "target", flat=True
        )
    ) == [reason]


def test_missing_key_ring_stops_before_any_prompt(
    operator: tuple[Account, bytes], key_ring: Path
) -> None:
    before = state()
    for path in key_ring.iterdir():
        path.unlink()
    term = start(key_ring, "operator")
    assert term.finish() == 1
    assert "outcome: not changed (key-ring-unavailable)" in term.transcript
    assert "New password" not in term.transcript
    assert state() == before


def test_refuses_without_a_terminal(operator: tuple[Account, bytes], key_ring: Path) -> None:
    """A password cannot be piped in: stdin and stdout must be a terminal."""
    before = state()
    piped = subprocess.run(
        [sys.executable, "-m", "identity.recover", "operator"],
        input="synthetic-piped-pass\nsynthetic-piped-pass\n",
        capture_output=True,
        text=True,
        env=child_env(key_ring),
        cwd=BACKEND,
        timeout=120,
        check=False,
    )
    assert piped.returncode == 1
    assert "outcome: not changed (no-terminal)" in piped.stdout
    assert state() == before
