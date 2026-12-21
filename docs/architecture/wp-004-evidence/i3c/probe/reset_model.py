# SPDX-License-Identifier: AGPL-3.0-only
"""DISPOSABLE PROBE (WP-004 I3c discovery, COORD-20261221-PO-012). Not product code.

A model of the proposed host-only identity key ring reset (ADR-034 D9 "Key ring reset (I3c
proposal)"), written against the accepted I1-I3b internal identity package so that the probe
can show its effect on real sign-in, sessions and host recovery. It is imported only by the
probe tests in this directory, never by ``backend/``.

Transition order (one attempt ``kr1-<32 hex>``):

1. assess   - the configured ring is missing, invalid, or does not hold every key that the
              database needs (``mismatched``); a usable ring is refused (``ring-usable``).
2. stage    - a new 32-byte key in ``.<ring>.reset-<attempt>/`` (0700/0600, fsync file+dir).
              Durable filesystem change 1; nothing reads the staging directory.
3. commit   - ONE database transaction: lock every account (id order, ``FOR UPDATE``), delete
              TOTP devices, recovery codes, pending second-factor contexts, session registry
              rows and every Django session row (setup contexts included), mark every account
              ``needs_reenrolment`` and increment ``credential_version``, record
              ``keyring-reset-completed`` (target ``k=<new key id>:a=<accounts>:s=<sessions>``,
              request id = attempt). Durable database change 2; the transaction id is
              recorded first so that an unknown commit result can be reconciled.
4. activate - move the old ring (if any) to ``.<ring>.retired-<attempt>/``, then rename the
              staging directory to the ring path, fsync the parent. Durable filesystem
              changes 3a and 3b.

Resume rule (a re-run after any interruption): if the newest completed reset names key K and
the ring already holds K, the reset is complete; if a staging directory holds K, only step 4
runs; otherwise a new attempt starts from step 1 (stale staging directories of attempts that
never committed are removed first).

The database is changed before the filesystem: an interrupted or failed database step leaves
the installation exactly as before (old ring in place), and after the commit no sealed value
exists that any ring could open, so every intermediate state fails closed.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import psycopg
from django.db import connection, transaction
from psycopg.conninfo import make_conninfo

from identity import keyring

ATTEMPT_PREFIX = "kr1-"
COMPLETED = "keyring-reset-completed"
ABORTED = "keyring-reset-aborted"
TARGET = re.compile(r"^k=([0-9a-f]{16}):a=([0-9]+):s=([0-9]+)$")

#: Fault points, in transition order. ``Interrupted`` is raised at the named point, which
#: models a crash, a kill or a power loss at that moment (nothing after it runs).
POINTS = (
    "assessed",  # before any durable change
    "staged-partial",  # key file written but not complete / not synced
    "staged",  # staging complete and synced, database untouched
    "before-commit",  # inside the transaction, every write done, not committed
    "commit-unknown",  # COMMIT sent, acknowledgement lost
    "committed",  # database reset, filesystem not yet activated
    "retired",  # old ring moved away, staging not yet renamed (no ring at the path)
    "activated",  # complete; nothing left to do
)

#: Probe-only stand-in for the proposed migration ``identity.0004`` (event actions only).
WIDEN_EVENTS = """
ALTER TABLE identity_securityevent DROP CONSTRAINT identity_event_action_bounded;
ALTER TABLE identity_securityevent ADD CONSTRAINT identity_event_action_bounded CHECK (action IN (
 'enrolment-token-issued','enrolment-issue-refused','enrolment-completed',
 'enrolment-completion-refused','enrolment-completion-failed','sign-in-password-verified',
 'sign-in-completed','sign-in-failed','sign-in-failure-streak','recovery-code-used',
 'totp-enrolled','session-signed-out','session-expired','session-revoked',
 'identity-unavailable','host-recovery-completed','host-recovery-aborted',
 'keyring-reset-completed','keyring-reset-aborted'));
