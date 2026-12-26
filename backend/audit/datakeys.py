# SPDX-License-Identifier: AGPL-3.0-only
"""Offline state model for the data key ring (WP-006 ADR, DEV-603).

Holds no key bytes and no primitive.

It encodes the decisions that must hold before any encryption code exists: bootstrap
states, nonce bounds, the rotation journal and the restore ID-set rule.
"""

from __future__ import annotations

import enum
import hashlib
from dataclasses import dataclass, field

SOFT_NONCE_LIMIT = 2**30  # rotation due
HARD_NONCE_LIMIT = 2**32  # NIST SP 800-38D bound for random 96-bit nonces


class BootstrapError(RuntimeError):
    pass


class RefusedError(RuntimeError):
    pass


def key_id_for(key_bytes: bytes) -> str:
    """Key ID rule (K1 layout): first 16 hex digits of SHA-256 of the key bytes."""
    if len(key_bytes) != 32:
        raise ValueError("data key must be 32 bytes")
    digest: str = hashlib.sha256(key_bytes).hexdigest()
    return digest[:16]


@dataclass
class Ring:
    keys: dict[str, str] = field(default_factory=dict)  # key_id -> "active" | "retired"
    pending: str | None = None  # planned key ID of an unfinished bootstrap
    custody: set[str] = field(default_factory=set)  # key IDs in the custody record
    installation: str | None = None
    rows_present: bool = False  # any data-protected row exists
    usage: dict[str, int] = field(default_factory=dict)  # key_id -> encryptions

    def active(self) -> str:
        actives = [k for k, state in self.keys.items() if state == "active"]
        if len(actives) != 1:
            raise RefusedError("exactly one active key is required")
        return actives[0]


def bootstrap(ring: Ring, planned_id: str, installation: str) -> None:
    """Phase 1 and 2 in one model step. Refuses every non-empty or pending state."""
    if ring.pending is not None or ring.keys or ring.custody:
        raise BootstrapError("ring or custody already exists or bootstrap is pending")
    if ring.rows_present:
        raise BootstrapError("older installation with data rows: bootstrap refused")
    ring.pending = planned_id
    ring.keys[planned_id] = "active"
    ring.custody = {planned_id}
    ring.installation = installation
    ring.pending = None


def interrupted_after_key(ring: Ring, planned_id: str) -> None:
    """Model of a crash after the key file exists and before custody: pending state."""
    ring.pending = planned_id
    ring.keys[planned_id] = "active"


def verify_pending(ring: Ring, planned_id: str) -> None:
    """Completes phase 2 only for the file whose ID matches the marker."""
    if ring.pending is None:
        raise BootstrapError("no pending bootstrap")
    if ring.pending != planned_id or planned_id not in ring.keys:
        raise BootstrapError("pending marker and key file disagree: operator must decide")
    ring.custody = {planned_id}
    ring.pending = None


def encrypt_under(ring: Ring) -> str:
    """Account one encryption under the active key. Fails closed at the hard bound."""
    key = ring.active()
    count = ring.usage.get(key, 0)
    if count >= HARD_NONCE_LIMIT:
        raise RefusedError("data-key-unavailable: nonce bound reached")
    ring.usage[key] = count + 1
    return key


def rotation_due(ring: Ring) -> bool:
    return any(ring.usage.get(k, 0) >= SOFT_NONCE_LIMIT for k in ring.keys)


class Step(enum.StrEnum):
    PREPARED = "prepared"
    KEY_WRITTEN = "key-written"
    REWRAPPING = "rewrapping"
    VERIFIED = "verified"
    RETIRED = "retired"


_ORDER = [Step.PREPARED, Step.KEY_WRITTEN, Step.REWRAPPING, Step.VERIFIED, Step.RETIRED]


@dataclass
class Journal:
    old: str
    new: str
    step: Step = Step.PREPARED
    rows_under_old: int = 0

    def advance(self, to: Step, ring: Ring) -> None:
        if _ORDER.index(to) != _ORDER.index(self.step) + 1:
            raise RefusedError("journal steps run in order; resume at the recorded step")
        if to is Step.VERIFIED and self.rows_under_old != 0:
            raise RefusedError("rows still name the old key")
        if to is Step.RETIRED:
            if self.rows_under_old != 0:
                raise RefusedError("retirement refused while referenced")
            ring.keys[self.old] = "retired"
            ring.keys[self.new] = "active"
        self.step = to

    def rewrap_batch(self, n: int) -> None:
        if self.step not in (Step.KEY_WRITTEN, Step.REWRAPPING):
            raise RefusedError("rewrap needs key-written")
        self.rows_under_old = max(0, self.rows_under_old - n)
        self.step = Step.REWRAPPING


