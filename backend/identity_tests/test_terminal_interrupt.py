# SPDX-License-Identifier: AGPL-3.0-only
"""F-058 (COORD-20261222-PO-002): Ctrl-C at a recovery prompt ends the prompt in bounded time.

Deterministic regression at the read boundary. The prompt runs in a child process on a
pseudo-terminal. A helper thread is started first, then the main thread blocks SIGINT, so
the kernel delivers the signal to the helper: Python's C-level handler records it, but the
main thread's system call is not interrupted. That is exactly the state of the lost wake-up
seen under load in DEV-053 (signal handled just before the blocking ``read``), made certain
instead of rare. The bounded reader (``identity.recover.read_line``) must raise
``KeyboardInterrupt`` within a few seconds; the pre-F-058 reader (a plain blocking
``readline``, kept here as the control) must still be waiting. Synthetic input only.
"""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

import pytest

from identity_tests.support import db_conninfo
from identity_tests.terminal import TerminalStepError, child_env, start

PROGRAM = """
import os, signal, sys, threading, time
import django
django.setup()
from identity import recover
mode = sys.argv[1]
ready = threading.Event()
def helper():
    ready.set()
    while True:
        time.sleep(3600)
threading.Thread(target=helper, daemon=True).start()
ready.wait()
signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
try:
    if mode == "hidden":
        recover.read_hidden("New password: ")
    elif mode == "line":
        recover.prompt_line("Current code: ")
    else:  # control: the reader used before F-058
        sys.stdout.write("Current code: ")
        sys.stdout.flush()
        sys.stdin.readline()
except KeyboardInterrupt:
    print("interrupted-ok", flush=True)
    sys.exit(7)
print("returned", flush=True)
"""

PROMPTS = {"hidden": "New password: ", "line": "Current code: ", "legacy": "Current code: "}


def run(mode: str, ring: Path) -> tuple[bool, int | None, float]:
    """(ended in time, exit code, seconds from the signal to the end)."""
    term = start(child_env(ring, db_conninfo()), [sys.executable, "-c", PROGRAM, mode])
    term.expect(PROMPTS[mode])
    time.sleep(0.5)  # the reader is now waiting
    term.send("partial")  # typed but not finished, as in the I3a Ctrl-C case
    sent = time.monotonic()
    os.kill(term.pid, signal.SIGINT)
    try:
        code = term.finish(timeout=5.0 if mode != "legacy" else 3.0)
    except TerminalStepError:  # finish() killed the child
        return False, None, time.monotonic() - sent
    interrupted = term.shows("interrupted-ok")
    assert interrupted, "the prompt ended without KeyboardInterrupt"
    return True, code, time.monotonic() - sent


@pytest.mark.parametrize("mode", ["hidden", "line"])
def test_ctrl_c_ends_a_prompt_whose_read_was_not_interrupted(key_ring: Path, mode: str) -> None:
    ended, code, seconds = run(mode, key_ring)
    assert ended, "the prompt did not end after SIGINT"
    assert code == 7
    assert seconds < 2.0


def test_control_the_previous_blocking_reader_misses_the_signal(key_ring: Path) -> None:
    """Shows that the test reproduces F-058: the old reader keeps waiting for input."""
    ended, _, _ = run("legacy", key_ring)
    assert not ended, "control: the blocking reader ended, so the test does not reproduce F-058"


def _pipe_with(data: bytes, close: bool = True) -> int:
    read_end, write_end = os.pipe()
    os.write(write_end, data)
    if close:
        os.close(write_end)
    return read_end


def test_read_line_keeps_at_most_the_bound_and_consumes_the_rest() -> None:
    from identity.recover import MAX_LINE_BYTES, read_line

    fd = _pipe_with(b"x" * (MAX_LINE_BYTES + 900) + b"\nnext\r\n")
    try:
        first = read_line(fd)
        assert len(first) == MAX_LINE_BYTES
        assert read_line(fd) == "next"
        with pytest.raises(EOFError):
            read_line(fd)
    finally:
        os.close(fd)


def test_read_line_returns_a_partial_line_at_end_of_input() -> None:
    from identity.recover import read_line

    fd = _pipe_with(b"partial")
    try:
        assert read_line(fd) == "partial"
    finally:
        os.close(fd)
