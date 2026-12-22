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
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.utils import timezone
from psycopg.conninfo import make_conninfo

from identity import keyring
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
#: ``renamed-synced``, ``xid-removed``, ``activated``.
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


class ResetUncertainError(Exception):
    """The transaction body completed, but the commit was not acknowledged: reconcile
    (``reconcile``) before anything else; never retry blindly."""

    def __init__(self, attempt: str, xid: int) -> None:
        super().__init__(f"{attempt}.{xid}")
        self.attempt = attempt
        self.xid = xid


@dataclass(frozen=True)
class Marker:
    event_id: int
    attempt: str
    key_id: str


@dataclass
class Prepared:
    ring: Path
    action: str  # "already-complete", "activate" or "new"
    attempt: str
    marker: Marker | None = None
    key_id: str | None = None
    xid: int | None = None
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


# --- paths ----------------------------------------------------------------------------------


def staging_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.reset-{attempt}"


def xid_file_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.reset-{attempt}.xid"


def retired_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.retired-{attempt}"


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


def prepare(ring: Path, *, confirmation: str, require_exclusive: bool = True) -> Prepared:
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
    prepared = Prepared(ring=ring, action="new", attempt=ATTEMPT_PREFIX + secrets.token_hex(16))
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
    if marker is not None:
        current = _loaded_active(ring)
        held = _loaded_keys(ring)
        if current != marker.key_id and marker.key_id in held:
            # The reset's key is present but another key is active: a configuration error
            # to correct by hand, never a reason to revoke everything again.
            raise ResetRefusedError("ambiguous-state")
        if current == marker.key_id:
            if stagings.get(marker.attempt) is not None:
                raise ResetRefusedError("ambiguous-state")  # active AND still staged
            prepared.action, prepared.attempt, prepared.marker = (
                "already-complete",
                marker.attempt,
                marker,
            )
            prepared.key_id = marker.key_id
            _discard_settled(ring, stagings, keep=None)
            return
        if marker.attempt in stagings:
            prepared.action, prepared.attempt, prepared.marker = "activate", marker.attempt, marker
            prepared.key_id = marker.key_id
            others = {a: p for a, p in stagings.items() if a != marker.attempt}
            _discard_settled(ring, others, keep=None)
            return
    # No pending activation: a new reset is only for a ring that is not usable.
    state = assess(ring)
    if state == "usable":
        raise ResetRefusedError("ring-usable")
    _discard_settled(ring, stagings, keep=None)
    prepared.marker = marker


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


XID_TEXT = re.compile(r"^[1-9][0-9]{0,19}\n?$")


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
        text = xid_file.read_text(encoding="ascii")
    except OSError, UnicodeDecodeError:
        raise ResetRefusedError("ambiguous-state") from None
    if not XID_TEXT.match(text):
        raise ResetRefusedError("ambiguous-state")  # incomplete or damaged transaction file
    try:
        status = _xact_status(int(text))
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
    except OSError as exc:
        log.error("identity: key ring reset: staging failed (%s)", type(exc).__name__)
        raise ResetRefusedError("filesystem-error") from None
    prepared.key_id = kid
    _at("staged")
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
            Session.objects.all().delete()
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
        with os.fdopen(fd, "w") as handle:
            handle.write(f"{prepared.xid}\n")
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
#: synced), ``rename``. From that rename on (unconfirmed): ``sync-ring``, ``remove-xid``,
#: ``sync-cleanup``, ``read-back``.
UNCONFIRMED_STAGES = ("sync-ring", "remove-xid", "sync-cleanup", "read-back")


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
    """Make the rename durable and remove the attempt's transaction file, then read the
    ring back. Returns True when a transaction file was still present (an earlier run
    stopped after the rename). Raises an *unconfirmed* refusal, with its stage, on any
    failure."""
    xid_file = xid_file_of(ring, attempt)
    stage = "sync-ring"
    try:
        _fsync_dir(ring.parent)
        _at("renamed-synced")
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
    if _loaded_active(ring) != kid:
        raise _refused_at("ambiguous-state", "read-back")
    return present


# --- whole run, reconcile, audit ------------------------------------------------------------


def run(
    ring: Path,
    *,
    confirmation: str,
    clock: Clock = timezone.now,
    require_exclusive: bool = True,
) -> Result:
    """Prepare, then do exactly what is left: nothing, activation only, or a new reset."""
    prepared = prepare(ring, confirmation=confirmation, require_exclusive=require_exclusive)
    try:
        if prepared.action == "already-complete":
            assert prepared.key_id is not None  # noqa: S101
            try:
                pending = confirm_activation(ring, prepared.attempt, prepared.key_id)
            except ResetRefusedError as exc:
                exc.after_commit = True
                exc.attempt = prepared.attempt
                raise
            action = "confirmed" if pending else "already-complete"
            return Result(action, prepared.attempt, prepared.key_id)
        if prepared.action == "activate":
            try:
                activate(prepared)
            except ResetRefusedError as exc:
                exc.after_commit = True
                exc.attempt = prepared.attempt
                raise
            assert prepared.key_id is not None  # noqa: S101
            return Result("activated", prepared.attempt, prepared.key_id)
        kid = stage(prepared)
        accounts, sessions = commit(prepared, clock=clock)
        try:
            activate(prepared)
        except ResetRefusedError as exc:
            exc.after_commit = True
            exc.attempt = prepared.attempt
            raise
        return Result("reset", prepared.attempt, kid, accounts, sessions)
    finally:
        prepared.release()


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
