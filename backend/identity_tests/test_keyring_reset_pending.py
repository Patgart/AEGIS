# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3c, COORD-20261222-PO-009: exact transaction records (F-060) and an activation that
cannot be read back (F-061), on PostgreSQL with real K1 rings (synthetic keys).

F-061: after the staged ring was renamed onto the ring path, the attempt's transaction record
stays until a read-back succeeds. While the ring stays unreadable, every run, in any process,
reports exit 5 at stage ``read-back`` and changes nothing: no new attempt, marker, version
step or quarantine change. Once the ring reads back, the next run confirms it. Only the
operator's explicit ``--declare-lost <attempt>`` starts a new reset for that situation.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from django.db import connection

from identity import keyring, keyring_reset, keyring_reset_cmd
from identity_tests.conftest import Clock
from identity_tests.support import Admin, db_conninfo
from identity_tests.terminal import child_env, start
from identity_tests.test_keyring_reset import (  # helpers and fixtures only, no tests
    admin,  # noqa: F401 - fixture
    assert_recovery_works,
    assert_reset_state,
    confirmation,
    markers,
    other_ring,
    reset,
    ring_path,
    versions,
)
from identity_tests.test_keyring_reset_corrections import tree

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")


# --- F-060: the record format ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (b"1\n", 1),
        (b"123\n", 123),
        (b"18446744073709551615\n", 2**64 - 1),
        (b"123", None),  # no terminator: possibly a truncated longer id
        (b"123\n\n", None),
        (b"123\r\n", None),
        (b"0123\n", None),
        (b"0\n", None),
        (b"\n", None),
        (b"", None),
        (b" 123\n", None),
        (b"+123\n", None),
        (b"18446744073709551616\n", None),  # beyond xid8
        (b"123456789012345678901\n", None),  # 21 digits
        (b"123\n" + b"1" * 30, None),
    ],
)
def test_only_the_exact_writer_record_is_an_id(record: bytes, expected: int | None) -> None:
    assert keyring_reset.parse_xid_record(record) == expected


# --- F-061: unreadable after the rename ------------------------------------------------------

#: Runs the reset command in its own process; at the hook point "renamed" (the staged ring has
#: just become the ring path) it copies the new key file to argv[1] and then overwrites it with
#: bytes that are not a key, so every later load of the ring fails until the test restores it.
UNREADABLE_AFTER_RENAME = """
import os, shutil, sys
from pathlib import Path
backup = Path(sys.argv.pop(1))
import django
django.setup()
from identity import keyring_reset, keyring_reset_cmd
real = keyring_reset.hook
def hook(point):
    if point == "renamed":
        ring = Path(os.environ["AEGIS_IDENTITY_KEYRING_DIR"])
        (key,) = [p for p in ring.iterdir() if p.name.endswith(".key")]
        shutil.copy2(key, backup / key.name)
        key.write_bytes(b"not a key")
    if real is not None:
        real(point)
keyring_reset.hook = hook
sys.exit(keyring_reset_cmd.main([]))
"""


def _command_process(argv: list[str]) -> tuple[int, str]:
    """One independent command process on a pseudo-terminal: type the confirmation, wait."""
    typed, env = confirmation(), child_env(ring_path(), db_conninfo())
    connection.close()  # the command refuses while another client is connected
    term = start(env, argv)
    term.expect("Type the installation id to confirm: ")
    term.line(typed)
    status = term.finish()
    lines = term.transcript.replace("\r", "").splitlines()
    outcome = [line for line in lines if line.startswith("outcome: ")]
    return status, outcome[-1] if outcome else ""


def _break_key(backup: Path) -> None:
    (key,) = [p for p in ring_path().iterdir() if p.name.endswith(".key")]
    shutil.copy2(key, backup / key.name)
    key.write_bytes(b"not a key")


def _restore_key(backup: Path) -> None:
    for saved in backup.iterdir():
        shutil.copy2(saved, ring_path() / saved.name)


