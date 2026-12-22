# SPDX-License-Identifier: AGPL-3.0-only
"""Host emergency recovery command (ADR-034 r3 D9, increment I3a, COORD-20261221-PO-006/007).

``python -m identity.recover <username>`` restores access to an existing account;
``python -m identity.recover --new-admin <username> [--display-name NAME]`` creates an
administrator when no usable account exists. ``aegisctl identity recover`` (O1) will run it
in a one-off app container attached to the operator's terminal; in I3a it runs only with the
development settings (``apidev.identity_settings``) against a disposable database.

The command needs a terminal on stdin and stdout and refuses otherwise, so that the password
cannot come from a pipe, a file, an argument or the environment. It reads the new password
twice with echo off, shows the new TOTP secret and URI once, reads one current code from the
new authenticator (3 tries), shows the 10 new recovery codes once, waits for Enter, and only
then commits one transaction (see ``identity.recovery``).

Hidden input (F-052): echo is switched off with ``termios`` on the terminal itself and read
back; if echo cannot be switched off, or is still on, the command stops before the prompt
is shown and before anything is read (``echo-unavailable``). There is no fallback to visible
input (unlike ``getpass``, which warns and then reads with echo on).

Interruptible input (F-058, COORD-20261222-PO-002): every prompt is read by
``read_line``, which waits for input with ``select`` in slices of at most ``POLL_SECONDS``
and reads only when the terminal has data. Python acts on a received SIGINT only between
bytecodes; a plain blocking ``readline`` could therefore miss a Ctrl-C that arrived just
before the read started and wait for the next keystroke (DEV-053: 3 of 260 loaded trials).
With the bounded wait, Ctrl-C ends any prompt within one slice. A line is bounded to
``MAX_LINE_BYTES`` kept bytes (the rest of an overlong line is read and dropped, so the
password policy or the code check refuses it).

Outcomes (F-053, design §8), always for this attempt only (``identity.recovery``):

- ``outcome: recovered; sessions revoked at commit: N`` (exit 0): this attempt's commit is
  confirmed;
- ``outcome: recovered, then changed again (...)`` (exit 4): this attempt committed, and the
  account's credentials changed again afterwards; what this attempt showed is no longer
  current;
- ``outcome: not changed (<reason>)`` (exit 1): known rollback (before the ``COMMIT`` was
  issued, or this attempt's transaction is settled as aborted), or nothing was attempted;
  ``host-recovery-aborted`` is recorded (best effort) with the attempt reference;
- ``outcome: unknown (<cause>; attempt reference: R)`` (exit 3): the commit was not
  acknowledged and the result could not be established within the wait bound. No aborted
  event is written and nothing is claimed. The operator must not run recovery again before
  ``python -m identity.recover <username> --check R`` reports the result.

An interruption (Ctrl-C) while the commit runs is deferred until the outcome is known and
reported; Ctrl-C before that point is a known rollback.

``--check R`` reports, without changing anything, the result of the attempt with reference
``R`` (printed with an unknown outcome), polling for up to ``identity.recovery.SETTLE_WAIT``
seconds for its transaction to settle (a polling budget; connection and query time come on
top). A transaction too old for PostgreSQL's status is decided by the attempt's own completion
event alone; without that event the result stays unknown.

Exit codes: 0 recovered, 1 not changed, 2 usage, 3 unknown, 4 recovered then changed again.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import select
import signal
import sys
import termios
from types import FrameType
from typing import Any

CODE_TRIES = 3


def _say(text: str = "") -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


POLL_SECONDS = 0.2
MAX_LINE_BYTES = 4096


def read_line(fd: int) -> str:
    """One line from the terminal ``fd`` without an unbounded blocking call (F-058).

    Waits with ``select`` for at most ``POLL_SECONDS`` at a time, so a pending SIGINT raises
    ``KeyboardInterrupt`` within one slice; reads only when data is ready. End of input
    before a line (Ctrl-D on an empty line) raises ``EOFError``. At most ``MAX_LINE_BYTES``
    bytes are kept; the rest of an overlong line is consumed and dropped.
    """
    kept = bytearray()
    while True:
        ready, _, _ = select.select([fd], [], [], POLL_SECONDS)
        if not ready:
            continue
        byte = os.read(fd, 1)  # one byte: nothing after the line end is consumed
        if not byte:
            if kept:
                break
            raise EOFError
        if byte == b"\n":
            break
        if len(kept) < MAX_LINE_BYTES:
            kept += byte
    return kept.decode(errors="replace").rstrip("\r")


def prompt_line(prompt: str) -> str:
    """Show ``prompt`` and read one visible line (TOTP code, confirmation) with
    ``read_line``; replaces ``input()``, whose read is not interruptible in time (F-058)."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    return read_line(sys.stdin.fileno())


