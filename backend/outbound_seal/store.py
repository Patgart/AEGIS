# SPDX-License-Identifier: AGPL-3.0-only
"""The sealed credential store (DEC-097, PO-052).

``put`` writes a value and never returns one. ``open_for_attach`` is the only read, and it runs
only after the caller's ``may_attach`` check has confirmed the binding (connector, destination,
not revoked). The active key comes from the one row ``data_key_state`` under a shared lock held
to commit; the use counter ``data_key_usage`` is written in the same transaction (ADR-036).
"""

from __future__ import annotations

import re
from collections.abc import Callable

import psycopg

from outbound_seal.seal import KEY_BYTES, KeySource, SealError, key_id_for, open_sealed, seal

HARD_NONCE_LIMIT = 2**32  # NIST SP 800-38D bound for random 96-bit nonces (ADR-036)
REFERENCE_RE = re.compile(r"^cred:[a-z0-9-]{1,64}/[a-z0-9-]{1,32}$")
PURPOSE = "connector-credential"


class SealedStore:
    """Holds the connection and the key source; no value and no key is kept on the object."""

    def __init__(self, conn: psycopg.Connection, keys: KeySource, *, purpose: str = PURPOSE):
        self._conn = conn
        self._keys = keys
        self._purpose = purpose

    def __repr__(self) -> str:
        return f"SealedStore(purpose={self._purpose!r})"

    def put(self, actor: str, reference: str, value: bytes) -> None:
        """Replaces the value for a bound reference. Returns nothing."""
        if not REFERENCE_RE.fullmatch(reference):
            raise SealError("not-bound")
        with self._conn.transaction():
            # The function takes the shared lock on the state row until commit (ADR-036); the
            # runtime role has EXECUTE on it and no write privilege on the row.
            active = self._conn.execute("SELECT data_key_active_shared()").fetchone()
            if active is None or active[0] is None:
                raise SealError("data-key-unavailable")
            key_id = str(active[0])
            bound = self._conn.execute(
                "SELECT 1 FROM outbound_credential_binding WHERE reference = %s AND NOT revoked",
                (reference,),
            ).fetchone()
            if bound is None:
                raise SealError("not-bound")
            counted = self._conn.execute(
                "UPDATE data_key_usage SET uses = uses + 1 WHERE key_id = %s AND uses < %s"
                " RETURNING uses",
                (key_id, HARD_NONCE_LIMIT),
            ).fetchone()
            if counted is None:  # unknown key, or the hard bound is reached: refuse, write nothing
                raise SealError("data-key-unavailable")
            key = self._key(key_id)
            nonce, ciphertext = seal(key, key_id, self._purpose, reference, value)
            # Replace in place, or insert: no upsert, so the runtime role never needs to read
            # the ciphertext column (ON CONFLICT would require table-level SELECT).
            replaced = self._conn.execute(
                "UPDATE outbound_credential_value SET key_id = %s, nonce = %s, ciphertext = %s,"
                " written_at = now(), written_by = %s WHERE reference = %s RETURNING reference",
                (key_id, nonce, ciphertext, actor, reference),
            ).fetchone()
            if replaced is None:
                self._conn.execute(
                    "INSERT INTO outbound_credential_value"
                    " (reference, key_id, nonce, ciphertext, written_by)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    (reference, key_id, nonce, ciphertext, actor),
                )

    def open_for_attach(self, reference: str, may_attach: Callable[[], bool]) -> bytes:
        """The attach path's read. Refuses unless the caller's binding check passes."""
        if not may_attach():
            raise SealError("not-attachable")
        row = self._conn.execute(
            "SELECT key_id, nonce, ciphertext FROM outbound_credential_value WHERE reference = %s",
            (reference,),
        ).fetchone()
        if row is None:
            raise SealError("value-not-openable")
        key_id = str(row[0])
        key = self._key(key_id)
        return open_sealed(key, key_id, self._purpose, reference, bytes(row[1]), bytes(row[2]))

    def _key(self, key_id: str) -> bytes:
        key = self._keys.key_bytes(key_id)
        if key is None or len(key) != KEY_BYTES or key_id_for(key) != key_id:
            raise SealError("data-key-unavailable")  # fails closed; never tries another key
        return key