def test_unreadable_ring_stays_pending_across_processes_then_confirms(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    tmp_path: Path,
) -> None:
    other_ring()  # unusable old ring: quarantined by the reset, unchanged afterwards
    old_ids = sorted(keyring.load(ring_path()).keys)
    versions_before = versions()
    backup = tmp_path / "backup"  # the test's own copy, outside the ring directory
    backup.mkdir()
    driver = [sys.executable, "-c", UNREADABLE_AFTER_RENAME, str(backup)]

    status, outcome = _command_process(driver)
    assert status == 5, outcome
    assert outcome == (
        "outcome: committed, activation not confirmed (ambiguous-state; stage read-back); "
        "run the command again"
    )
    connection.close()
    (marker,) = markers()
    attempt = marker[0]
    assert keyring_reset.pending_confirmation(ring_path(), attempt)
    retired = keyring_reset.retired_of(ring_path(), attempt)
    assert sorted(keyring.load(retired).keys) == old_ids
    assert_reset_state(versions_before)
    files = tree()

    # A second, independent process while the ring is still unreadable: the same truthful
    # outcome, and nothing at all changes (no attempt, marker, version step, file).
    for _ in range(2):
        status, again = _command_process([sys.executable, "-m", "identity.keyring_reset_cmd"])
        assert (status, again) == (5, outcome)
        connection.close()
        assert tree() == files, "a run changed files while the ring was unreadable"
        assert markers() == [marker]
        assert_reset_state(versions_before)

    _restore_key(backup)  # the ring becomes readable again
    status, confirmed = _command_process([sys.executable, "-m", "identity.keyring_reset_cmd"])
    assert (status, confirmed) == (0, f"outcome: reset {attempt} activation confirmed")
    connection.close()
    assert not keyring_reset.pending_confirmation(ring_path(), attempt)
    assert keyring.load(ring_path()).active_id == marker[1][2:18]
    status, done = _command_process([sys.executable, "-m", "identity.keyring_reset_cmd"])
    assert (status, done) == (0, f"outcome: already complete (reset {attempt})")
    connection.close()
    assert sorted(keyring.load(retired).keys) == old_ids
    assert markers() == [marker]
    assert_reset_state(versions_before)
    assert_recovery_works(admin, view_clock)
    print(f"F-061 unreadable across processes: 3 x exit 5 at read-back, then {confirmed!r}")


def _pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A committed reset whose ring became unreadable right after the rename (in process)."""
    other_ring()

    def hook(point: str) -> None:
        if point == "renamed":
            backup = tmp_path / "backup"
            backup.mkdir()
            _break_key(backup)

    with monkeypatch.context() as patch:
        patch.setattr(keyring_reset, "hook", hook)
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset()
    assert refused.value.stage == "read-back" and refused.value.unconfirmed
    (marker,) = markers()
    return marker[0]


def test_declared_loss_is_the_only_way_to_a_new_reset(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    versions_before = versions()
    attempt = _pending(tmp_path, monkeypatch)
    record = keyring_reset.xid_file_of(ring_path(), attempt).read_bytes()
    files = tree()
    other = "kr1-" + "a" * 32
    for named in (other, None):  # another attempt; no declaration at all
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset(declare_lost=named)
        expected = "not-pending" if named else "ambiguous-state"
        assert refused.value.reason == expected
        assert tree() == files and len(markers()) == 1

    status = keyring_reset_cmd._run(ring_path(), confirmation(), declare_lost=attempt)
    lines = capsys.readouterr().out.splitlines()
    assert status == 0
    assert lines[0] == "outcome: key ring reset; accounts to re-enrol: 1; sessions revoked: 0"
    assert lines[1] == f"declared lost: {attempt} (declaration recorded by this run)"
    assert keyring_reset.lost_record_of(ring_path(), attempt).read_bytes() == record
    assert not keyring_reset.pending_confirmation(ring_path(), attempt)
    connection.close()
    assert len(markers()) == 2  # the declared loss authorised exactly one more reset
    assert {k: v + 2 for k, v in versions_before.items()} == versions()
    assert_recovery_works(admin, view_clock)


def test_declaration_without_a_pending_activation_changes_nothing(
    admin: Admin,  # noqa: F811 - fixture
) -> None:
    other_ring()
    files = tree()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset(declare_lost="kr1-" + "b" * 32)
    assert refused.value.reason == "not-pending"
    assert tree() == files and not markers()
    reset()  # completes and reads back
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset(declare_lost=markers()[0][0])
    assert refused.value.reason == "ring-usable"
    assert len(markers()) == 1
