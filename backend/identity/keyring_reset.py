# SPDX-License-Identifier: AGPL-3.0-only
"""Host-only identity key ring reset (ADR-034 D9, DEC-029 I3c decision, COORD-20261222-PO-002).

Isolated I3c increment: development settings only, run by ``python -m identity.keyring_reset_cmd``
on the host terminal. No route, no installer integration and no deployment wiring (O1).

A reset is for a *confirmed loss* only: the configured ring is missing, invalid, or does not
hold every key that the database needs (``mismatched``). A matched restore of the ring backed
up with the same dump is always preferred. Order of one attempt (``kr1-<32 hex>``):

1. ``prepare``: preconditions (host terminal and installation confirmation in the command;
   no other client connection to the database, which models the maintenance exclusion of the
   isolated profile; the host lock file and a PostgreSQL advisory lock against overlapping
   resets), then the decision: ``already-complete``, ``activate`` (resume once) or ``new``.
   Ambiguous states are refused without any change (``ambiguous-state``).
2. ``stage``: a new 32-byte key from the kernel CSPRNG in ``.<ring>.reset-<attempt>/``
   (0700/0600, owned by the running user), file and directories synced.
3. ``commit``: ONE transaction. The transaction id is written to
   ``.<ring>.reset-<attempt>.xid`` (synced) before any database write, then: every account
   locked in id order (``FOR UPDATE``; account first, F-055); every TOTP device, recovery
   code, pending second-factor context, session registry row and Django session row (open
   setup contexts included) deleted; every account marked ``needs_reenrolment`` with
   ``credential_version`` + 1; ``keyring-reset-completed`` recorded (actor ``host``, target
   ``k=<key id>:a=<accounts>:s=<sessions>``, request id = attempt). "Completed" means the
   database commit, never that the ring was activated.
4. ``activate``: the staged directory is validated (identity, owner, permissions, exactly one
   key whose id is the committed one), the old ring is moved to ``.<ring>.retired-<attempt>``
   (0700, kept for an explicit operator decision after a backup review; never deleted here),
   the staged directory is renamed to the ring path, the parent is synced, the attempt's
   transaction file is removed (synced) and the new ring is loaded back and verified. A
   failure before that rename is "committed, not activated"; a failure after it is
   "committed, activation not confirmed" (F-061): the ring path already holds the new key and
   the next run confirms it (sync, clean-up, read-back) without a second commit.

Staging directories of other attempts are removed only when every one of them is known never
to have committed (F-060): all are classified before anything is removed, and any unknown,
malformed or conflicting evidence refuses the run with no change (ADR-034 D9 lists the
operator resolution).

The newest ``keyring-reset-completed`` event (highest id: never the wall clock) is the marker
of the intended key. While the configured ring's active key is not that key, host recovery
refuses (``keyring-reset-incomplete``, ``identity.recovery``). Retention must never delete
the newest completed reset event (ADR-034 D10 note; no pruning exists yet).
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import logging
import os
import re
import secrets
import shutil
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg
from django.db import connection, transaction
from django.utils import timezone
from psycopg.conninfo import make_conninfo

from identity import keyring
from identity import sessions as sessions_store
from identity.models import (
    Account,
    PendingSecondFactor,
    RecoveryCode,
    SecurityEvent,
    SessionRecord,
    TotpDevice,
)

log = logging.getLogger("aegis.identity")

Clock = Callable[[], datetime]

ATTEMPT_PREFIX = "kr1-"
ATTEMPT = re.compile(r"^kr1-[0-9a-f]{32}$")
TARGET = re.compile(r"^k=([0-9a-f]{16}):a=([0-9]{1,9}):s=([0-9]{1,9})$")
LOCK_TIMEOUT = "10s"
#: PostgreSQL advisory lock key of the reset (one reset at a time per database).
ADVISORY_KEY = int.from_bytes(
    hashlib.sha256(b"aegis/identity/keyring-reset").digest()[:8], "big", signed=True
)

#: Test hook (``None`` in production): called with a point name. Points: ``staged``,
#: ``xid-recorded``, ``before-commit``, ``committed``, ``retired``, ``renamed``,
#: ``renamed-synced``, ``xid-removed``, ``activated``; for a loss declaration (F-065)
#: ``declared`` (record renamed) and ``declared-synced``.
hook: Callable[[str], None] | None = None


def _at(point: str) -> None:
    if hook is not None:
        hook(point)


class ResetRefusedError(Exception):
    """The reset did not change anything (or nothing more). ``reason`` is a bounded class."""

    REASONS = frozenset(
        {
            "ring-usable",
            "not-confirmed",
            "no-terminal",
            "database-in-use",
            "reset-in-progress",
            "ambiguous-state",
            "staging-invalid",
            "ring-directory-invalid",
            "database-error",
            "filesystem-error",
            "interrupted",
            "not-pending",
            "declared-lost",
        }
    )

    def __init__(self, reason: str) -> None:
        if reason not in self.REASONS:
            reason = "database-error"
        super().__init__(reason)
        self.reason = reason
        #: True when the database reset committed and only the activation failed: the
        #: installation is NOT unchanged; a re-run resumes the activation.
        self.after_commit = False
        #: True when the staged ring was already renamed into place but the activation could
        #: not be confirmed (sync, clean-up or read-back failed; F-061): the ring path holds
        #: the new key, its durability is not confirmed; a re-run confirms it.
        self.unconfirmed = False
        #: The activation stage that failed (``UNCONFIRMED_STAGES`` and the stages before
        #: the rename); empty when the failure is not an activation failure.
        self.stage = ""
        self.attempt = ""
        #: F-065 (COORD-20261222-PO-012): the attempt whose loss declaration is on disk
        #: (``.<ring>.lost-<attempt>.xid``) although no replacement committed. The filesystem
        #: then differs from before the run while every credential is unchanged; the same
        #: ``--declare-lost <attempt>`` command continues. ``declaration`` says how sure:
        #: ``recorded`` (renamed and synced) or ``unsynced`` (renamed, the sync failed: a
        #: crash may undo it, and the repeated declaration then records it again).
        self.declared = ""
        self.declaration = ""


class ResetUncertainError(Exception):
    """The transaction body completed, but the commit was not acknowledged: reconcile
    (``reconcile``) before anything else; never retry blindly."""

    def __init__(self, attempt: str, xid: int) -> None:
        super().__init__(f"{attempt}.{xid}")
        self.attempt = attempt
        self.xid = xid
        self.declared = ""  # the declared-lost attempt this uncertain reset would replace


@dataclass(frozen=True)
class Marker:
    event_id: int
    attempt: str
    key_id: str


@dataclass
class Prepared:
    ring: Path
    action: str  # "already-complete", "activate", "confirm" or "new"
    attempt: str
    marker: Marker | None = None
    key_id: str | None = None
    xid: int | None = None
    declare_lost: str | None = None  # the pending attempt the operator declared lost
    lost: str | None = None  # set when that declaration was applied
    #: ``recorded`` when this run recorded the declaration, ``already-recorded`` when an
    #: earlier run did (F-065: the repeated command continues, never revokes twice).
    declaration: str = ""
    _locks: list[Callable[[], None]] = field(default_factory=list, repr=False)

    def release(self) -> None:
        while self._locks:
            with contextlib.suppress(Exception):
                self._locks.pop()()


@dataclass(frozen=True)
class Result:
    action: str  # "reset", "activated", "confirmed", "already-complete"
    attempt: str
    key_id: str
    accounts: int = 0
    sessions: int = 0
    lost: str | None = None  # the declared-lost attempt this reset replaced
    declaration: str = ""  # "recorded" (by this run) or "already-recorded" (F-065)


# --- paths ----------------------------------------------------------------------------------


def staging_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.reset-{attempt}"


def xid_file_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.reset-{attempt}.xid"


def retired_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.retired-{attempt}"


def lost_record_of(ring: Path, attempt: str) -> Path:
    """Where an explicitly declared-lost attempt's transaction record is kept (evidence)."""
    return ring.parent / f".{ring.name}.lost-{attempt}.xid"


