# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3c, F-065 (COORD-20261222-PO-012): a loss declaration that fails part-way.

``--declare-lost <attempt>`` keeps the pending transaction record as
``.<ring>.lost-<attempt>.xid`` and then runs one replacement reset. Failures are injected in
real command processes on a pseudo-terminal: after the rename (before its sync), after the
sync (killed), after the replacement's staging, and inside the replacement's transaction
before its commit (error and kill). Every repetition runs in a fresh process.

Required: the outcome reports the declaration on disk and the unchanged credentials
separately (exit 4), never "not changed"; the lost record stays byte-identical; a run without
the declaration starts no reset; the same command continues exactly one replacement; repeated
after that, it only resumes or reports the same replacement; recovery then works.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from django.db import connection

from identity import keyring, keyring_reset
from identity_tests.conftest import Clock
from identity_tests.support import Admin, db_conninfo
from identity_tests.terminal import child_env, start
from identity_tests.test_keyring_reset import (  # helpers and fixtures only, no tests
    admin,  # noqa: F401 - fixture
    assert_recovery_works,
    confirmation,
    markers,
    reset,
    ring_path,
    versions,
)
from identity_tests.test_keyring_reset_corrections import tree
from identity_tests.test_keyring_reset_pending import _pending

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

#: The reset command in its own process, failing at one hook point: ``oserror`` (a filesystem
#: error at that point), ``error`` (an exception inside the transaction: rolled back) or
#: ``kill`` (SIGKILL: nothing after the point runs, the open transaction is lost).
FAIL_AT = """
import os, signal, sys
point, kind = sys.argv.pop(1), sys.argv.pop(1)
import django
django.setup()
from identity import keyring_reset, keyring_reset_cmd
def hook(name):
    if name != point:
        return
    if kind == "oserror":
        raise OSError(5, "injected")
    if kind == "error":
        raise RuntimeError("injected")
    os.kill(os.getpid(), signal.SIGKILL)
keyring_reset.hook = hook
sys.exit(keyring_reset_cmd.main(sys.argv[1:]))
"""


def command(*args: str, fail: tuple[str, str] | None = None) -> tuple[int, list[str]]:
    """One independent command process: type the confirmation, return status and lines."""
    typed, env = confirmation(), child_env(ring_path(), db_conninfo())
    if fail is None:
        argv = [sys.executable, "-m", "identity.keyring_reset_cmd", *args]
    else:
        argv = [sys.executable, "-c", FAIL_AT, *fail, *args]
    connection.close()  # the command refuses while another client is connected
    term = start(env, argv)
    term.expect("Type the installation id to confirm: ")
    term.line(typed)
    status = term.finish()
    lines = term.transcript.replace("\r", "").splitlines()
    connection.close()
    return status, lines


def results(lines: list[str]) -> list[str]:
    return [x for x in lines if x.startswith(("outcome: ", "declared lost: ", "Repeat "))]


def lost(attempt: str) -> Path:
    return keyring_reset.lost_record_of(ring_path(), attempt)


#: (hook point, kind, expected stage, synced?) of the failing declaration run.
FAILURES = [
    ("declared", "oserror", "declare-sync", False),
    ("staged", "oserror", "stage", True),
    ("xid-recorded", "error", "commit", True),
    ("before-commit", "error", "commit", True),
]


