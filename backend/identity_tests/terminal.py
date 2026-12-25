# SPDX-License-Identifier: AGPL-3.0-only
"""Pseudo-terminal driver for the host recovery command tests (I3a, PO-007 F-052).

The command runs as its own process with the pty as its controlling terminal. The driver
samples ``/proc/<pid>/cmdline`` and ``/proc/<pid>/environ`` while the command runs.

Diagnostics rule: the transcript and the samples can hold synthetic secrets (the typed
password if echo were on, the shown TOTP secret and recovery codes). They are never part of
a ``repr`` or of a failure message, and checks against them return booleans that tests assert
with fixed messages. ``identity_tests/test_terminal_diagnostics.py`` proves this by running
failing probes in a separate pytest and scanning its whole output for the canary values.
"""

from __future__ import annotations

import os
import pty
import select
import signal
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from psycopg.conninfo import make_conninfo

BACKEND = Path(__file__).resolve().parents[1]


class TerminalStepError(AssertionError):
    """A terminal step failed; the message names only the fixed marker that was expected."""


def child_env(ring: Path, conninfo: dict[str, str]) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(BACKEND),
        "DJANGO_SETTINGS_MODULE": "apidev.identity_settings",
        "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND)]),
        "AEGIS_TEST_PG_DSN": make_conninfo(**conninfo),
        "AEGIS_IDENTITY_KEYRING_DIR": str(ring),
    }


@dataclass
class Terminal:
    pid: int
    fd: int
    transcript: str = field(default="", repr=False)
    seen: list[str] = field(default_factory=list, repr=False)  # cmdline and environ samples

    def _observe(self) -> None:
        for name in ("cmdline", "environ"):
            try:
                with open(f"/proc/{self.pid}/{name}", "rb") as handle:
                    self.seen.append(handle.read().decode(errors="replace"))
            except OSError:
                pass

    def expect(self, marker: str, timeout: float = 60.0) -> None:
        """Wait for a fixed marker (a prompt or an outcome line) in the transcript."""
        deadline = time.monotonic() + timeout
        while marker not in self.transcript:
            self._observe()
            if time.monotonic() > deadline:
                raise TerminalStepError(f"timed out waiting for the marker {marker!r}")
            ready, _, _ = select.select([self.fd], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(self.fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    raise TerminalStepError(f"terminal closed before the marker {marker!r}")
                self.transcript += chunk.decode(errors="replace")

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
                raise TerminalStepError("the command did not end")

    # Boolean checks: assert them with a fixed message, never compare the text itself.

    def shows(self, marker: str) -> bool:
        return marker in self.transcript

    def shows_any(self, values: list[str]) -> bool:
        return any(value and value in self.transcript for value in values)

    def observed(self) -> bool:
        return bool(self.seen)

    def argv_or_environment_contains(self, values: list[str]) -> bool:
        return any(value and value in sample for sample in self.seen for value in values)


def start(env: dict[str, str], argv: list[str]) -> Terminal:
    """Run ``argv`` (an interpreter command line) with the pty as controlling terminal."""
    pid, fd = pty.fork()
    if pid == 0:  # the child
        os.chdir(BACKEND)
        os.execve(argv[0], argv, env)  # noqa: S606 - fixed interpreter and arguments
    return Terminal(pid, fd)


def recover_argv(*args: str) -> list[str]:
    return [sys.executable, "-m", "identity.recover", *args]


#: Runs ``identity.recover`` with ``termios.tcsetattr`` patched (``-c`` program text; the
#: first argument selects the fault). Faults: ``fail-<n>`` raises ``termios.error`` on the
#: n-th call; ``keep-echo-<n>`` makes the n-th call a no-op, so echo stays on. Calls 1 and 3
#: switch echo off for the first and second password prompt; 2 and 4 restore.
FAULTY_TERMIOS = """
import runpy, sys, termios
fault = sys.argv.pop(1)
kind, _, number = fault.rpartition("-")
real = termios.tcsetattr
calls = [0]
def patched(fd, when, attributes):
    calls[0] += 1
    if calls[0] == int(number):
        if kind == "fail":
            raise termios.error(5, "synthetic: cannot change terminal settings")
        if kind == "keep-echo":
            return None
    return real(fd, when, attributes)
termios.tcsetattr = patched
sys.argv[0] = "identity.recover"
runpy.run_module("identity.recover", run_name="__main__", alter_sys=True)
"""


def faulty_recover_argv(fault: str, *args: str) -> list[str]:
    return [sys.executable, "-c", FAULTY_TERMIOS, fault, *args]