def pending_confirmation(ring: Path, attempt: str) -> bool:
    """True while the committed attempt's transaction record is still beside the ring: its
    activation was never confirmed by a read-back (F-061, COORD-20261222-PO-009). The record
    is removed only after a successful read-back, so it survives any number of runs in which
    the ring stays unreadable."""
    try:
        os.lstat(xid_file_of(ring, attempt))
    except FileNotFoundError:
        return False
    except OSError:
        return True  # cannot tell: treat as pending (never a reason for a new reset)
    return True


def lock_file_of(ring: Path) -> Path:
    return ring.parent / f".{ring.name}.reset.lock"


def _stagings(ring: Path) -> dict[str, Path]:
    found = {}
    prefix = f".{ring.name}.reset-"
    for path in ring.parent.iterdir():
        name = path.name
        if name.startswith(prefix) and not name.endswith(".xid"):
            attempt = name[len(prefix) :]
            if not ATTEMPT.match(attempt):
                raise ResetRefusedError("ambiguous-state")
            found[attempt] = path
    return found


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# --- database facts -------------------------------------------------------------------------


def installation_id() -> str:
    """What the operator must type to confirm: the ``aegis_ops`` installation id when the
    installer's record exists, else ``<database name>:<database oid>`` (isolated profile)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('aegis_ops.installation') IS NOT NULL")
        if cursor.fetchone()[0]:
            cursor.execute("SELECT installation_id::text FROM aegis_ops.installation")
            row = cursor.fetchone()
            if row is not None:
                return str(row[0])
        cursor.execute(
            "SELECT datname || ':' || oid FROM pg_database WHERE datname = current_database()"
        )
        return str(cursor.fetchone()[0])


def latest_marker() -> Marker | None:
    """The newest ``keyring-reset-completed`` event by id (insertion order, not wall clock)."""
    event = (
        SecurityEvent.objects.filter(action=SecurityEvent.Action.KEYRING_RESET_COMPLETED)
        .order_by("-id")
        .first()
    )
    if event is None:
        return None
    match = TARGET.match(event.target)
    if match is None or not ATTEMPT.match(event.request_id):
        raise ResetRefusedError("ambiguous-state")
    return Marker(int(event.pk), event.request_id, match.group(1))


def needed_key_ids() -> set[str]:
    """Key ids that the database needs to open its sealed values."""
    devices = set(TotpDevice.objects.values_list("key_id", flat=True))
    codes = set(RecoveryCode.objects.filter(used_at=None).values_list("key_id", flat=True))
    return devices | codes


def assess(ring: Path) -> str:
    """``usable``, ``missing``, ``invalid`` or ``mismatched``. A ring is usable when it loads,
    holds every needed key and, after a reset, its active key is the marker's key."""
    if not ring.exists() and not ring.is_symlink():
        return "missing"
    try:
        loaded = keyring.load(ring)
    except keyring.KeyRingUnavailableError:
        return "invalid"
    if not needed_key_ids() <= set(loaded.keys):
        return "mismatched"
    marker = latest_marker()
    if marker is not None and loaded.active_id != marker.key_id:
        return "mismatched"
    return "usable"


