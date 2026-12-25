# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3c: real database dump/restore with the key ring, paired and mismatched
(DEC-029 "prefer matched restore", COORD-20261222-PO-002).

Uses ``pg_dump``/``pg_restore`` inside the PostgreSQL container that serves the test
database (``AEGIS_TEST_PG_CONTAINER``), so the client is the server's own version; the test
asserts that the client and server major versions match. Skipped without the variable.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import connection

from identity import keyring, keyring_reset, recovery
from identity.models import SecurityEvent, TotpDevice
from identity_tests.conftest import Clock
from identity_tests.support import Admin, Browser, code_at, enrol_admin

CONTAINER = os.environ.get("AEGIS_TEST_PG_CONTAINER", "")
#: CI sets AEGIS_TEST_PG_REQUIRED=1: there a missing container is a failure, not a skip.
REQUIRED = os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1"

pytestmark = [
    pytest.mark.usefixtures("fresh_state", "key_ring"),
    pytest.mark.skipif(not CONTAINER and not REQUIRED, reason="AEGIS_TEST_PG_CONTAINER not set"),
]


def ring_path() -> Path:
    return Path(str(getattr(settings, "AEGIS_IDENTITY_KEYRING_DIR")))  # noqa: B009 - dynamic setting


def _docker(*args: str) -> str:
    assert CONTAINER, "AEGIS_TEST_PG_CONTAINER is required (AEGIS_TEST_PG_REQUIRED=1)"
    done = subprocess.run(
        ["docker", "exec", CONTAINER, *args],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, f"docker exec {args[0]} failed ({done.returncode})"
    return done.stdout


def _database() -> tuple[str, str, str]:
    """(database, user, schema of the identity tables)."""
    db = connection.settings_dict
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('identity_account')::text")
        table = str(cursor.fetchone()[0])
        cursor.execute("SELECT current_schema()")
        schema = table.split(".")[0] if "." in table else str(cursor.fetchone()[0])
    return str(db["NAME"]), str(db["USER"] or "postgres"), schema


def versions() -> tuple[int, int]:
    """(pg_dump major, server major)."""
    client = _docker("pg_dump", "--version").split()[-1]
    with connection.cursor() as cursor:
        cursor.execute("SHOW server_version_num")
        server = int(cursor.fetchone()[0]) // 10000
    return int(client.split(".")[0]), server


class Backup:
    """A database dump (custom format, the identity schema) and, optionally, a ring copy."""

    def __init__(self, tmp: Path, name: str, *, ring: bool) -> None:
        self.file = f"/tmp/i3c-{name}-{secrets.token_hex(4)}.dump"  # noqa: S108 - in container
        self.ring = tmp / f"backup-{name}" if ring else None
        dbname, user, self.schema = _database()
        _docker("pg_dump", "-U", user, "-Fc", "-n", self.schema, "-f", self.file, dbname)
        if self.ring is not None:
            shutil.copytree(ring_path(), self.ring, copy_function=shutil.copy2)

    def restore_database(self) -> None:
        dbname, user, _ = _database()
        connection.close()
        _docker(
            "pg_restore",
            "-U",
            user,
            "-d",
            dbname,
            "--clean",
            "--if-exists",
            "--single-transaction",
            "-n",
            self.schema,
            self.file,
        )

    def restore_ring(self) -> None:
        assert self.ring is not None
        shutil.rmtree(ring_path(), ignore_errors=True)
        shutil.copytree(self.ring, ring_path(), copy_function=shutil.copy2)

    def remove(self) -> None:
        _docker("rm", "-f", self.file)


def reset() -> keyring_reset.Result:
    connection.close()
    return keyring_reset.run(ring_path(), confirmation=keyring_reset.installation_id())


def sign_in(admin: Admin, clock: Clock, address: str) -> tuple[int, int]:
    clock.advance(minutes=16)
    browser = Browser(address)
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    if first.status_code != 200:
        return first.status_code, 0
    done = browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, clock())}
    )
    return first.status_code, done.status_code