"""


class Interrupted(Exception):  # noqa: N818 - models an external interruption, not an error
    """The process stopped at a fault point."""


class Refused(Exception):  # noqa: N818
    """A precondition failed; nothing changed. ``reason`` is a bounded class."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Uncertain(Exception):  # noqa: N818
    """The commit result is unknown; reconcile with the transaction id and the attempt."""

    def __init__(self, attempt: str, xid: int) -> None:
        super().__init__(f"{attempt}.{xid}")
        self.attempt = attempt
        self.xid = xid


@dataclass(frozen=True)
class Outcome:
    state: str  # reset, activated-only, already-complete
    attempt: str
    key_id: str
    accounts: int = 0
    sessions: int = 0


Hook = Callable[[str], None]

#: Mutation controls (probe only): each weakens one rule; ``run.sh`` expects the probe to fail
#: with every one of them. Selected with ``AEGIS_RESET_PROBE_MUTATION``.
MUTATIONS = (
    "no-account-lock",  # the transaction does not lock the accounts
    "no-version-bump",  # credential_version is not incremented
    "filesystem-first",  # the new ring is activated before the database commit
    "no-resume",  # a re-run always starts a new attempt
    "load-means-usable",  # any loadable ring counts as usable
    "keep-recovery-codes",  # recovery codes are not deleted
)


def mutated(name: str) -> bool:
    return os.environ.get("AEGIS_RESET_PROBE_MUTATION") == name


def _never(point: str) -> None:
    return None


def staging_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.reset-{attempt}"


def retired_of(ring: Path, attempt: str) -> Path:
    return ring.parent / f".{ring.name}.retired-{attempt}"


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# --- assessment -----------------------------------------------------------------------------


def needed_key_ids() -> set[str]:
    """Key ids the database needs: sealed TOTP secrets, unused recovery codes and the key of
    the newest completed reset (so a ring from before a reset is never accepted again)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT key_id FROM identity_totpdevice UNION "
            "SELECT key_id FROM identity_recoverycode WHERE used_at IS NULL"
        )
        needed = {row[0] for row in cursor.fetchall()}
    latest = latest_completed()
    if latest is not None and not needed:
        needed.add(latest[1])
    return needed


def latest_completed() -> tuple[str, str] | None:
    """(attempt, key id) of the newest ``keyring-reset-completed`` event."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT request_id, target FROM identity_securityevent WHERE action = %s "
            "ORDER BY occurred_at DESC, id DESC LIMIT 1",
            [COMPLETED],
        )
        row = cursor.fetchone()
    if row is None:
        return None
    match = TARGET.match(row[1])
    return (row[0], match.group(1)) if match else None


def assess(ring: Path) -> str:
    """``usable``, ``missing``, ``invalid`` or ``mismatched`` (ring valid, keys missing)."""
    if not ring.exists():
        return "missing"
    try:
        loaded = keyring.load(ring)
    except keyring.KeyRingUnavailableError:
        return "invalid"
    if mutated("load-means-usable"):
        return "usable"
    return "usable" if needed_key_ids() <= set(loaded.keys) else "mismatched"


# --- the reset ------------------------------------------------------------------------------


