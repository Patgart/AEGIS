# SPDX-License-Identifier: AGPL-3.0-only
"""Host key ring reset command (ADR-034 D9, DEC-029 I3c, COORD-20261222-PO-002).

``python -m identity.keyring_reset_cmd`` runs ``identity.keyring_reset`` against the
development settings (isolated profile; ``aegisctl identity keyring reset`` is O1). It needs a
terminal on stdin and stdout, shows the installation id and requires it to be typed back, then
runs or resumes the reset. Ctrl-C before the staging is a known no-change; from the staging
on it is held until the outcome is known (as for host recovery).

Outcomes:

- ``outcome: key ring reset; accounts to re-enrol: N; sessions revoked: M`` (exit 0);
- ``outcome: reset <attempt> activated`` (exit 0): a committed reset's activation resumed;
- ``outcome: already complete (reset <attempt>)`` (exit 0);
- ``outcome: not changed (<reason>)`` (exit 1), with ``keyring-reset-aborted``;
- ``outcome: committed, not activated (<reason>; stage <stage>); run the command again``
  (exit 5): every credential and session is already revoked, the new ring is not in place
  yet (stages ``validate``, ``retire``, ``rename``);
- ``outcome: committed, activation not confirmed (<reason>; stage <stage>); run the command
  again`` (also exit 5, DEC-029): the new ring is already at the ring path, but its sync,
  clean-up or read-back failed (stages ``sync-ring``, ``read-back``, ``remove-xid``,
  ``sync-cleanup``; F-061); the next run confirms it (``outcome: reset <attempt> activation
  confirmed``, exit 0). While the ring stays unreadable, every run repeats exit 5 at stage
  ``read-back`` and never starts another reset (COORD-20261222-PO-009);
- ``--declare-lost <attempt>``: the operator's explicit statement that the activated ring of
  that unconfirmed attempt is lost. Only then does the run start a new reset (its outcome line
  is followed by ``declared lost: <attempt>``); the attempt's transaction record is kept as
  ``.<ring>.lost-<attempt>.xid``. Refused (``not-pending``) when that attempt is not the
  newest reset awaiting confirmation. DEC-029 (PO-011): the attempt and its consequences are
  shown before the confirmation;
- ``outcome: declaration recorded, credentials not changed (<reason>; stage <stage>)``
  (exit 4, F-065, COORD-20261222-PO-012), followed by ``declared lost: <attempt> (record kept
  as ...)`` and the command to repeat: the declaration is on disk but its replacement did not
  commit (stages ``declare-sync``, ``stage``, ``commit``; ``, not yet synced`` when the sync of
  the rename failed). Every credential is unchanged. The same ``--declare-lost <attempt>``
  command continues exactly one replacement; a run without it is refused with
  ``declared-lost`` (also exit 4) and starts no reset. Repeated after the replacement
  committed, the same command only resumes or confirms that replacement;
- ``outcome: unknown (attempt reference: <attempt>.<xid>)`` (exit 3): do not run the reset
  again before ``--check <attempt>.<xid>`` reports ``committed`` or ``not changed``.

Then every account is re-enrolled with ``python -m identity.recover <username>``.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

REFERENCE = re.compile(r"^(kr1-[0-9a-f]{32})\.([1-9][0-9]{0,19})$")


def _say(text: str = "") -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m identity.keyring_reset_cmd")
    parser.add_argument("--check", metavar="REFERENCE", default=None)
    parser.add_argument("--declare-lost", metavar="ATTEMPT", default=None)
    args = parser.parse_args(argv)
    if args.declare_lost is not None and not re.fullmatch(r"kr1-[0-9a-f]{32}", args.declare_lost):
        parser.error("--declare-lost: not a key ring reset attempt")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
    from django.conf import settings

    from identity import keyring_reset
    from identity.recover import _DeferredInterrupt, prompt_line

    if args.check is not None:
        match = REFERENCE.match(args.check.strip())
        if match is None:
            parser.error("--check: not a key ring reset reference")
        try:
            found = keyring_reset.reconcile(match.group(1), int(match.group(2)))
        except Exception as exc:  # reported as unknown, never as a result
            found = f"unknown (database unavailable: {type(exc).__name__})"
        _say(f"check: {found}")
        return {"committed": 0, "not-changed": 1}.get(found, 3)

    configured = str(getattr(settings, "AEGIS_IDENTITY_KEYRING_DIR", "") or "")
    ring = Path(configured)
    reason: str | None = None
    try:
        if not configured:
            raise keyring_reset.ResetRefusedError("ring-directory-invalid")
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise keyring_reset.ResetRefusedError("no-terminal")
        installation = keyring_reset.installation_id()
        _say(f"Identity key ring reset for installation {installation}.")
        _say("Every TOTP secret, recovery code and session will be revoked.")
        if args.declare_lost is not None:
            _declaration_notice(ring, args.declare_lost)
        typed = prompt_line("Type the installation id to confirm: ")
    except keyring_reset.ResetRefusedError as exc:
        reason = exc.reason
    except KeyboardInterrupt, EOFError:
        reason = "interrupted"
    except Exception:
        reason = "database-error"
    if reason is not None:
        return _not_changed(reason)
    with _DeferredInterrupt() as deferred:
        status = _run(ring, typed, declare_lost=args.declare_lost)
        if deferred.received:
            _say("(Ctrl-C during the reset was held until the outcome was known.)")
    return status


def _run(ring: Path, typed: str, *, declare_lost: str | None = None) -> int:
    from identity import keyring_reset

    try:
        result = keyring_reset.run(ring, confirmation=typed, declare_lost=declare_lost)
    except keyring_reset.ResetUncertainError as exc:
        _say(f"outcome: unknown (attempt reference: {exc.attempt}.{exc.xid})")
        _say(
            "Do not run the reset again yet. Check first with: "
            f"python -m identity.keyring_reset_cmd --check {exc.attempt}.{exc.xid}"
        )
        if exc.declared:
            _say(f"declared lost: {exc.declared} (declaration recorded)")
        return 3
    except keyring_reset.ResetRefusedError as exc:
        if exc.after_commit:
            state = "activation not confirmed" if exc.unconfirmed else "not activated"
            stage = f"; stage {exc.stage}" if exc.stage else ""
            _say(f"outcome: committed, {state} ({exc.reason}{stage}); run the command again")
            return 5
        if exc.declared:
            return _declared_only(ring, exc)
        return _not_changed(exc.reason)
    if result.action == "already-complete":
        _say(f"outcome: already complete (reset {result.attempt})")
    elif result.action == "confirmed":
        _say(f"outcome: reset {result.attempt} activation confirmed")
    elif result.action == "activated":
        _say(f"outcome: reset {result.attempt} activated")
    else:
        _say(
            f"outcome: key ring reset; accounts to re-enrol: {result.accounts}; "
            f"sessions revoked: {result.sessions}"
        )
    if result.lost:
        how = "by this run" if result.declaration == "recorded" else "by an earlier run"
        _say(f"declared lost: {result.lost} (declaration recorded {how})")
    _say("Re-enrol each account with: python -m identity.recover <username>")
    return 0


def _declaration_notice(ring: Path, attempt: str) -> None:
    """DEC-029 (PO-011): the attempt and the consequences, before the confirmation."""
    from identity import keyring_reset

    record = keyring_reset.lost_record_of(ring, attempt).name
    _say(f"You declare the activated ring of reset {attempt} lost.")
    _say(f"Its transaction record is kept as {record} (never removed automatically).")
    _say("A replacement reset then revokes every credential again; the ring now in place")
    _say("is moved aside to .<ring>.retired-<new attempt> and kept for your backup review.")


def _declared_only(ring: Path, exc: Exception) -> int:
    """F-065: the declaration is on disk, the credentials are unchanged. Exit 4."""
    from identity import keyring_reset

    assert isinstance(exc, keyring_reset.ResetRefusedError)  # noqa: S101
    keyring_reset.abort(exc.reason)  # the database is unchanged: the abort event is true
    stage = f"; stage {exc.stage}" if exc.stage else ""
    _say(f"outcome: declaration recorded, credentials not changed ({exc.reason}{stage})")
    synced = "" if exc.declaration == "recorded" else ", not yet synced"
    record = keyring_reset.lost_record_of(ring, exc.declared).name
    _say(f"declared lost: {exc.declared} (record kept as {record}{synced})")
    _say(f"Repeat the same command to continue: --declare-lost {exc.declared}")
    return 4


def _not_changed(reason: str) -> int:
    from identity import keyring_reset

    keyring_reset.abort(reason)
    _say(f"outcome: not changed ({reason})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