def recover_and_sign_in(username: str, clock: Clock) -> tuple[int, int]:
    clock.advance(minutes=16)
    password = "synthetic-restore-" + secrets.token_hex(8)
    prepared = recovery.prepare(username)
    recovery.set_password(prepared, password, password)
    assert recovery.verify_code(prepared, code_at(prepared.secret, clock()), clock=clock)
    recovery.commit(prepared, clock=clock)
    fresh = Admin(username, password, prepared.secret, prepared.recovery_codes, None)
    return sign_in(fresh, clock, "192.0.2.77")


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    return enrolled


@pytest.fixture
def backups(tmp_path: Path) -> Any:
    made: list[Backup] = []

    def make(name: str, *, ring: bool) -> Backup:
        backup = Backup(tmp_path, name, ring=ring)
        made.append(backup)
        return backup

    yield make
    for backup in made:
        backup.remove()


def test_client_matches_the_server() -> None:
    client, server = versions()
    print(f"pg_dump major {client}, server major {server}")
    assert client == server


def test_paired_restore_after_a_reset_brings_back_the_old_credentials(
    admin: Admin, view_clock: Clock, backups: Any
) -> None:
    """Matched restore is preferred: a database and ring backup from the same time undo a
    reset completely; the reset is then refused as unnecessary."""
    paired = backups("paired", ring=True)
    shutil.rmtree(ring_path())
    reset()
    assert sign_in(admin, view_clock, "192.0.2.70")[1] in (0, 400, 401)
    paired.restore_database()
    paired.restore_ring()
    assert not SecurityEvent.objects.filter(
        action=SecurityEvent.Action.KEYRING_RESET_COMPLETED
    ).exists()
    assert keyring_reset.assess(ring_path()) == "usable"
    assert sign_in(admin, view_clock, "192.0.2.71") == (200, 200)
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ring-usable"


def test_old_database_with_the_new_ring_fails_closed_until_a_reset(
    admin: Admin, view_clock: Clock, backups: Any
) -> None:
    """Mismatched: database from before the reset, ring from after it."""
    old_db = backups("old-db", ring=False)
    shutil.rmtree(ring_path())
    reset()
    old_db.restore_database()
    assert keyring_reset.assess(ring_path()) == "mismatched"
    assert sign_in(admin, view_clock, "192.0.2.72") == (200, 503)
    devices = list(TotpDevice.objects.values_list("key_id", flat=True))
    assert devices and keyring.load(ring_path()).active_id not in devices
    result = reset()
    assert result.action == "reset"
    assert recover_and_sign_in(admin.username, view_clock) == (200, 200)


def test_new_database_with_the_old_ring_refuses_recovery_until_a_reset(
    admin: Admin, view_clock: Clock, backups: Any
) -> None:
    """Mismatched: database from after the reset (marker), ring from before it. Recovery
    must not seal under the old key (guard); the reset key is lost, so a new reset is the
    confirmed-loss path, and it revokes again (one more version step)."""
    old_ring = backups("old-ring", ring=True)
    shutil.rmtree(ring_path())
    first = reset()
    old_ring.restore_ring()
    assert keyring_reset.assess(ring_path()) == "mismatched"
    with pytest.raises(recovery.RecoveryAbortedError) as aborted:
        recovery.prepare(admin.username)
    assert aborted.value.reason == "keyring-reset-incomplete"
    second = reset()
    assert second.action == "reset" and second.key_id != first.key_id
    assert recover_and_sign_in(admin.username, view_clock) == (200, 200)


def test_restore_taken_between_commit_and_activation_resumes_once(
    admin: Admin, view_clock: Clock, backups: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database dump taken while the activation was pending, restored after the
    activation: the marker matches the active key, so the reset is already complete."""

    class Stop(BaseException):
        pass

    def hook(point: str) -> None:
        if point == "committed":
            raise Stop

    shutil.rmtree(ring_path())
    monkeypatch.setattr(keyring_reset, "hook", hook)
    with pytest.raises(Stop):
        reset()
    monkeypatch.setattr(keyring_reset, "hook", None)
    pending = backups("pending", ring=False)
    assert reset().action == "activated"
    pending.restore_database()
    assert reset().action == "already-complete"
    assert recover_and_sign_in(admin.username, view_clock) == (200, 200)
