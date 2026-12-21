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

Outcomes (F-053, design §8):

- ``outcome: recovered; sessions revoked at commit: N`` (exit 0): the commit is confirmed;
- ``outcome: not changed (<reason>)`` (exit 1): known rollback, or nothing was attempted;
  ``host-recovery-aborted`` is recorded (best effort);
- ``outcome: unknown (<cause>)`` (exit 3): the commit was not acknowledged and the result
  could not be established. No aborted event is written. The operator must not run recovery
  again before ``python -m identity.recover <username> --check <version>`` reports the
  result (``version`` is printed with the outcome).

An interruption (Ctrl-C) while the commit runs is deferred until the outcome is known and
reported; Ctrl-C before that point is a known rollback.

``--check <version>`` reports, without changing anything, whether a recovery committed after
the account had ``credential_version`` <version> (0 for a new administrator).

Exit codes: 0 recovered (or check: recovered), 1 not changed, 2 usage, 3 unknown or changed
again.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import signal
import sys
import termios
from types import FrameType
from typing import Any

CODE_TRIES = 3


def _say(text: str = "") -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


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
        line = sys.stdin.readline()
        if not line:
            raise EOFError
        return line.rstrip("\r\n")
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


def _check(username: str, version: int) -> int:
    from identity import recovery

    try:
        found = recovery.reconcile(username, version)
    except Exception as exc:  # reported as unknown, never as a result
        _say(f"check: unknown (database unavailable: {type(exc).__name__})")
        return 3
    if found.status == "recovered":
        _say(
            f"check: recovered (credential version {found.credential_version}; "
            f"sessions revoked at commit: {found.sessions_revoked})"
        )
        return 0
    if found.status == "not-changed":
        _say(f"check: not changed (credential version {version})")
        return 1
    _say(f"check: changed again (credential version {found.credential_version})")
    return 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m identity.recover")
    parser.add_argument("username")
    parser.add_argument("--new-admin", action="store_true", help="create an administrator")
    parser.add_argument("--display-name", default=None)
    parser.add_argument(
        "--check",
        type=int,
        metavar="VERSION",
        default=None,
        help="report whether a recovery committed after credential version VERSION",
    )
    args = parser.parse_args(argv)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
    from identity import recovery

    if args.check is not None:
        return _check(args.username, args.check)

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
            if recovery.verify_code(prepared, input("Current code from the new authenticator: ")):
                break
            _say("That code does not match.")
        else:
            raise recovery.RecoveryAbortedError("code-not-verified")
        _say()
        _say("New recovery codes (shown once; each works once):")
        for code in prepared.recovery_codes:
            _say(f"  {code}")
        input("Store them, then press Enter to replace the credentials: ")
    except recovery.RecoveryAbortedError as exc:
        reason = exc.reason
    except KeyboardInterrupt, EOFError:
        reason = "interrupted"
    if reason is not None:
        return _not_changed(reason)
    assert prepared is not None  # noqa: S101 - set whenever no reason was recorded
    with _DeferredInterrupt() as deferred:
        status = _commit(prepared)
        if deferred.received:
            _say("(Ctrl-C during the commit was held until the outcome was known.)")
    return status


def _not_changed(reason: str) -> int:
    from identity import recovery

    recovery.abort(reason)
    _say()
    _say(f"outcome: not changed ({reason})")
    return 1


def _commit(prepared: Any) -> int:
    from identity import recovery

    try:
        result = recovery.commit(prepared)
    except recovery.RecoveryAbortedError as exc:
        return _not_changed(exc.reason)
    except KeyboardInterrupt:  # before the COMMIT was issued: rolled back
        return _not_changed("interrupted")
    except recovery.RecoveryUncertainError as exc:
        return _reconcile(prepared, exc.cause)
    _say(f"outcome: recovered; sessions revoked at commit: {result.sessions_revoked}")
    return 0


def _reconcile(prepared: Any, cause: str) -> int:
    from identity import recovery

    version = prepared.credential_version
    try:
        found = recovery.reconcile(prepared.username, version, since=prepared.started_at)
    except Exception:  # the result stays unknown; never claim either
        found = None
    if found is not None and found.status == "recovered":
        _say(f"outcome: recovered; sessions revoked at commit: {found.sessions_revoked}")
        return 0
    if found is not None and found.status == "not-changed":
        return _not_changed("database-error")
    _say()
    _say(f"outcome: unknown ({cause}; credential version before recovery: {version})")
    _say(
        "Do not run recovery again yet. Check the result first with: "
        f"python -m identity.recover {prepared.username} --check {version}"
    )
    return 3


if __name__ == "__main__":
    sys.exit(main())
