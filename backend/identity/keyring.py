# SPDX-License-Identifier: AGPL-3.0-only
"""Identity key ring and secret protection (ADR-034 r3 D4, K1) for increment I2.

K1 is ``cryptography`` 51.0.1 (approved by the human owner, DR-19, COORD-20261221-PO-002). In
I2 it was installed only in a separate, hash-locked test environment (COORD-20261221-PO-004).
COORD-20261222-PO-014 adds it to the product lock and image runtime, with the bundled OpenSSL
recorded explicitly (C-15i, /app/k1.cdx.json, deploy/release/k1-inventory.py); the identity
apps themselves are still not installed in the image. The key ring's host handling (creation,
backup, rotation) remains I3/O1.

Key ring: a directory (``AEGIS_IDENTITY_KEYRING_DIR``) with one 32-byte file per key, named
``<key id>.key`` where the key ID is the first 16 hex digits of the key's SHA-256, mode 0600 and
not readable by group or others. The active key is the only key, or the one named by the file
``active`` when several keys exist (rotation, I3). Any deviation refuses the whole ring: there
is no partial or fallback use.

- ``seal``/``open_sealed``: AES-256-GCM with a 96-bit random nonce. The associated data binds
  purpose, owner (account or setup context) and key ID, so a sealed value moved to another
  account or purpose, a tampered value or a wrong key fails.
- ``recovery_digest``: HMAC-SHA-256 under an HKDF-SHA-256 subkey
  (``info = aegis/identity/recovery-code/v1``), so a database dump alone allows no offline guess.

Every failure raises ``KeyRingUnavailableError`` (answered 503 ``identity-unavailable``,
fail closed, no password-only fallback). Its message names the condition, never key material.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

KEY_BYTES = 32
NONCE_BYTES = 12
SEALED_VERSION = "v1"
RECOVERY_INFO = b"aegis/identity/recovery-code/v1"
SETTING = "AEGIS_IDENTITY_KEYRING_DIR"


class KeyRingUnavailableError(Exception):
    """The key ring is missing, unreadable or invalid, or a sealed value does not open."""


def key_id_of(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:16]


@dataclass(frozen=True)
class KeyRing:
    keys: dict[str, bytes]
    active_id: str

    @property
    def active(self) -> bytes:
        return self.keys[self.active_id]


def _private(path: Path) -> bool:
    return not stat.S_IMODE(path.stat().st_mode) & 0o077


def load(directory: str | os.PathLike[str] | None = None) -> KeyRing:
    """Read and validate the whole key ring; refuse it on any deviation."""
    configured = directory if directory is not None else getattr(settings, SETTING, None)
    if not configured:
        raise KeyRingUnavailableError("no key ring configured")
    ring = Path(configured)
    try:
        if not ring.is_dir():
            raise KeyRingUnavailableError("key ring directory missing")
        if not _private(ring):
            raise KeyRingUnavailableError("key ring directory is accessible to others")
        keys: dict[str, bytes] = {}
        for path in sorted(ring.glob("*.key")):
            if not _private(path):
                raise KeyRingUnavailableError("key file is readable by others")
            key = path.read_bytes()
            if len(key) != KEY_BYTES or key_id_of(key) != path.stem:
                raise KeyRingUnavailableError("key file is not a valid key")
            keys[path.stem] = key
        if not keys:
            raise KeyRingUnavailableError("key ring has no key")
        marker = ring / "active"
        if marker.exists():
            try:
                active_id = marker.read_bytes().decode("ascii").strip()
            except UnicodeDecodeError:
                # F-051: a malformed marker is an unavailable ring like any other deviation;
                # the message never carries the marker's bytes.
                raise KeyRingUnavailableError("active key marker is not ASCII") from None
        elif len(keys) == 1:
            active_id = next(iter(keys))
        else:
            raise KeyRingUnavailableError("several keys and no active key named")
        if active_id not in keys:
            raise KeyRingUnavailableError("active key not in the key ring")
    except OSError as exc:
        raise KeyRingUnavailableError(f"key ring unreadable ({type(exc).__name__})") from None
    return KeyRing(keys, active_id)


def _aad(purpose: str, owner: str, key_id: str) -> bytes:
    return f"aegis/identity/{purpose}/v1|{owner}|{key_id}".encode("ascii")


def seal(ring: KeyRing, purpose: str, owner: str, plaintext: bytes) -> tuple[str, str]:
    """Return ``(key id, sealed text)`` under the active key."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(ring.active).encrypt(nonce, plaintext, _aad(purpose, owner, ring.active_id))
    text = ":".join(
        (
            SEALED_VERSION,
            ring.active_id,
            base64.b64encode(nonce).decode(),
            base64.b64encode(sealed).decode(),
        )
    )
    return ring.active_id, text


def open_sealed(ring: KeyRing, purpose: str, owner: str, text: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        version, key_id, nonce, sealed = text.split(":")
        if version != SEALED_VERSION or key_id not in ring.keys:
            raise KeyRingUnavailableError("sealed value needs a key that is not in the key ring")
        return bytes(
            AESGCM(ring.keys[key_id]).decrypt(
                base64.b64decode(nonce, validate=True),
                base64.b64decode(sealed, validate=True),
                _aad(purpose, owner, key_id),
            )
        )
    except (InvalidTag, ValueError) as exc:
        raise KeyRingUnavailableError(
            f"sealed value does not open ({type(exc).__name__})"
        ) from None


def _recovery_subkey(key: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return bytes(
        HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=RECOVERY_INFO).derive(key)
    )


def recovery_digest(ring: KeyRing, key_id: str, account_id: str, code: str) -> str:
    """Keyed digest of a normalised recovery code, bound to the account."""
    if key_id not in ring.keys:
        raise KeyRingUnavailableError("recovery codes need a key that is not in the key ring")
    message = f"{account_id}|{code}".encode("ascii")
    return hmac.new(_recovery_subkey(ring.keys[key_id]), message, hashlib.sha256).hexdigest()