def read_hidden(prompt: str) -> str:
    """Read one line from the terminal with echo off, or refuse (F-052).

    Echo is disabled on stdin's terminal and the setting is read back before the prompt is
    written; any failure raises ``RecoveryAbortedError("echo-unavailable")`` before anything
    is read. The previous terminal settings are restored afterwards.
    """
    from identity.recovery import RecoveryAbortedError

    fd = sys.stdin.fileno()
    try:
        before = termios.tcgetattr(fd)
        hidden = list(before)
        hidden[3] &= ~termios.ECHO
        termios.tcsetattr(fd, termios.TCSAFLUSH, hidden)
    except termios.error, OSError:
        raise RecoveryAbortedError("echo-unavailable") from None
    try:
        try:
            echo_on = bool(termios.tcgetattr(fd)[3] & termios.ECHO)
        except termios.error, OSError:
            echo_on = True
        if echo_on:
            raise RecoveryAbortedError("echo-unavailable")
        sys.stdout.write(prompt)
        sys.stdout.flush()
        return read_line(fd)
    finally:
        with contextlib.suppress(termios.error, OSError):
            termios.tcsetattr(fd, termios.TCSAFLUSH, before)
        sys.stdout.write("\n")
        sys.stdout.flush()


class _DeferredInterrupt:
    """Hold Ctrl-C while the commit runs, so that the outcome is always established."""

    def __init__(self) -> None:
        self.received = False
        self._previous: Any = None

    def _handler(self, signum: int, frame: FrameType | None) -> None:
        self.received = True

    def __enter__(self) -> _DeferredInterrupt:
        self._previous = signal.signal(signal.SIGINT, self._handler)
        return self

    def __exit__(self, *exc: object) -> None:
        signal.signal(signal.SIGINT, self._previous)


def _check(username: str, reference: Any) -> int:
    from identity import recovery

    try:
        found = recovery.reconcile(reference, username)
    except Exception as exc:  # reported as unknown, never as a result
        found = recovery.Check("unknown", cause=f"database unavailable: {type(exc).__name__}")
    if found.status == "recovered":
        _say(
            f"check: recovered (credential version {found.credential_version}; "
            f"sessions revoked at commit: {found.sessions_revoked})"
        )
        return 0
    if found.status == "superseded":
        _say(
            "check: recovered, then changed again (credential version now "
            f"{found.credential_version}; sessions revoked at commit: {found.sessions_revoked})"
        )
        _say(SUPERSEDED_NOTE)
        return 4
    if found.status == "not-changed":
        _say("check: not changed (this attempt's transaction rolled back)")
        return 1
    _say(f"check: unknown ({found.cause})")
    _say("Do not run recovery again yet. Check again later with the same command.")
    return 3