def _stage(ring: Path, attempt: str, hook: Hook) -> str:
    staging = staging_of(ring, attempt)
    staging.mkdir(mode=0o700)
    key = secrets.token_bytes(keyring.KEY_BYTES)
    kid = keyring.key_id_of(key)
    fd = os.open(staging / f"{kid}.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(key[:16])
        hook("staged-partial")
        handle.write(key[16:])
        handle.flush()
        os.fsync(handle.fileno())
    _fsync_dir(staging)
    _fsync_dir(ring.parent)
    hook("staged")
    return kid


def _commit(attempt: str, kid: str, hook: Hook) -> tuple[int, int]:
    xid = 0
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '10s'")
                cursor.execute("SELECT pg_current_xact_id()::text")
                xid = int(cursor.fetchone()[0])
                lock = "" if mutated("no-account-lock") else " FOR UPDATE"
                cursor.execute(f"SELECT id FROM identity_account ORDER BY id{lock}")  # noqa: S608
                accounts = len(cursor.fetchall())
                cursor.execute("SELECT count(*) FROM identity_sessionrecord")
                sessions = int(cursor.fetchone()[0])
                for table in (
                    "identity_totpdevice",
                    "identity_pendingsecondfactor"
                    if mutated("keep-recovery-codes")
                    else "identity_recoverycode",
                    "identity_pendingsecondfactor",
                    "identity_sessionrecord",
                    "django_session",
                ):
                    cursor.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
                bump = 0 if mutated("no-version-bump") else 1
                cursor.execute(
                    "UPDATE identity_account SET needs_reenrolment = true, "
                    "credential_version = credential_version + %s",
                    [bump],
                )
                cursor.execute(
                    "INSERT INTO identity_securityevent (occurred_at, actor, action, target, "
                    "outcome, request_id) VALUES (now(), 'host', %s, %s, 'success', %s)",
                    [COMPLETED, f"k={kid}:a={accounts}:s={sessions}", attempt],
                )
            hook("before-commit")
    except Interrupted:
        raise
    try:
        hook("commit-unknown")
    except Interrupted:
        raise Uncertain(attempt, xid) from None
    hook("committed")
    return accounts, sessions


def _activate(ring: Path, attempt: str, hook: Hook) -> None:
    staging = staging_of(ring, attempt)
    if ring.exists():
        os.rename(ring, retired_of(ring, attempt))
        _fsync_dir(ring.parent)
        hook("retired")
    os.rename(staging, ring)
    _fsync_dir(ring.parent)
    hook("activated")


def _activate_quietly(ring: Path, attempt: str) -> None:
    """Mutation ``filesystem-first`` only: activation without fault points."""
    if ring.exists():
        os.rename(ring, retired_of(ring, attempt))
    os.rename(staging_of(ring, attempt), ring)


def _discard_stale_staging(ring: Path, keep: str | None) -> None:
    for path in ring.parent.glob(f".{ring.name}.reset-{ATTEMPT_PREFIX}*"):
        if keep is None or not path.name.endswith(keep):
            shutil.rmtree(path)


def reset(ring: Path, *, hook: Hook = _never) -> Outcome:
    """Run or resume the reset (see the module docstring). Raises ``Refused``,
    ``Interrupted`` (probe fault) or ``Uncertain``."""
    latest = None if mutated("no-resume") else latest_completed()
    if latest is not None:
        attempt, kid = latest
        if ring.exists() and assess(ring) == "usable":
            try:
                if kid in keyring.load(ring).keys:
                    return Outcome("already-complete", attempt, kid)
            except keyring.KeyRingUnavailableError:
                pass
        staging = staging_of(ring, attempt)
        if (staging / f"{kid}.key").exists():
            _activate(ring, attempt, hook)
            _discard_stale_staging(ring, keep=None)
            return Outcome("activated-only", attempt, kid)
    state = assess(ring)
    if state == "usable":
        raise Refused("ring-usable")
    _discard_stale_staging(ring, keep=None)
    attempt = ATTEMPT_PREFIX + secrets.token_hex(16)
    hook("assessed")
    kid = _stage(ring, attempt, hook)
    if mutated("filesystem-first"):
        _activate_quietly(ring, attempt)
    accounts, sessions = _commit(attempt, kid, hook)
    if not mutated("filesystem-first"):
        _activate(ring, attempt, hook)
    return Outcome("reset", attempt, kid, accounts, sessions)


def reconcile(attempt: str, xid: int, conninfo: dict[str, str]) -> str:
    """``committed`` (with this attempt's event), ``not-changed`` or ``unknown``; read-only,
    on a new connection (the commit log, not a snapshot)."""
    with psycopg.connect(make_conninfo(**conninfo), autocommit=True) as conn:
        status = conn.execute("SELECT pg_xact_status(%s::text::xid8)", [str(xid)]).fetchone()
        event = conn.execute(
            "SELECT 1 FROM identity_securityevent WHERE action = %s AND request_id = %s",
            [COMPLETED, attempt],
        ).fetchone()
    state = status[0] if status else None
    if state == "committed" and event:
        return "committed"
    if state == "aborted" and not event:
        return "not-changed"
    return "unknown"