def guard(ring: keyring.KeyRing) -> None:
    """Raise ``keyring-reset-incomplete`` (as ``ValueError`` text for the caller to map)
    unless the ring's active key is the newest reset's key. Used by host recovery at
    preparation and inside its commit transaction."""
    marker = latest_marker()
    if marker is not None and ring.active_id != marker.key_id:
        raise ResetIncompleteError


class ResetIncompleteError(Exception):
    """A completed reset is not activated: the ring's active key is not the marker's key."""


def _other_clients() -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND pid <> pg_backend_pid() AND backend_type = 'client backend'"
        )
        return int(cursor.fetchone()[0])


def _xact_status(xid: int) -> str | None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_xact_status(%s::text::xid8)", [str(xid)])
        row = cursor.fetchone()
    return None if row is None else row[0]


# --- locks ----------------------------------------------------------------------------------


def _take_locks(ring: Path, prepared: Prepared) -> None:
    path = lock_file_of(ring)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        raise ResetRefusedError("ring-directory-invalid") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise ResetRefusedError("reset-in-progress") from None

    def unlock_file() -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    prepared._locks.append(unlock_file)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [ADVISORY_KEY])
        if not cursor.fetchone()[0]:
            prepared.release()
            raise ResetRefusedError("reset-in-progress")

    def unlock_db() -> None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [ADVISORY_KEY])

    prepared._locks.append(unlock_db)


# --- prepare --------------------------------------------------------------------------------


def prepare(
    ring: Path,
    *,
    confirmation: str,
    require_exclusive: bool = True,
    declare_lost: str | None = None,
) -> Prepared:
    """Check the preconditions and decide what this run does; changes nothing durable
    except discarding staging directories of attempts that are settled as never committed.
    The caller must call ``Prepared.release()`` (``run`` does).

    ``require_exclusive`` (always on in the command) refuses while another client is
    connected to the database. Tests of concurrent sign-in and recovery switch it off to show
    that the reset stays safe without the exclusion."""
    if not ring.parent.is_dir():
        raise ResetRefusedError("ring-directory-invalid")
    try:
        if not secrets.compare_digest(confirmation.strip(), installation_id()):
            raise ResetRefusedError("not-confirmed")
        if require_exclusive and _other_clients():
            raise ResetRefusedError("database-in-use")
    except ResetRefusedError:
        raise
    except Exception as exc:
        log.warning("identity: key ring reset not prepared (error=%s)", type(exc).__name__)
        raise ResetRefusedError("database-error") from None
    prepared = Prepared(
        ring=ring,
        action="new",
        attempt=ATTEMPT_PREFIX + secrets.token_hex(16),
        declare_lost=declare_lost,
    )
    _take_locks(ring, prepared)
    try:
        _decide(prepared)
    except BaseException:
        prepared.release()
        raise
    return prepared


