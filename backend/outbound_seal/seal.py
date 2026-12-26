# SPDX-License-Identifier: AGPL-3.0-only
"""AES-256-GCM sealing for one value (DEC-097). Pure functions; no storage here."""

from __future__ import annotations

import hashlib
import os
from typing import Literal, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12
KEY_BYTES = 32
Code = Literal[
    "data-key-unavailable",
    "value-not-openable",
    "not-bound",
    "not-attachable",
    "invalid-value",
]


class SealError(Exception):
    """A closed refusal. Its text is the code only; it never carries a value or a key."""

    def __init__(self, code: Code) -> None:
        super().__init__(code)
        self.code: Code = code

    def __repr__(self) -> str:
        return f"SealError({self.code!r})"


class KeySource(Protocol):
    """Gives the key bytes for a key ID. The data ring is behind this interface, never imported."""

    def key_bytes(self, key_id: str) -> bytes | None: ...


def key_id_for(key: bytes) -> str:
    """Key ID rule (K1 layout): first 16 hex digits of SHA-256 of the key bytes."""
    if len(key) != KEY_BYTES:
        raise ValueError("data key must be 32 bytes")
    return hashlib.sha256(key).hexdigest()[:16]


def associated_data(purpose: str, owner: str, key_id: str) -> bytes:
    """aegis/data/<purpose>/v1|<owner>|<key id>; the owner is the full credential reference."""
    return f"aegis/data/{purpose}/v1|{owner}|{key_id}".encode()


def seal(key: bytes, key_id: str, purpose: str, owner: str, value: bytes) -> tuple[bytes, bytes]:
    """Returns (nonce, ciphertext). A fresh random nonce per value; the nonce is never reused."""
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, value, associated_data(purpose, owner, key_id))
    return nonce, ciphertext


def open_sealed(
    key: bytes, key_id: str, purpose: str, owner: str, nonce: bytes, ciphertext: bytes
) -> bytes:
    """Opens one record. Any change of nonce, header, owner, purpose or ciphertext fails closed."""
    if len(nonce) != NONCE_BYTES:
        raise SealError("value-not-openable")
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, associated_data(purpose, owner, key_id))
    except InvalidTag:
        raise SealError("value-not-openable") from None
