# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only proof that the configured key ring can serve this database (DEC-082 items 2 and 3).

``python -m identity.keyring_check`` is run by ``aegisctl`` in a one-off container of the
selected release: by ``aegisctl identity keyring-check`` against the live database, and by
``aegisctl recover`` against the restored database with the restored ring before anything is
selected ("prove the restored database can use the ring"). It changes nothing: one read-only
transaction, no lock beyond row reads, no event.

The ring is usable only when ``keyring_reset.assess`` says ``usable`` (it loads, holds every key
that a TOTP device or an unused recovery code names, and after a reset its active key is the
newest reset's key) AND every sealed TOTP secret actually opens under its account. Matching key
IDs alone are not enough: a sealed value that does not open makes the ring ``mismatched``.

Output, one line each, no key material, no secret and no account name:

- ``keyring: usable|missing|invalid|mismatched``
- ``keys: <ring key ids, comma separated>`` and ``active: <key id>`` when the ring loads
- ``needed: <key ids the database names>``; ``devices: <n> opened <m>``

Exit 0 usable, 3 not usable, 1 database or configuration error.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def check(ring: Path) -> tuple[str, list[str]]:
    """The assessment and the report lines; read-only."""
    from django.db import transaction

    from identity import keyring, keyring_reset
    from identity.models import TotpDevice
    from identity.signin import TOTP_PURPOSE

    lines: list[str] = []
    with transaction.atomic():
        state = keyring_reset.assess(ring)
        needed = sorted(keyring_reset.needed_key_ids())
        lines.append(f"needed: {','.join(needed) or '-'}")
        if state in ("missing", "invalid"):
            return state, lines
        loaded = keyring.load(ring)
        lines.append(f"keys: {','.join(sorted(loaded.keys))}")
        lines.append(f"active: {loaded.active_id}")
        devices = list(TotpDevice.objects.values_list("account_id", "key_id", "sealed_secret"))
        opened = 0
        for account_id, key_id, sealed in devices:
            if key_id not in loaded.keys:
                continue
            try:
                keyring.open_sealed(loaded, TOTP_PURPOSE, str(account_id), sealed)
            except keyring.KeyRingUnavailableError:
                continue
            opened += 1
        lines.append(f"devices: {len(devices)} opened {opened}")
        if opened != len(devices):
            state = "mismatched"
    return state, lines


def main(argv: list[str] | None = None) -> int:
    if argv:
        _say("usage: python -m identity.keyring_check")
        return 1
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    import django
    from django.apps import apps

    if not apps.ready:
        django.setup()
    from django.conf import settings

    configured = str(getattr(settings, "AEGIS_IDENTITY_KEYRING_DIR", "") or "")
    if not configured:
        _say("keyring: missing")
        return 3
    try:
        state, lines = check(Path(configured))
    except Exception as exc:  # reported without detail: never key material or values
        _say(f"error: {type(exc).__name__}")
        return 1
    _say(f"keyring: {state}")
    for line in lines:
        _say(line)
    return 0 if state == "usable" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