def restore_decision(dump_ids: set[str], ring_ids: set[str], custody_ids: set[str]) -> bool:
    """Restore proceeds only if the dump's keys are in the ring and the ring matches custody."""
    return dump_ids <= ring_ids and ring_ids == custody_ids


# --- ADR-036 amendments (DEC-092, revision 4 of the model) -------------------------------------
# One source for the active key: the database row decides. The ring file is a checked copy that
# never decides. Writers hold a shared lock on the row until commit; the switch takes it
# exclusively.


@dataclass
class ActiveRow:
    """Model of the one database row `data_key_state` (ADR D6, DEC-092 lock)."""

    active: str
    epoch: int = 0
    shared_holders: int = 0

    def begin_write(self) -> tuple[str, int]:
        """A writing transaction takes the shared lock and reads the active key."""
        self.shared_holders += 1
        return self.active, self.epoch

    def end_write(self) -> None:
        if self.shared_holders <= 0:
            raise RefusedError("no open writer")
        self.shared_holders -= 1

    def switch(self, new_key: str) -> None:
        """The switch takes the exclusive lock: it waits for open writers, then moves the row."""
        if self.shared_holders:
            raise RefusedError("switch waits for open writers")
        self.active = new_key
        self.epoch += 1


def checked_file_matches(row: ActiveRow, file_key: str | None) -> bool:
    """The ring file never decides; a mismatch is a refusal to write, not a switch."""
    return file_key is None or file_key == row.active


def restore_plan(
    dump_ids: set[str], ring_ids: set[str], archive_ids: set[str], custody_ids: set[str]
) -> tuple[set[str], bool]:
    """Which archived keys to return for decryption only, and whether the restore may proceed.

    A key that the dump needs and the ring lacks is returned from the retired archive only if the
    custody record lists it. Restore proceeds when every needed key is then available and every
    custody key is either in the ring or in the archive. A new active key is created afterwards.
    """
    missing = dump_ids - ring_ids
    returned = missing & archive_ids & custody_ids
    # D8 and DEC-092: a ring key the custody record does not list is a stale or foreign ring.
    ok = (
        (missing <= returned)
        and (custody_ids <= (ring_ids | archive_ids))
        and (ring_ids <= custody_ids)
    )
    return returned, ok


def restore_ring(ring: Ring, new_key: str, archive_ids: set[str]) -> None:
    """After a restore the restored usage counts are unknown and never used as the bound.

    Every key becomes retired, the counts are cleared, and a new active key with a zero count is
    created and recorded in custody before the first write. The new key ID must be unknown to the
    ring, the custody record and the retired archive (PO-034).
    """
    if new_key in ring.keys or new_key in ring.custody or new_key in archive_ids:
        raise RefusedError("restore needs a new key ID")
    ring.usage.clear()
    for key_id in ring.keys:
        ring.keys[key_id] = "retired"
    ring.keys[new_key] = "active"
    ring.custody.add(new_key)


@dataclass
class ResetState:
    """Confirmed, audited reset (ADR D7). A reset that is interrupted stays pending."""

    pending: bool = False
    keys: dict[str, str] = field(default_factory=dict)


def confirmed_reset(
    state: ResetState,
    *,
    typed_installation: str,
    installation: str,
    typed_rows: int,
    rows: int,
    in_use: bool,
    interrupt_after_mark: bool = False,
) -> None:
    if in_use:
        raise RefusedError("reset refused while a worker uses the ring")
    if typed_installation != installation or typed_rows != rows:
        raise RefusedError("reset confirmation does not match")
    state.pending = True  # recorded before the destructive step
    if interrupt_after_mark:
        raise RuntimeError("interrupted")
    state.keys.clear()
    state.pending = False


def resume_reset(state: ResetState) -> None:
    """A pending reset is finished only by repeating the confirmed command (no automatic resume)."""
    if not state.pending:
        raise RefusedError("no pending reset")
    raise RefusedError("pending reset: repeat the confirmed command")
