# SPDX-License-Identifier: AGPL-3.0-only
"""The sealed credential store (DEC-097, PO-052; DEC-098 for F-176, F-177, F-178).

``write_value`` seals one value under one live binding and runs in the caller's transaction; the
administration service calls it after the permission check and its audit event is written in the
same transaction. ``open_for_attach`` is the only read: one statement that joins the attach check
(connector, host, port, not revoked, destination enabled) with the value. A value belongs to one
binding; the associated data owner is ``<reference>#<binding id>``. The use counter and the key
lookup are one database function (``data_key_count_use``, owned by the migration role) that takes
the shared lock on the state row until commit (ADR-036).
"""

from __future__ import annotations

import re

import psycopg
from psycopg import errors

from outbound_seal.seal import (
    KEY_BYTES,
    KeySource,
    SealError,
    key_id_for,
    open_sealed,
    seal,
)

MAX_VALUE_BYTES = 8192
PURPOSE = "connector-credential"
# Header-safe visible ASCII, spaces allowed inside but not at the ends (F-177).
HEADER_SAFE = re.compile(rb"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")


def owner_for(reference: str, binding_id: int) -> str:
    """The associated-data owner: the full reference and the binding it was sealed under."""
    return f"{reference}#{binding_id}"


def _key(keys: KeySource, key_id: str) -> bytes:
    key = keys.key_bytes(key_id)
    if key is None or len(key) != KEY_BYTES or key_id_for(key) != key_id:
        raise SealError("data-key-unavailable")  # fails closed; never tries another key
    return key


def write_value(
    conn: psycopg.Connection,
    keys: KeySource,
    actor: str,
    binding_id: int,
    value: bytes,
    *,
    purpose: str = PURPOSE,
) -> tuple[str, str]:
    """Seals and stores the value for a live binding; returns (reference, key ID)."""
    if not value or len(value) > MAX_VALUE_BYTES or not HEADER_SAFE.fullmatch(value):
        raise SealError("invalid-value")
    bound = conn.execute(
        "SELECT reference FROM outbound_credential_binding WHERE id = %s AND NOT revoked FOR SHARE",
        (binding_id,),
    ).fetchone()
    if bound is None:
        raise SealError("not-bound")
    reference = str(bound[0])
    try:
        # One function: shared lock on the state row, limit check, one use counted, key ID back.
        counted = conn.execute("SELECT data_key_count_use()").fetchone()
    except errors.RaiseException:
        raise SealError("data-key-unavailable") from None
    if counted is None or counted[0] is None:
        raise SealError("data-key-unavailable")
    key_id = str(counted[0])
    key = _key(keys, key_id)
    nonce, ciphertext = seal(key, key_id, purpose, owner_for(reference, binding_id), value)
    # Replace in place, or insert: no upsert, so the runtime role never reads the ciphertext.
    replaced = conn.execute(
        "UPDATE outbound_credential_value SET key_id = %s, nonce = %s, ciphertext = %s,"
        " written_at = now(), written_by = %s WHERE binding_id = %s RETURNING binding_id",
        (key_id, nonce, ciphertext, actor, binding_id),
    ).fetchone()
    if replaced is None:
        conn.execute(
            "INSERT INTO outbound_credential_value"
            " (binding_id, reference, key_id, nonce, ciphertext, written_by)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            (binding_id, reference, key_id, nonce, ciphertext, actor),
        )
    return reference, key_id


def open_for_attach(
    conn: psycopg.Connection,
    keys: KeySource,
    connector_id: str,
    host: str,
    port: int,
    reference: str,
    *,
    purpose: str = PURPOSE,
) -> bytes:
    """The attach read. One statement; refused unless the binding is live for this destination."""
    row = conn.execute(
        "SELECT v.binding_id, v.key_id, v.nonce, v.ciphertext"
        " FROM outbound_credential_value v"
        " JOIN outbound_credential_binding b ON b.id = v.binding_id"
        " JOIN outbound_destination d ON d.id = b.destination_id"
        " WHERE v.reference = %s AND b.connector_id = %s AND d.host = %s AND d.port = %s"
        " AND NOT b.revoked AND d.enabled",
        (reference, connector_id, host.lower().rstrip("."), port),
    ).fetchone()
    if row is None:
        raise SealError("not-attachable")
    binding_id = int(row[0])
    key_id = str(row[1])
    key = _key(keys, key_id)
    return open_sealed(
        key, key_id, purpose, owner_for(reference, binding_id), bytes(row[2]), bytes(row[3])
    )