def _decide(prepared: Prepared) -> None:
    ring = prepared.ring
    marker = latest_marker()
    stagings = _stagings(ring)
    named = prepared.declare_lost
    if marker is not None:
        declared = _declaration_state(ring, marker.attempt)  # "pending", "declared" or ""
        # F-065: a declaration of an earlier attempt that this marker's reset replaced. The
        # same --declare-lost command repeated after the replacement committed resumes that
        # replacement (activate, confirm or already complete); it never revokes again.
        replaced = _replaced_by(ring, marker)
        repeat = named is not None and named == replaced
        if repeat:
            prepared.lost, prepared.declaration = replaced, "already-recorded"
        elif named is not None and declared != "declared" and named != marker.attempt:
            raise ResetRefusedError("not-pending")  # names an attempt that is not pending
        current = _loaded_active(ring)
        held = _loaded_keys(ring)
        if current != marker.key_id and marker.key_id in held:
            # The reset's key is present but another key is active: a configuration error
            # to correct by hand, never a reason to revoke everything again.
            raise ResetRefusedError("ambiguous-state")
        if current == marker.key_id:
            if stagings.get(marker.attempt) is not None:
                raise ResetRefusedError("ambiguous-state")  # active AND still staged
            if declared == "declared":
                # Declared lost, yet the ring reads back with that key (restored by hand?):
                # the operator decides; nothing is changed (ADR-034 D9 operator resolution).
                raise ResetRefusedError("ambiguous-state")
            if named is not None and not repeat:
                raise ResetRefusedError("ring-usable")  # the activated ring reads back
            prepared.action, prepared.attempt, prepared.marker = (
                "already-complete",
                marker.attempt,
                marker,
            )
            prepared.key_id = marker.key_id
            _discard_settled(ring, stagings, keep=None)
            return
        if marker.attempt in stagings:
            if (named is not None and not repeat) or declared == "declared":
                raise ResetRefusedError("ambiguous-state")  # nothing was activated yet
            prepared.action, prepared.attempt, prepared.marker = "activate", marker.attempt, marker
            prepared.key_id = marker.key_id
            others = {a: p for a, p in stagings.items() if a != marker.attempt}
            _discard_settled(ring, others, keep=None)
            return
        if declared == "pending":
            # Renamed onto the ring path but never read back (F-061). A re-run only confirms
            # this attempt; it never authorises another revocation. Only the operator's
            # explicit declaration that this activated ring is lost (``declare_lost``) does.
            if named is None or repeat:
                prepared.action, prepared.attempt = "confirm", marker.attempt
                prepared.marker = marker
                prepared.key_id = marker.key_id
                return
            if assess(ring) == "usable":
                raise ResetRefusedError("ring-usable")
            _discard_settled(ring, stagings, keep=None)
            _record_loss(ring, marker.attempt)
            prepared.lost, prepared.declaration = marker.attempt, "recorded"
            prepared.marker = marker
            return
        if declared == "declared":
            # F-065: the declaration is on disk, its replacement never committed (a failure
            # after the record was kept and before the replacement's commit). Only the same
            # declaration continues; a plain run must not start an undeclared reset, and the
            # declaration is never applied twice.
            if named != marker.attempt:
                refused = ResetRefusedError("declared-lost" if named is None else "not-pending")
                refused.declared, refused.declaration = marker.attempt, "recorded"
                raise refused
            if assess(ring) == "usable":
                raise ResetRefusedError("ring-usable")
            _discard_settled(ring, stagings, keep=None)
            prepared.lost, prepared.declaration = marker.attempt, "already-recorded"
            prepared.marker = marker
            return
        if repeat:
            # The replacement committed, but its staging and record are gone and the ring
            # does not hold its key: the replacement's own loss, never the earlier one.
            raise ResetRefusedError("not-pending")
    if named is not None:
        raise ResetRefusedError("not-pending")  # no unconfirmed activation to declare lost
    # No pending activation: a new reset is only for a ring that is not usable.
    state = assess(ring)
    if state == "usable":
        raise ResetRefusedError("ring-usable")
    _discard_settled(ring, stagings, keep=None)
    prepared.marker = marker


def _declaration_state(ring: Path, attempt: str) -> str:
    """``pending`` (the transaction record is beside the ring: activation unconfirmed),
    ``declared`` (only the kept lost record exists: the operator declared it lost) or ``""``
    (neither). Both at once, or anything that is not a plain file, is refused."""
    found = []
    for path in (xid_file_of(ring, attempt), lost_record_of(ring, attempt)):
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            found.append(False)
            continue
        except OSError:
            raise ResetRefusedError("ambiguous-state") from None
        if not stat.S_ISREG(info.st_mode):
            raise ResetRefusedError("ambiguous-state")
        found.append(True)
    if all(found):
        raise ResetRefusedError("ambiguous-state")
    return "pending" if found[0] else "declared" if found[1] else ""


def _replaced_by(ring: Path, marker: Marker) -> str | None:
    """The attempt that the marker's reset replaced after a loss declaration: the previous
    completed reset, when its lost record is kept. ``None`` otherwise."""
    try:
        previous = (
            SecurityEvent.objects.filter(
                action=SecurityEvent.Action.KEYRING_RESET_COMPLETED, id__lt=marker.event_id
            )
            .order_by("-id")
            .values_list("request_id", flat=True)
            .first()
        )
    except Exception:
        raise ResetRefusedError("database-error") from None
    if previous is None or not ATTEMPT.match(previous):
        return None
    return previous if os.path.lexists(lost_record_of(ring, previous)) else None


