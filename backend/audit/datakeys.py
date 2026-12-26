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
