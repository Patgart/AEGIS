# SPDX-License-Identifier: AGPL-3.0-only
"""Host emergency recovery command (ADR-034 r3 D9, increment I3a, COORD-20261221-PO-006).

``python -m identity.recover <username>`` restores access to an existing account;
``python -m identity.recover --new-admin <username> [--display-name NAME]`` creates an
administrator when no usable account exists. ``aegisctl identity recover`` (O1) will run it
in a one-off app container attached to the operator's terminal; in I3a it runs only with the
development settings (``apidev.identity_settings``) against a disposable database.

The command needs a terminal on stdin and stdout and refuses otherwise, so that the password
cannot come from a pipe, a file, an argument or the environment. It reads the new password
twice with echo off, shows the new TOTP secret and URI once, reads one current code from the
new authenticator (3 tries), shows the 10 new recovery codes once, waits for Enter, and only
then commits one transaction (see ``identity.recovery``). Any other ending changes nothing,
prints ``outcome: not changed (<reason>)`` and records ``host-recovery-aborted``.

Exit codes: 0 changed, 1 not changed, 2 usage.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

CODE_TRIES = 3


def _say(text: str = "") -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m identity.recover")
    parser.add_argument("username")
    parser.add_argument("--new-admin", action="store_true", help="create an administrator")
    parser.add_argument("--display-name", default=None)
    args = parser.parse_args(argv)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
    from identity import recovery

    reason = None
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise recovery.RecoveryAbortedError("no-terminal")
        prepared = recovery.prepare(
            args.username, new_admin=args.new_admin, display_name=args.display_name
        )
        target = "new administrator" if args.new_admin else "account"
        _say(f"Host recovery for {target} {prepared.username!r}. Nothing changes until the end.")
        first = getpass.getpass("New password: ")
        second = getpass.getpass("Repeat the new password: ")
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
        result = recovery.commit(prepared)
    except recovery.RecoveryAbortedError as exc:
        reason = exc.reason
    except KeyboardInterrupt, EOFError:
        reason = "interrupted"
    if reason is not None:
        recovery.abort(reason)
        _say()
        _say(f"outcome: not changed ({reason})")
        return 1
    _say(f"outcome: changed (sessions revoked: {result.sessions_revoked})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