def _record_loss(ring: Path, attempt: str) -> None:
    """Keep the declared-lost attempt's transaction record as evidence under another name;
    afterwards the attempt is no longer pending and a new reset may proceed.

    F-065: a failure is reported with what is on disk, never as "not changed" once the
    rename happened: ``declared`` names the attempt and ``declaration`` is ``unsynced`` (the
    rename happened, its sync failed). The repeated command continues either way."""
    target = lost_record_of(ring, attempt)
    stage = "declare"
    try:
        os.rename(xid_file_of(ring, attempt), target)
        stage = "declare-sync"
        _at("declared")
        _fsync_dir(ring.parent)
        _at("declared-synced")
    except OSError as exc:
        log.error(
            "identity: key ring reset: loss declaration failed (stage=%s, %s)",
            stage,
            type(exc).__name__,
        )
        refused = ResetRefusedError("filesystem-error")
        refused.stage = stage
        if os.path.lexists(target):
            refused.declared, refused.declaration = attempt, "unsynced"
        raise refused from None
    log.warning("identity: key ring reset: unconfirmed activation of %s declared lost", attempt)


def _loaded_keys(ring: Path) -> set[str]:
    try:
        return set(keyring.load(ring).keys)
    except keyring.KeyRingUnavailableError:
        return set()


def _loaded_active(ring: Path) -> str | None:
    try:
        return keyring.load(ring).active_id
    except keyring.KeyRingUnavailableError:
        return None


#: The exact bytes ``_write_xid`` writes: a decimal transaction id without leading zero and
#: exactly one LF (F-060, COORD-20261222-PO-009). A record without its LF may be a truncated
#: longer id, so it is never read as an id; nor is a record with a second terminator, a CR,
#: or more bytes than the longest possible record.
XID_RECORD = re.compile(rb"[1-9][0-9]{0,19}\n")
XID_RECORD_MAX = 21  # 20 digits and the LF
XID_MAX = 2**64 - 1  # xid8 range


def parse_xid_record(data: bytes) -> int | None:
    """The transaction id of an exact record, else None (never a guess)."""
    if len(data) > XID_RECORD_MAX or XID_RECORD.fullmatch(data) is None:
        return None
    value = int(data[:-1])
    return value if value <= XID_MAX else None


