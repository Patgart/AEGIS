# SPDX-License-Identifier: AGPL-3.0-only
"""INVESTIGATION (COORD-20261221-PO-012 informational follow-up): the two local 60 s Ctrl-C
timeouts of ``test_early_endings_change_nothing`` (``ctrl-c-password`` and
``ctrl-c-before-commit``, DEV-051). Not product code and not part of the identity suite.

Each trial runs the real ``python -m identity.recover`` on a pseudo-terminal exactly as the
I3a test does, sends Ctrl-C immediately after the prompt marker appears, and waits a bounded
time (``AEGIS_CTRL_C_WAIT``, default 10 s) for the command to end. A command that has not
ended is examined, sanitised and bounded: process state, kernel wait channel, current system
call number and first argument, and the SIGINT bit of the pending/blocked/caught signal masks
from ``/proc``; the identity test database's other backends from ``pg_stat_activity`` (state,
wait event and whether a transaction is open; never query text). Then Enter is sent once, and
the outcome and the credential state are recorded. Nothing is retried: every trial is
reported. Optional CPU load (``AEGIS_CTRL_C_LOAD`` busy processes) widens scheduling gaps.
No transcript, password, secret or code is printed: only fixed markers as booleans.
"""

from __future__ import annotations

import os
import secrets
import select
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from identity_tests.support import code_at
from identity_tests.terminal import Terminal, recover_argv, start
from identity_tests.test_recovery_terminal import (  # noqa: F401 - fixture import
    aborted,
    assert_no_leak,
    env,
    operator,  # used through usefixtures below
    shown_secret,
    state,
    type_password,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "operator")

TRIALS = int(os.environ.get("AEGIS_CTRL_C_TRIALS", "20"))
LOAD = int(os.environ.get("AEGIS_CTRL_C_LOAD", "0"))
WAIT = float(os.environ.get("AEGIS_CTRL_C_WAIT", "10"))
#: After the F-058 correction (COORD-20261222-PO-002): every trial must end without Enter.
REQUIRE_END = os.environ.get("AEGIS_CTRL_C_REQUIRE_END") == "1"
SIGINT_BIT = 1 << (signal.SIGINT - 1)
RESULTS: list[dict[str, Any]] = []


def ended(term: Terminal, seconds: float) -> int | None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        ready, _, _ = select.select([term.fd], [], [], 0.1)
        if ready:
            try:
                chunk = os.read(term.fd, 4096)
            except OSError:
                chunk = b""
            if chunk:
                term.transcript += chunk.decode(errors="replace")
                continue
        done, status = os.waitpid(term.pid, os.WNOHANG)
        if done:
            os.close(term.fd)
            return os.waitstatus_to_exitcode(status)
    return None


def proc_evidence(pid: int) -> dict[str, Any]:
    found: dict[str, Any] = {}
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        found["state"] = stat.rsplit(")", 1)[1].split()[0]
        found["wchan"] = Path(f"/proc/{pid}/wchan").read_text()[:40]
        syscall = Path(f"/proc/{pid}/syscall").read_text().split()
        found["syscall"] = syscall[0]
        found["syscall_arg0"] = syscall[1] if len(syscall) > 1 else ""
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in ("SigPnd", "ShdPnd", "SigBlk", "SigIgn", "SigCgt"):
                found[f"sigint_{key}"] = bool(int(value.strip(), 16) & SIGINT_BIT)
    except OSError as exc:
        found["proc_error"] = type(exc).__name__
    return found


def db_evidence() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT state, wait_event_type, wait_event, xact_start IS NOT NULL "
            "FROM pg_stat_activity WHERE datname = current_database() "
            "AND pid <> pg_backend_pid() AND backend_type = 'client backend'"
        )
        return [tuple(row) for row in cursor.fetchall()]


@pytest.fixture(scope="module", autouse=True)
def report() -> Any:
    yield
    hung = [r for r in RESULTS if r["hung"]]
    slowest = max((r["seconds"] for r in RESULTS), default=0.0)
    print(
        f"\nSUMMARY trials={len(RESULTS)} load={LOAD} wait={WAIT}s hung={len(hung)} "
        f"slowest={slowest}s require_end={REQUIRE_END}"
    )
    for case in ("ctrl-c-password", "ctrl-c-before-commit"):
        mine = [r for r in RESULTS if r["case"] == case]
        print(f"SUMMARY {case}: trials={len(mine)} hung={sum(r['hung'] for r in mine)}")


@pytest.fixture
def load() -> Any:
    burners = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(LOAD)]
    yield
    for burner in burners:
        burner.kill()
        burner.wait()


@pytest.mark.parametrize("trial", range(TRIALS))
@pytest.mark.parametrize("case", ["ctrl-c-password", "ctrl-c-before-commit"])
def test_ctrl_c_right_after_the_prompt(key_ring: Path, load: None, case: str, trial: int) -> None:
    before = state()
    password = "synthetic-new-" + secrets.token_hex(8)
    term = start(env(key_ring), recover_argv("operator"))
    if case == "ctrl-c-password":
        term.expect("New password: ")
        term.send("synthetic-partial")
        term.send("\x03")
    else:
        type_password(term, password)
        term.expect("Current code from the new authenticator: ")
        term.line(code_at(shown_secret(term), timezone.now()))
        term.expect("press Enter to replace the credentials: ")
        term.send("\x03")
    sent = time.monotonic()
    code = ended(term, WAIT)
    record: dict[str, Any] = {"case": case, "trial": trial, "hung": code is None}
    if code is None:
        record["proc"] = proc_evidence(term.pid)
        record["db"] = db_evidence()
        term.send("\r")  # one Enter, as an operator would press it; no retry of Ctrl-C
        code = ended(term, WAIT)
        if code is None:
            os.kill(term.pid, signal.SIGKILL)
            os.waitpid(term.pid, 0)
            record["killed"] = True
    record["seconds"] = round(time.monotonic() - sent, 2)
    record["exit"] = code
    record["not_changed_interrupted"] = term.shows("outcome: not changed (interrupted)")
    record["recovered"] = term.shows("outcome: recovered")
    record["traceback"] = term.shows("Traceback")
    record["credentials_unchanged"] = state() == before
    record["aborted_events"] = aborted()
    RESULTS.append(record)
    print(f"\nTRIAL {record}")
    assert record["credentials_unchanged"], "credentials changed after Ctrl-C"
    assert not record["recovered"], "recovery completed after Ctrl-C"
    assert record["aborted_events"] == ["interrupted"], "audit is not one bounded abort event"
    assert_no_leak(term, password, "synthetic-partial")
    if REQUIRE_END:
        assert not record["hung"], "the command did not end within the wait without Enter"
        assert record["exit"] == 1 and record["not_changed_interrupted"]