SUPERSEDED_NOTE = (
    "The password, TOTP secret and recovery codes shown by this attempt are no longer current."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m identity.recover")
    parser.add_argument("username")
    parser.add_argument("--new-admin", action="store_true", help="create an administrator")
    parser.add_argument("--display-name", default=None)
    parser.add_argument(
        "--check",
        metavar="REFERENCE",
        default=None,
        help="report the result of the recovery attempt REFERENCE (printed when unknown)",
    )
    args = parser.parse_args(argv)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
    from identity import recovery

    if args.check is not None:
        try:
            reference = recovery.Reference.parse(args.check)
        except ValueError:
            parser.error("--check: not a recovery attempt reference")
        return _check(args.username, reference)

    reason = None
    prepared = None
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise recovery.RecoveryAbortedError("no-terminal")
        prepared = recovery.prepare(
            args.username, new_admin=args.new_admin, display_name=args.display_name
        )
        target = "new administrator" if args.new_admin else "account"
        _say(f"Host recovery for {target} {prepared.username!r}. Nothing changes until the end.")
        first = read_hidden("New password: ")
        second = read_hidden("Repeat the new password: ")
        recovery.set_password(prepared, first, second)
        del first, second
        _say()
        _say("Add this TOTP secret to the authenticator (shown once):")
        _say(f"  secret: {prepared.secret_text}")
        _say(f"  uri:    {prepared.uri}")
        for _ in range(CODE_TRIES):
            if recovery.verify_code(
                prepared, prompt_line("Current code from the new authenticator: ")
            ):
                break
            _say("That code does not match.")
        else:
            raise recovery.RecoveryAbortedError("code-not-verified")
        _say()
        _say("New recovery codes (shown once; each works once):")
        for code in prepared.recovery_codes:
            _say(f"  {code}")
        prompt_line("Store them, then press Enter to replace the credentials: ")
    except recovery.RecoveryAbortedError as exc:
        reason = exc.reason
    except KeyboardInterrupt, EOFError:
        reason = "interrupted"
    if reason is not None:
        return _not_changed(reason, "" if prepared is None else prepared.attempt)
    assert prepared is not None  # noqa: S101 - set whenever no reason was recorded
    with _DeferredInterrupt() as deferred:
        status = _commit(prepared)
        if deferred.received:
            _say("(Ctrl-C during the commit was held until the outcome was known.)")
    return status


def _not_changed(reason: str, attempt: str = "") -> int:
    from identity import recovery

    recovery.abort(reason, attempt=attempt)
    _say()
    _say(f"outcome: not changed ({reason})")
    return 1


def _commit(prepared: Any) -> int:
    from identity import recovery

    try:
        result = recovery.commit(prepared)
    except recovery.RecoveryAbortedError as exc:
        return _not_changed(exc.reason, prepared.attempt)
    except KeyboardInterrupt:  # before the COMMIT was issued: rolled back
        return _not_changed("interrupted", prepared.attempt)
    except recovery.RecoveryUncertainError as exc:
        return _reconcile(prepared, exc.cause)
    _say(f"outcome: recovered; sessions revoked at commit: {result.sessions_revoked}")
    return 0


def _reconcile(prepared: Any, cause: str) -> int:
    """Settle an unacknowledged commit of THIS attempt (F-053): only a confirmed commit is
    reported as recovered, only a settled rollback as not changed; otherwise unknown."""
    from identity import recovery

    reference = prepared.reference
    found = None
    if reference is not None:
        try:
            found = recovery.reconcile(reference, prepared.username)
        except Exception:  # the result stays unknown; never claim either
            found = None
    if found is not None and found.status == "recovered":
        _say(f"outcome: recovered; sessions revoked at commit: {found.sessions_revoked}")
        return 0
    if found is not None and found.status == "superseded":
        _say(
            "outcome: recovered, then changed again (credential version now "
            f"{found.credential_version}; sessions revoked at commit: {found.sessions_revoked})"
        )
        _say(SUPERSEDED_NOTE)
        return 4
    if found is not None and found.status == "not-changed":
        return _not_changed("database-error", prepared.attempt)
    _say()
    _say(f"outcome: unknown ({cause}; attempt reference: {reference})")
    _say(
        "Do not run recovery again yet. Check the result first with: "
        f"python -m identity.recover {prepared.username} --check {reference}"
    )
    return 3


if __name__ == "__main__":
    sys.exit(main())
