# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3c corrections F-060 and F-061 (COORD-20261222-PO-006), on PostgreSQL with real K1
rings (synthetic keys).

F-060: staging directories of other attempts are removed only when *every* one is known never
to have committed. Mixed sets (one disposable, one ambiguous) are refused without any file,
credential or marker change, in both orders; the transaction statuses come from the real
server (a real aborted transaction, a real committed one, an id that PostgreSQL reports with
no status, an id in the future).

F-061: a failure after the staged ring was renamed onto the ring path is reported as
"committed, activation not confirmed", distinct from a known pre-rename failure ("not
activated"); both exit 5 and name the failed stage (DEC-029). The next run confirms the
activation without a second commit, and the retired ring stays quarantined and unchanged.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable
from pathlib import Path

import psycopg
import pytest
from django.db import connection
from psycopg.conninfo import make_conninfo

from identity import keyring, keyring_reset, keyring_reset_cmd, recovery
from identity_tests.conftest import Clock
from identity_tests.support import Admin, db_conninfo, make_ring
from identity_tests.test_keyring_reset import (  # helpers and fixtures only, no tests
    admin,  # noqa: F401 - fixture
    assert_recovery_works,
    assert_reset_state,
    confirmation,
    lose_ring,
    markers,
    other_ring,
    reset,
    ring_path,
    snapshot,
    versions,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

LOW = "kr1-" + "0" * 32  # sorts before HIGH: both classification orders are exercised
HIGH = "kr1-" + "f" * 32


# --- helpers --------------------------------------------------------------------------------


def tree() -> dict[str, tuple[int, str]]:
    """Every entry beside and below the ring (except the reset lock file): mode and content
    digest. Equal trees mean that no file was created, removed, renamed or changed."""
    base = ring_path().parent
    lock = keyring_reset.lock_file_of(ring_path())
    found: dict[str, tuple[int, str]] = {}
    for root, dirs, files in os.walk(base):
        for name in dirs + files:
            path = Path(root) / name
            if path == lock:
                continue
            info = os.lstat(path)
            digest = ""
            if stat.S_ISREG(info.st_mode):
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            found[str(path.relative_to(base))] = (info.st_mode, digest)
    return found


def current_xid(conn: psycopg.Connection[tuple[str]]) -> int:
    row = conn.execute("SELECT pg_current_xact_id()::text").fetchone()
    assert row is not None
    return int(row[0])


def real_xid(*, commit: bool) -> int:
    """The id of a real transaction on the test server, committed or rolled back."""
    with psycopg.connect(make_conninfo(**db_conninfo())) as conn:
        xid = current_xid(conn)
        if commit:
            conn.commit()
        else:
            conn.rollback()
    return xid


def staged(attempt: str, xid_text: str | None) -> Path:
    """A staging directory of another attempt (a valid one-key ring) and, optionally, its
    transaction file with the given content."""
    path = keyring_reset.staging_of(ring_path(), attempt)
    make_ring(path)
    if xid_text is not None:
        keyring_reset.xid_file_of(ring_path(), attempt).write_text(xid_text, encoding="ascii")
    return path


def _unknown_status() -> str:
    return "3\n"  # a valid id for which the server reports no status (NULL)


def _future() -> str:
    return "999999999999\n"  # the server refuses the lookup: "in the future"


def _empty() -> str:
    return ""  # created, never written (incomplete write)


def _malformed() -> str:
    return "12x\n"


def _committed_no_event() -> str:
    return f"{real_xid(commit=True)}\n"


# PO-009 (F-060): records that are not exactly the writer's bytes. Each is built from the id of
# a real aborted transaction, so a reader that accepted it as that id would find it disposable.


def _no_terminator() -> str:
    return str(real_xid(commit=False))  # a numeric partial: may be a truncated longer id


def _prefix_of_longer_id() -> str:
    aborted = real_xid(commit=False)
    longer = f"{aborted}7"  # the id the writer would have written; only its prefix landed
    return longer[: len(str(aborted))]


def _double_terminator() -> str:
    return f"{real_xid(commit=False)}\n\n"


def _crlf() -> str:
    return f"{real_xid(commit=False)}\r\n"


def _leading_zero() -> str:
    return f"0{real_xid(commit=False)}\n"


def _oversized() -> str:
    return f"{real_xid(commit=False)}\n" + "1" * 32


def _out_of_range() -> str:
    return f"{2**64}\n"  # 20 digits, beyond xid8


AMBIGUOUS: dict[str, Callable[[], str]] = {
    "no-terminator": _no_terminator,
    "prefix-of-longer-id": _prefix_of_longer_id,
    "double-terminator": _double_terminator,
    "crlf": _crlf,
    "leading-zero": _leading_zero,
    "oversized": _oversized,
    "out-of-range": _out_of_range,
    "unknown-status": _unknown_status,
    "future-id": _future,
    "empty-file": _empty,
    "malformed-file": _malformed,
    "committed-without-event": _committed_no_event,
}


# --- F-060: classify everything before removing anything -------------------------------------


@pytest.mark.parametrize(
    "disposable_first", [True, False], ids=["disposable-first", "ambiguous-first"]
)
@pytest.mark.parametrize("kind", sorted(AMBIGUOUS))
def test_mixed_attempts_are_refused_without_any_change(
    kind: str,
    disposable_first: bool,
    admin: Admin,  # noqa: F811 - fixture
) -> None:
    lose_ring()
    ring_path().parent.mkdir(exist_ok=True)
    disposable, ambiguous = (LOW, HIGH) if disposable_first else (HIGH, LOW)
    staged(disposable, f"{real_xid(commit=False)}\n")  # a known rollback
    staged(ambiguous, AMBIGUOUS[kind]())
    connection.close()
    before, files = snapshot(), tree()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ambiguous-state" and not refused.value.after_commit
    assert tree() == files, "a file changed although the run was refused"
    assert snapshot() == before, "credentials, sessions or markers changed"
    print(f"F-060 {kind} ({'disposable' if disposable_first else 'ambiguous'} first): refused")


@pytest.mark.parametrize(
    "disposable_first", [True, False], ids=["disposable-first", "ambiguous-first"]
)
def test_older_committed_attempt_next_to_a_disposable_one_is_refused(
    disposable_first: bool,
    admin: Admin,  # noqa: F811 - fixture
) -> None:
    """The PO's case: one attempt with no status, one with an existing completed event."""
    lose_ring()
    first = reset()
    lose_ring()
    reset()
    older = staged(first.attempt, None)  # an attempt that DID commit (its event exists)
    other = HIGH if disposable_first else LOW
    staged(other, _unknown_status())
    connection.close()
    before, files = snapshot(), tree()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ambiguous-state"
    assert tree() == files and snapshot() == before
    assert older.is_dir()


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_staging_path_that_is_not_a_directory_is_refused(kind: str, admin: Admin) -> None:  # noqa: F811
    lose_ring()
    ring_path().parent.mkdir(exist_ok=True)
    staged(LOW, f"{real_xid(commit=False)}\n")
    odd = keyring_reset.staging_of(ring_path(), HIGH)
    if kind == "file":
        odd.write_bytes(b"not a staging directory")
    else:
        os.symlink(keyring_reset.staging_of(ring_path(), LOW), odd)
    before, files = snapshot(), tree()
    with pytest.raises(keyring_reset.ResetRefusedError) as refused:
        reset()
    assert refused.value.reason == "ambiguous-state"
    assert tree() == files and snapshot() == before


def test_attempt_in_progress_is_refused_without_change(admin: Admin) -> None:  # noqa: F811
    lose_ring()
    ring_path().parent.mkdir(exist_ok=True)
    staged(LOW, f"{real_xid(commit=False)}\n")
    with psycopg.connect(make_conninfo(**db_conninfo())) as open_txn:
        xid = current_xid(open_txn)
        staged(HIGH, f"{xid}\n")
        before, files = snapshot(), tree()
        with pytest.raises(keyring_reset.ResetRefusedError) as refused:
            reset(require_exclusive=False)
        assert refused.value.reason == "reset-in-progress"
        assert tree() == files and snapshot() == before
        open_txn.rollback()


def test_known_rollbacks_are_removed_and_the_retry_is_safe(admin: Admin, view_clock: Clock) -> None:  # noqa: F811
    """Only known no-commits (aborted id, or no transaction file at all) are removed; the
    retry then resets exactly once."""
    lose_ring()
    ring_path().parent.mkdir(exist_ok=True)
    staged(LOW, f"{real_xid(commit=False)}\n")
    staged(HIGH, None)
    versions_before = versions()
    result = reset()
    assert result.action == "reset" and result.attempt not in (LOW, HIGH)
    assert [n for n in tree() if ".reset-" in n] == []
    assert_reset_state(versions_before)
    assert_recovery_works(admin, view_clock)


def test_operator_resolution_of_an_ambiguous_attempt(admin: Admin, view_clock: Clock) -> None:  # noqa: F811
    """ADR-034 D9 operator steps: the attempt has no completed event (checked), its
    transaction file is unknown; the operator moves the directory and file out of the ring's
    parent for the backup review; the next run proceeds."""
    lose_ring()
    ring_path().parent.mkdir(exist_ok=True)
    path = staged(HIGH, _unknown_status())
    with pytest.raises(keyring_reset.ResetRefusedError):
        reset()
    assert keyring_reset.reconcile(HIGH, 3, db_conninfo()) == "unknown"
    assert not markers()
    review = ring_path().parent.parent / "reset-review"
    review.mkdir(mode=0o700)
    os.rename(path, review / path.name)
    os.rename(keyring_reset.xid_file_of(ring_path(), HIGH), review / "attempt.xid")
    assert reset().action == "reset"
    assert (review / path.name).is_dir()  # preserved for the review
    assert_recovery_works(admin, view_clock)


# --- F-061: committed but unconfirmed activation ----------------------------------------------


STAGE = {
    "sync-after-rename": "sync-ring",
    "unlink": "remove-xid",
    "sync-after-unlink": "sync-cleanup",
    "read-back": "read-back",
}


def _fail_after_rename(patch: pytest.MonkeyPatch, step: str) -> None:
    """Inject one failure after the staged ring was renamed onto the ring path."""
    state = {"renamed": False, "syncs": 0}
    real_sync, real_unlink, real_loaded = (
        keyring_reset._fsync_dir,
        Path.unlink,
        keyring_reset._loaded_active,
    )

    def hook(point: str) -> None:
        if point == "renamed":
            state["renamed"] = True

    def sync(path: Path) -> None:
        if state["renamed"]:
            state["syncs"] += 1
            if (step, state["syncs"]) in (("sync-after-rename", 1), ("sync-after-unlink", 2)):
                raise OSError(5, "synthetic: fsync failed")
        real_sync(path)

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if state["renamed"] and step == "unlink" and self.name.endswith(".xid"):
            raise OSError(13, "synthetic: unlink failed")
        real_unlink(self, missing_ok=missing_ok)

    def loaded(ring: Path) -> str | None:
        if state["renamed"] and step == "read-back":
            return "0" * 16
        return real_loaded(ring)

    patch.setattr(keyring_reset, "hook", hook)
    patch.setattr(keyring_reset, "_fsync_dir", sync)
    patch.setattr(Path, "unlink", unlink)
    patch.setattr(keyring_reset, "_loaded_active", loaded)


def _command(capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    status = keyring_reset_cmd._run(ring_path(), confirmation())
    lines = capsys.readouterr().out.splitlines()
    return status, lines


@pytest.mark.parametrize("step", ["sync-after-rename", "unlink", "sync-after-unlink", "read-back"])
def test_failure_after_the_rename_is_unconfirmed_and_confirmed_once(
    step: str,
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    other_ring()  # an unusable old ring: it must end up quarantined, unchanged
    old_ids = sorted(keyring.load(ring_path()).keys)
    old_tree = {k: v for k, v in tree().items() if k.startswith("ring/")}
    versions_before = versions()
    with monkeypatch.context() as patch:
        _fail_after_rename(patch, step)
        status, lines = _command(capsys)
    reason = "ambiguous-state" if step == "read-back" else "filesystem-error"
    assert status == 5
    assert lines == [
        f"outcome: committed, activation not confirmed ({reason}; stage {STAGE[step]}); "
        "run the command again"
    ]
    marker = keyring_reset.latest_marker()
    assert marker is not None
    assert keyring.load(ring_path()).active_id == marker.key_id  # the path DID change
    retired = keyring_reset.retired_of(ring_path(), marker.attempt)
    assert stat.S_IMODE(os.lstat(retired).st_mode) == 0o700
    assert sorted(keyring.load(retired).keys) == old_ids
    quarantined = {
        k.replace(retired.name + "/", "ring/", 1): v
        for k, v in tree().items()
        if k.startswith(retired.name + "/")
    }
    assert quarantined == old_tree, "the quarantined ring changed"
    assert_reset_state(versions_before)
    connection.close()

    status, lines = _command(capsys)
    assert status == 0
    expected = (
        f"outcome: reset {marker.attempt} activation confirmed"
        if step != "sync-after-unlink"  # the record stays until the read-back succeeded
        else f"outcome: already complete (reset {marker.attempt})"
    )
    assert lines[0] == expected and len(lines) == 2
    assert [n for n in tree() if ".reset-" in n] == []
    assert sorted(keyring.load(retired).keys) == old_ids
    assert_reset_state(versions_before)  # one marker, one version step: no second commit
    assert _command(capsys)[1][0] == f"outcome: already complete (reset {marker.attempt})"
    assert_recovery_works(admin, view_clock)
    print(f"F-061 {step}: exit 5 at stage {STAGE[step]}, then {expected!r}")


def test_failure_before_the_rename_is_not_activated(
    admin: Admin,  # noqa: F811 - fixture
    view_clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The sync after moving the old ring aside fails: the new ring is NOT in place (exit 5)
    and recovery is refused until the next run activates it."""
    other_ring()
    versions_before = versions()
    real_sync = keyring_reset._fsync_dir
    state = {"retired": False}

    def sync(path: Path) -> None:
        if (
            not state["retired"]
            and keyring_reset.latest_marker() is not None
            and any(".retired-" in p.name for p in path.iterdir())
        ):
            state["retired"] = True
            raise OSError(5, "synthetic: fsync failed")
        real_sync(path)

    with monkeypatch.context() as patch:
        patch.setattr(keyring_reset, "_fsync_dir", sync)
        status, lines = _command(capsys)
    assert status == 5
    assert lines == [
        "outcome: committed, not activated (filesystem-error; stage retire); run the command again"
    ]
    assert not ring_path().exists()
    with pytest.raises(recovery.RecoveryAbortedError):
        recovery.prepare(admin.username)
    status, lines = _command(capsys)
    marker = keyring_reset.latest_marker()
    assert marker is not None
    assert status == 0 and lines[0] == f"outcome: reset {marker.attempt} activated"
    assert_reset_state(versions_before)
    assert_recovery_works(admin, view_clock)
