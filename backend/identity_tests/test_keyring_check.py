# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-082 items 2 and 3: ``identity.keyring_check``, the read-only proof that a ring can serve
the database (used by ``aegisctl identity keyring-check`` and before a restored database is
selected). Matching key IDs alone are not enough: every sealed TOTP secret must open."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings as django_settings

from identity import keyring, keyring_check
from identity.models import SecurityEvent, TotpDevice
from identity_tests.conftest import Clock
from identity_tests.support import Browser, enrol_admin, make_ring, write_marker

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")


def ring_path() -> Path:
    return Path(str(getattr(django_settings, "AEGIS_IDENTITY_KEYRING_DIR")))  # noqa: B009 - dynamic setting


@pytest.fixture
def enrolled(fresh_state: None, key_ring: Path, view_clock: Clock) -> None:
    enrol_admin(Browser("192.0.2.1"), view_clock())


def run(capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, str]]:
    status = keyring_check.main([])
    out = capsys.readouterr().out
    lines = dict(line.split(": ", 1) for line in out.splitlines())
    return status, lines


def fingerprint() -> list[tuple[str, str]]:
    return sorted(TotpDevice.objects.values_list("key_id", "sealed_secret"))


@pytest.mark.usefixtures("enrolled")
def test_usable_ring_opens_every_device_and_changes_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = (fingerprint(), SecurityEvent.objects.count())
    status, lines = run(capsys)
    assert status == 0
    assert lines["keyring"] == "usable"
    assert lines["devices"] == "1 opened 1"
    assert lines["active"] == lines["keys"] == lines["needed"]
    assert (fingerprint(), SecurityEvent.objects.count()) == before


def test_fresh_database_needs_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    status, lines = run(capsys)
    assert (status, lines["keyring"], lines["needed"], lines["devices"]) == (
        0,
        "usable",
        "-",
        "0 opened 0",
    )


@pytest.mark.usefixtures("enrolled")
def test_missing_invalid_and_other_ring(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, settings: Any
) -> None:
    ring = ring_path()
    moved = tmp_path / "moved"
    ring.rename(moved)
    assert run(capsys)[0] == 3
    moved.rename(ring)
    os.chmod(ring, 0o750)  # noqa: S103 - the deviation under test
    status, lines = run(capsys)
    assert (status, lines["keyring"]) == (3, "invalid")
    os.chmod(ring, 0o700)
    other = tmp_path / "other"
    make_ring(other)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(other)
    status, lines = run(capsys)
    assert (status, lines["keyring"]) == (3, "mismatched")


@pytest.mark.usefixtures("enrolled")
def test_same_key_ids_but_a_sealed_value_that_does_not_open(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A database whose sealed secret was not made with this ring's key (identical key IDs,
    substituted ciphertext) is not served: the ID match alone never authorises the ring."""
    device = TotpDevice.objects.get()
    other = keyring.KeyRing({device.key_id: os.urandom(32)}, device.key_id)
    _, sealed = keyring.seal(other, "totp", str(device.account.pk), b"synthetic-secret")
    TotpDevice.objects.filter(pk=device.pk).update(sealed_secret=sealed)
    status, lines = run(capsys)
    assert (status, lines["keyring"], lines["devices"]) == (3, "mismatched", "1 opened 0")


@pytest.mark.usefixtures("enrolled")
def test_extra_key_with_active_marker_still_opens(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A rotated ring (two keys, ``active`` names the newer) still serves the older devices."""
    ring = ring_path()
    old = next(p.stem for p in ring.glob("*.key"))
    staging = tmp_path / "rot"
    (new,) = make_ring(staging)
    shutil.copy2(staging / f"{new}.key", ring / f"{new}.key")
    write_marker(ring, new.encode())
    status, lines = run(capsys)
    assert (status, lines["keyring"], lines["active"]) == (0, "usable", new)
    assert lines["needed"] == old


def test_unconfigured_ring(capsys: pytest.CaptureFixture[str], settings: Any) -> None:
    settings.AEGIS_IDENTITY_KEYRING_DIR = ""
    assert keyring_check.main([]) == 3
    assert capsys.readouterr().out == "keyring: missing\n"