@pytest.mark.parametrize(("point", "kind", "stage", "synced"), FAILURES)
def test_failed_declaration_is_reported_and_continued_once(
    point: str,
    kind: str,
    stage: str,
    synced: bool,
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    versions_before = versions()
    attempt = _pending(tmp_path, monkeypatch)
    record = keyring_reset.xid_file_of(ring_path(), attempt).read_bytes()
    first = markers()

    status, lines = command("--declare-lost", attempt, fail=(point, kind))
    shown = "\n".join(lines)
    assert f"You declare the activated ring of reset {attempt} lost." in shown  # DEC-029
    reason = "database-error" if kind == "error" else "filesystem-error"
    synced_note = "" if synced else ", not yet synced"
    assert status == 4, shown
    assert results(lines) == [
        f"outcome: declaration recorded, credentials not changed ({reason}; stage {stage})",
        f"declared lost: {attempt} (record kept as {lost(attempt).name}{synced_note})",
        f"Repeat the same command to continue: --declare-lost {attempt}",
    ]
    _assert_declared_only(attempt, record, first, versions_before)
    files = tree()

    # A run without the declaration, or naming another attempt: refused, nothing changes.
    for args, why in (
        ((), "declared-lost"),
        (("--declare-lost", "kr1-" + "c" * 32), "not-pending"),
    ):
        status, lines = command(*args)
        assert status == 4 and results(lines)[0] == (
            f"outcome: declaration recorded, credentials not changed ({why})"
        ), lines
        assert tree() == files, "a refused run changed files"
        _assert_declared_only(attempt, record, first, versions_before)

    _continue_and_repeat(attempt, record, first, versions_before)
    assert_recovery_works(admin, view_clock)
    print(f"F-065 {point}/{kind}: exit 4 at stage {stage}, continued once, repeat no-op")


@pytest.mark.parametrize(
    ("point", "undone"),
    [
        ("declared", False),
        ("declared", True),
        ("declared-synced", False),
        ("staged", False),
        ("before-commit", False),
    ],
)
def test_killed_declaration_is_continued_once(
    point: str,
    undone: bool,
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SIGKILL at the point. ``undone``: a crash that lost the unsynced rename (simulated by
    renaming the record back): the attempt is pending again and is declared afresh."""
    versions_before = versions()
    attempt = _pending(tmp_path, monkeypatch)
    record = keyring_reset.xid_file_of(ring_path(), attempt).read_bytes()
    first = markers()
    status, lines = command("--declare-lost", attempt, fail=(point, "kill"))
    assert status == -9, lines
    _assert_declared_only(attempt, record, first, versions_before)
    if undone:
        os.rename(lost(attempt), keyring_reset.xid_file_of(ring_path(), attempt))
        assert keyring_reset.pending_confirmation(ring_path(), attempt)
        status, lines = command("--declare-lost", attempt)
        assert status == 0, lines
        assert f"declared lost: {attempt} (declaration recorded by this run)" in lines
        _assert_replaced_once(attempt, record, first, versions_before)
    else:
        _continue_and_repeat(attempt, record, first, versions_before)
    assert_recovery_works(admin, view_clock)


def test_repeat_after_the_replacement_committed_only_resumes_it(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Killed after the replacement's commit, before its activation: the repeated
    declaration activates that replacement; it never commits a third reset."""
    versions_before = versions()
    attempt = _pending(tmp_path, monkeypatch)
    record = keyring_reset.xid_file_of(ring_path(), attempt).read_bytes()
    first = markers()
    status, lines = command("--declare-lost", attempt, fail=("committed", "kill"))
    assert status == -9, lines
    second = markers()
    assert len(second) == 2
    replacement = second[1][0]
    status, lines = command("--declare-lost", attempt)
    assert status == 0, lines
    assert results(lines) == [
        f"outcome: reset {replacement} activated",
        f"declared lost: {attempt} (declaration recorded by an earlier run)",
    ]
    _assert_replaced_once(attempt, record, first, versions_before)
    assert_recovery_works(admin, view_clock)


def test_both_records_or_a_restored_declared_ring_are_refused(
    admin: Admin,  # noqa: F811 - fixture
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempt = _pending(tmp_path, monkeypatch)
    xid = keyring_reset.xid_file_of(ring_path(), attempt)
    lost(attempt).write_bytes(xid.read_bytes())  # both at once: never guessed
    files = tree()
    for named in (None, attempt):
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset(declare_lost=named)
        assert refused.value.reason == "ambiguous-state" and not refused.value.declared
        assert tree() == files and len(markers()) == 1
    # Declared lost, then the operator restores that very ring by hand: refused, unchanged.
    xid.unlink()
    for saved in (tmp_path / "backup").iterdir():
        (ring_path() / saved.name).write_bytes(saved.read_bytes())
    assert keyring.load(ring_path()).active_id == markers()[0][1][2:18]
    files = tree()
    for named in (None, attempt):
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset(declare_lost=named)
        assert refused.value.reason == "ambiguous-state"
        assert tree() == files and len(markers()) == 1


# --- assertions -----------------------------------------------------------------------------


def _assert_declared_only(
    attempt: str, record: bytes, first: list[tuple[str, str]], versions_before: dict[str, int]
) -> None:
    """The declaration is kept (byte-identical evidence), the attempt is no longer pending,
    and the database holds exactly the first reset: no second revocation."""
    assert lost(attempt).read_bytes() == record
    assert not keyring_reset.pending_confirmation(ring_path(), attempt)
    assert markers() == first
    assert versions() == {k: v + 1 for k, v in versions_before.items()}


def _assert_replaced_once(
    attempt: str, record: bytes, first: list[tuple[str, str]], versions_before: dict[str, int]
) -> None:
    now = markers()
    assert now[:1] == first and len(now) == 2, "exactly one authorised replacement"
    assert versions() == {k: v + 2 for k, v in versions_before.items()}
    assert lost(attempt).read_bytes() == record  # kept through the replacement (DEC-029)
    replacement = now[1]
    assert keyring.load(ring_path()).active_id == replacement[1][2:18]
    assert not keyring_reset.pending_confirmation(ring_path(), replacement[0])
    retired = keyring_reset.retired_of(ring_path(), replacement[0])
    assert retired.is_dir()  # the declared-lost ring, kept for the backup review
    assert [n for n in os.listdir(ring_path().parent) if ".reset-" in n] == []


def _continue_and_repeat(
    attempt: str, record: bytes, first: list[tuple[str, str]], versions_before: dict[str, int]
) -> None:
    status, lines = command("--declare-lost", attempt)
    assert status == 0, lines
    assert results(lines) == [
        "outcome: key ring reset; accounts to re-enrol: 1; sessions revoked: 0",
        f"declared lost: {attempt} (declaration recorded by an earlier run)",
    ]
    _assert_replaced_once(attempt, record, first, versions_before)
    replacement = markers()[1][0]
    files = tree()
    # Repeated once more, and without the declaration: the same replacement, no change.
    status, lines = command("--declare-lost", attempt)
    assert (status, results(lines)) == (
        0,
        [
            f"outcome: already complete (reset {replacement})",
            f"declared lost: {attempt} (declaration recorded by an earlier run)",
        ],
    )
    status, lines = command()
    assert (status, results(lines)) == (0, [f"outcome: already complete (reset {replacement})"])
    assert tree() == files
    _assert_replaced_once(attempt, record, first, versions_before)