def read_xid_record(path: Path) -> bytes:
    """Read at most one byte more than the longest record, without following a link."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        return os.read(fd, XID_RECORD_MAX + 1)
    finally:
        os.close(fd)


def _discard_settled(ring: Path, stagings: dict[str, Path], keep: str | None) -> None:
    """Remove the staging directories of attempts that are *known* never to have committed
    (F-060). Every directory is classified first; only when all of them are known to be
    disposable is anything removed. Any other evidence refuses the run without a change.

    Disposable: no completed event for the attempt, and either no transaction file (the
    attempt stopped before its transaction wrote anything: the file is written and synced
    before the first database write) or a well-formed transaction id that PostgreSQL reports
    as ``aborted``. Refused (nothing removed): a completed event (``ambiguous-state``), an
    unreadable, empty, partial or malformed transaction file, a transaction status that is
    ``committed`` or unknown (``None``: older than the status horizon, or never assigned),
    a database error (``ambiguous-state`` / ``database-error``), ``in progress``
    (``reset-in-progress``), or a staging path that is not a plain directory."""
    disposable = [
        attempt
        for attempt in sorted(stagings)
        if attempt != keep and _known_uncommitted(ring, attempt, stagings[attempt])
    ]
    if not disposable:
        return
    try:
        for attempt in disposable:
            shutil.rmtree(stagings[attempt])
            xid_file_of(ring, attempt).unlink(missing_ok=True)
        _fsync_dir(ring.parent)
    except OSError:
        raise ResetRefusedError("filesystem-error") from None


def _known_uncommitted(ring: Path, attempt: str, path: Path) -> bool:
    """True when the attempt is known never to have committed; raises otherwise. Reads
    only: no file, credential or event is changed here."""
    try:
        info = os.lstat(path)
    except OSError:
        raise ResetRefusedError("ambiguous-state") from None
    if not stat.S_ISDIR(info.st_mode):
        raise ResetRefusedError("ambiguous-state")
    try:
        if SecurityEvent.objects.filter(
            action=SecurityEvent.Action.KEYRING_RESET_COMPLETED, request_id=attempt
        ).exists():
            raise ResetRefusedError("ambiguous-state")  # committed but not the newest marker
    except ResetRefusedError:
        raise
    except Exception:
        raise ResetRefusedError("database-error") from None
    xid_file = xid_file_of(ring, attempt)
    try:
        xid_info = os.lstat(xid_file)
    except FileNotFoundError:
        return True  # stopped before the transaction's first write
    except OSError:
        raise ResetRefusedError("ambiguous-state") from None
    if not stat.S_ISREG(xid_info.st_mode):
        raise ResetRefusedError("ambiguous-state")
    try:
        record = read_xid_record(xid_file)
    except OSError:
        raise ResetRefusedError("ambiguous-state") from None
    xid = parse_xid_record(record)
    if xid is None:
        # Incomplete, truncated or damaged: checked before any status lookup or removal.
        raise ResetRefusedError("ambiguous-state")
    try:
        status = _xact_status(xid)
    except Exception:
        raise ResetRefusedError("ambiguous-state") from None
    if status == "aborted":
        return True
    if status == "in progress":
        raise ResetRefusedError("reset-in-progress")
    raise ResetRefusedError("ambiguous-state")  # committed without its event, or unknown


# --- stage ----------------------------------------------------------------------------------


def stage(prepared: Prepared) -> str:
    staging = staging_of(prepared.ring, prepared.attempt)
    try:
        staging.mkdir(mode=0o700)
        os.chmod(staging, 0o700)
        key = secrets.token_bytes(keyring.KEY_BYTES)
        kid = keyring.key_id_of(key)
        fd = os.open(staging / f"{kid}.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(key)
            handle.flush()
            os.fsync(handle.fileno())
        _fsync_dir(staging)
        _fsync_dir(prepared.ring.parent)
        prepared.key_id = kid
        _at("staged")
    except OSError as exc:
        log.error("identity: key ring reset: staging failed (%s)", type(exc).__name__)
        raise ResetRefusedError("filesystem-error") from None
    return kid


def validate_staging(ring: Path, attempt: str, key_id: str) -> None:
    """The staged directory holds exactly one valid key with the committed id, owned by the
    running user, not accessible to others, with no symbolic link anywhere."""
    staging = staging_of(ring, attempt)
    try:
        info = os.lstat(staging)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            raise ResetRefusedError("staging-invalid")
        if stat.S_IMODE(info.st_mode) != 0o700:
            raise ResetRefusedError("staging-invalid")
        entries = list(staging.iterdir())
        if [p.name for p in entries] != [f"{key_id}.key"]:
            raise ResetRefusedError("staging-invalid")
        key_info = os.lstat(entries[0])
        if not stat.S_ISREG(key_info.st_mode) or key_info.st_uid != os.geteuid():
            raise ResetRefusedError("staging-invalid")
        if stat.S_IMODE(key_info.st_mode) != 0o600:
            raise ResetRefusedError("staging-invalid")
        loaded = keyring.load(staging)
    except ResetRefusedError:
        raise
    except OSError, keyring.KeyRingUnavailableError:
        raise ResetRefusedError("staging-invalid") from None
    if loaded.active_id != key_id or list(loaded.keys) != [key_id]:
        raise ResetRefusedError("staging-invalid")


# --- commit ---------------------------------------------------------------------------------


def commit(prepared: Prepared, *, clock: Clock = timezone.now) -> tuple[int, int]:
    """The single database transaction. Returns (accounts, sessions revoked). Raises
    ``ResetRefusedError`` for a known rollback and ``ResetUncertainError`` when the commit
    was not acknowledged."""
    kid = prepared.key_id
    assert kid is not None  # noqa: S101 - stage() ran
    validate_staging(prepared.ring, prepared.attempt, kid)
    body_done = False
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
                cursor.execute("SELECT pg_current_xact_id()::text")
                prepared.xid = int(cursor.fetchone()[0])
            _write_xid(prepared)
            _at("xid-recorded")
            accounts = len(
                list(Account.objects.select_for_update().order_by("id").values_list("id"))
            )
            sessions = SessionRecord.objects.count()
            TotpDevice.objects.all().delete()
            RecoveryCode.objects.all().delete()
            PendingSecondFactor.objects.all().delete()
            SessionRecord.objects.all().delete()
            sessions_store.delete_all()  # both stores, pre-authentication rows included
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE identity_account SET needs_reenrolment = true, "
                    "credential_version = credential_version + 1"
                )
            SecurityEvent.objects.create(
                occurred_at=clock(),
                actor="host",
                action=SecurityEvent.Action.KEYRING_RESET_COMPLETED,
                target=f"k={kid}:a={accounts}:s={sessions}",
                outcome=SecurityEvent.Outcome.SUCCESS,
                request_id=prepared.attempt,
            )
            _at("before-commit")
            body_done = True
    except ResetRefusedError:
        raise
    except Exception as exc:
        if body_done:
            log.warning("identity: key ring reset commit not acknowledged (%s)", type(exc).__name__)
            raise ResetUncertainError(prepared.attempt, prepared.xid or 0) from None
        log.warning("identity: key ring reset not committed (error=%s)", type(exc).__name__)
        raise ResetRefusedError("database-error") from None
    except BaseException:
        if body_done:
            raise ResetUncertainError(prepared.attempt, prepared.xid or 0) from None
        raise
    log.info("identity: key ring reset committed (accounts: %d, sessions: %d)", accounts, sessions)
    _at("committed")
    return accounts, sessions


def _write_xid(prepared: Prepared) -> None:
    path = xid_file_of(prepared.ring, prepared.attempt)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        record = f"{prepared.xid}\n".encode("ascii")
        if parse_xid_record(record) != prepared.xid:  # writer and reader must agree
            raise OSError("transaction record format")
        with os.fdopen(fd, "wb") as handle:
            handle.write(record)
            handle.flush()
            os.fsync(handle.fileno())
        _fsync_dir(prepared.ring.parent)
    except OSError as exc:
        log.error(
            "identity: key ring reset: cannot record the transaction (%s)", type(exc).__name__
        )
        raise ResetRefusedError("filesystem-error") from None


# --- activate -------------------------------------------------------------------------------


#: Activation stages, as reported after a committed reset (DEC-029: exit 5 with the stage).
#: Before the rename onto the ring path: ``validate``, ``retire`` (old ring moved aside and
#: synced), ``rename``. From that rename on (unconfirmed): ``sync-ring``, ``read-back``,
#: ``remove-xid``, ``sync-cleanup``. The transaction record is removed only after the read-back
#: succeeded, so an unreadable ring stays pending across runs (F-061, PO-009).
UNCONFIRMED_STAGES = ("sync-ring", "read-back", "remove-xid", "sync-cleanup")


def _refused_at(reason: str, stage: str) -> ResetRefusedError:
    refused = ResetRefusedError(reason)
    refused.stage = stage
    refused.unconfirmed = stage in UNCONFIRMED_STAGES
    return refused


def activate(prepared: Prepared) -> None:
    """Validate the staged key, move the old ring aside, rename, sync, clean up, verify.
    Resumable: a run after an interruption between the two renames finds no ring and the
    retired directory.

    Two failure classes (F-061), both reported with their stage: before the staged directory
    is renamed onto the ring path, the activation is known not to have happened (a re-run
    activates). From that rename on, the ring path already holds the new key, so a failure
    of the sync, of the transaction-file clean-up or of the read-back is *unconfirmed*
    (``unconfirmed``); a re-run confirms it (``confirm_activation``) and never commits
    again."""
    ring, attempt, kid = prepared.ring, prepared.attempt, prepared.key_id
    assert kid is not None  # noqa: S101 - set by stage() or by the marker
    try:
        validate_staging(ring, attempt, kid)
    except ResetRefusedError as exc:
        exc.stage = "validate"
        raise
    retired = retired_of(ring, attempt)
    stage = "retire"
    try:
        if ring.exists() or ring.is_symlink():
            if retired.exists():
                raise _refused_at("ambiguous-state", stage)
            os.rename(ring, retired)
            if retired.is_dir() and not retired.is_symlink():
                os.chmod(retired, 0o700)  # quarantine: owner only, until the operator decides
            _fsync_dir(ring.parent)
            _at("retired")
        stage = "rename"
        os.rename(staging_of(ring, attempt), ring)
    except ResetRefusedError:
        raise
    except OSError as exc:
        log.error(
            "identity: key ring reset: activation failed (stage=%s, %s)", stage, type(exc).__name__
        )
        raise _refused_at("filesystem-error", stage) from None
    _at("renamed")
    confirm_activation(ring, attempt, kid)
    _at("activated")


def confirm_activation(ring: Path, attempt: str, kid: str) -> bool:
    """Make the rename durable, read the ring back, and only then remove the attempt's
    transaction record (the pending state, F-061). Returns True when a record was still
    present (an earlier run stopped after the rename). Raises an *unconfirmed* refusal, with
    its stage, on any failure; the record then stays and the next run confirms again."""
    xid_file = xid_file_of(ring, attempt)
    stage = "sync-ring"
    try:
        _fsync_dir(ring.parent)
        _at("renamed-synced")
    except OSError as exc:
        log.error(
            "identity: key ring reset: activation not confirmed (stage=%s, %s)",
            stage,
            type(exc).__name__,
        )
        raise _refused_at("filesystem-error", stage) from None
    if _loaded_active(ring) != kid:
        raise _refused_at("ambiguous-state", "read-back")
    _at("read-back")
    try:
        stage = "remove-xid"
        present = xid_file.exists() or xid_file.is_symlink()
        xid_file.unlink(missing_ok=True)
        _at("xid-removed")
        stage = "sync-cleanup"
        _fsync_dir(ring.parent)
    except OSError as exc:
        log.error(
            "identity: key ring reset: activation not confirmed (stage=%s, %s)",
            stage,
            type(exc).__name__,
        )
        raise _refused_at("filesystem-error", stage) from None
    return present


# --- whole run, reconcile, audit ------------------------------------------------------------


def run(
    ring: Path,
    *,
    confirmation: str,
    clock: Clock = timezone.now,
    require_exclusive: bool = True,
    declare_lost: str | None = None,
) -> Result:
    """Prepare, then do exactly what is left: nothing, confirmation or activation only, or a
    new reset (for an unconfirmed activation only after ``declare_lost`` names it)."""
    prepared = prepare(
        ring,
        confirmation=confirmation,
        require_exclusive=require_exclusive,
        declare_lost=declare_lost,
    )
    try:
        if prepared.action in ("already-complete", "confirm"):
            assert prepared.key_id is not None  # noqa: S101
            try:
                pending = confirm_activation(ring, prepared.attempt, prepared.key_id)
            except ResetRefusedError as exc:
                exc.after_commit = True
                exc.attempt = prepared.attempt
                raise
            action = "confirmed" if pending else "already-complete"
            return Result(
                action,
                prepared.attempt,
                prepared.key_id,
                lost=prepared.lost,
                declaration=prepared.declaration,
            )
        if prepared.action == "activate":
            try:
                activate(prepared)
            except ResetRefusedError as exc:
                exc.after_commit = True
                exc.attempt = prepared.attempt
                raise
            assert prepared.key_id is not None  # noqa: S101
            return Result(
                "activated",
                prepared.attempt,
                prepared.key_id,
                lost=prepared.lost,
                declaration=prepared.declaration,
            )
        try:
            kid = stage(prepared)
        except ResetRefusedError as exc:
            _declared_before_commit(exc, prepared, "stage")
            raise
        try:
            accounts, sessions = commit(prepared, clock=clock)
        except ResetRefusedError as exc:
            _declared_before_commit(exc, prepared, "commit")
            raise
        except ResetUncertainError as exc:
            exc.declared = prepared.lost or ""
            raise
        try:
            activate(prepared)
        except ResetRefusedError as exc:
            exc.after_commit = True
            exc.attempt = prepared.attempt
            raise
        return Result(
            "reset",
            prepared.attempt,
            kid,
            accounts,
            sessions,
            lost=prepared.lost,
            declaration=prepared.declaration,
        )
    finally:
        prepared.release()


def _declared_before_commit(exc: ResetRefusedError, prepared: Prepared, stage: str) -> None:
    """F-065: a replacement that failed before its commit leaves every credential unchanged,
    but the declaration it continues is on disk: report both, never "not changed"."""
    if prepared.lost is not None:
        exc.declared, exc.declaration = prepared.lost, "recorded"
        exc.stage = exc.stage or stage


def reconcile(attempt: str, xid: int, conninfo: dict[str, str] | None = None) -> str:
    """``committed`` (this attempt's event visible and the transaction committed),
    ``not-changed`` (settled rollback, no event) or ``unknown``; read-only, new connection."""
    if not ATTEMPT.match(attempt):
        return "unknown"
    connection.close()
    if conninfo is None:
        status = _xact_status(xid)
        event = SecurityEvent.objects.filter(
            action=SecurityEvent.Action.KEYRING_RESET_COMPLETED, request_id=attempt
        ).exists()
    else:
        with psycopg.connect(make_conninfo(**conninfo), autocommit=True) as conn:
            row = conn.execute("SELECT pg_xact_status(%s::text::xid8)", [str(xid)]).fetchone()
            status = row[0] if row else None
            event = (
                conn.execute(
                    "SELECT 1 FROM identity_securityevent WHERE action = %s AND request_id = %s",
                    [SecurityEvent.Action.KEYRING_RESET_COMPLETED.value, attempt],
                ).fetchone()
                is not None
            )
    if status == "committed" and event:
        return "committed"
    if status == "aborted" and not event:
        return "not-changed"
    if status is None and event:
        return "committed"
    return "unknown"


def abort(reason: str, *, attempt: str = "", clock: Clock = timezone.now) -> None:
    """``keyring-reset-aborted`` with the reason class only (best effort, known no-change)."""
    reason = reason if reason in ResetRefusedError.REASONS else "database-error"
    try:
        with transaction.atomic():
            SecurityEvent.objects.create(
                occurred_at=clock(),
                actor="host",
                action=SecurityEvent.Action.KEYRING_RESET_ABORTED,
                target=reason,
                outcome=SecurityEvent.Outcome.REFUSED,
                request_id=attempt,
            )
    except Exception as exc:
        log.warning(
            "identity: security event not recorded (action=keyring-reset-aborted, error=%s)",
            type(exc).__name__,
        )
