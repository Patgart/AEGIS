# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable K1 evidence probe (COORD-20261220-PO-009, DR-2): key lifecycle for TOTP secrets
with AES-256-GCM from ``cryptography``, run inside the product base image on amd64 and arm64.

Not product code and not an adoption of the dependency. Synthetic keys and secrets only; the
key ring lives in a temporary directory that is removed at the end.

Checks:
- packaging: installed version, wheel tags, bundled OpenSSL, licence metadata;
- key file: 32 random bytes, mode 0600, key ID = first 16 hex of SHA-256 over the key;
- seal/open: AES-256-GCM, 96-bit random nonce, associated data binds purpose, account and key
  ID, so a ciphertext copied to another account, a tampered ciphertext or a wrong key fails;
- recovery-code digests: HMAC-SHA-256 under an HKDF subkey (database dump alone insufficient);
- rotation: add a key, rewrap every secret to it, retire the old key; all secrets still open;
- backup/restore: rows plus key ring open; rows without the key ring fail closed.

Usage: python3 -I k1_probe.py
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.metadata as md
import os
import secrets
import stat
import sys
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.backends.openssl.backend import backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PURPOSE = b"aegis/identity/totp/v1"

fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}")


def kid_of(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:16]


def write_key(ring: Path) -> str:
    key = os.urandom(32)
    kid = kid_of(key)
    path = ring / f"{kid}.key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    return kid


def load_ring(ring: Path) -> dict[str, bytes]:
    keys = {}
    for p in sorted(ring.glob("*.key")):
        if stat.S_IMODE(p.stat().st_mode) & 0o077:
            raise PermissionError(f"{p.name} is readable by others")
        key = p.read_bytes()
        if len(key) != 32 or kid_of(key) != p.stem:
            raise ValueError(f"{p.name} is not a valid key")
        keys[p.stem] = key
    return keys


def seal(keys: dict[str, bytes], kid: str, account: str, plaintext: bytes) -> str:
    nonce = os.urandom(12)
    aad = PURPOSE + b"|" + account.encode() + b"|" + kid.encode()
    ct = AESGCM(keys[kid]).encrypt(nonce, plaintext, aad)
    return f"v1:{kid}:{base64.b64encode(nonce).decode()}:{base64.b64encode(ct).decode()}"


def open_(keys: dict[str, bytes], account: str, sealed: str) -> bytes:
    version, kid, nonce_b64, ct_b64 = sealed.split(":")
    if version != "v1" or kid not in keys:
        raise KeyError("unknown key")  # fail closed
    aad = PURPOSE + b"|" + account.encode() + b"|" + kid.encode()
    return AESGCM(keys[kid]).decrypt(base64.b64decode(nonce_b64), base64.b64decode(ct_b64), aad)


def fails_closed(fn) -> bool:
    try:
        fn()
    except (InvalidTag, KeyError, ValueError):
        return True
    return False


def main() -> int:
    dist = md.distribution("cryptography")
    wheel = dist.read_text("WHEEL") or ""
    tags = [line.split(": ", 1)[1] for line in wheel.splitlines() if line.startswith("Tag: ")]
    lic = dist.metadata.get("License-Expression") or dist.metadata.get("License") or "?"
    print(f"cryptography {dist.version}; wheel tags {tags}; licence {lic}")
    print(f"bundled {backend.openssl_version_text()}; python {sys.version.split()[0]}; platform {os.uname().machine}")
    check("installed from a binary wheel (no local build)", bool(tags) and "none-any" not in tags[0])

    with tempfile.TemporaryDirectory() as tmp:
        ring = Path(tmp) / "ring"
        ring.mkdir(mode=0o700)
        k1 = write_key(ring)
        keys = load_ring(ring)
        check("key file mode 0600", stat.S_IMODE((ring / f"{k1}.key").stat().st_mode) == 0o600)

        accounts = [f"acct-{i}" for i in range(3)]
        totp = {a: secrets.token_bytes(20) for a in accounts}
        rows = {a: seal(keys, k1, a, totp[a]) for a in accounts}
        check("seal/open round trip", all(open_(keys, a, rows[a]) == totp[a] for a in accounts))
        check("nonces unique", len({r.split(":")[2] for r in rows.values()}) == len(rows))
        check("ciphertext moved to another account fails", fails_closed(lambda: open_(keys, "acct-1", rows["acct-0"])))
        v, kid, n, ct = rows["acct-0"].split(":")
        flipped = bytearray(base64.b64decode(ct))
        flipped[0] ^= 1
        tampered = f"{v}:{kid}:{n}:{base64.b64encode(bytes(flipped)).decode()}"
        check("tampered ciphertext fails", fails_closed(lambda: open_(keys, "acct-0", tampered)))
        other = {k1: os.urandom(32)}
        check("wrong key with same ID fails", fails_closed(lambda: open_(other, "acct-0", rows["acct-0"])))
        (ring / "bad.key").write_bytes(b"short")
        (ring / "bad.key").chmod(0o600)
        check("malformed key file refused", fails_closed(lambda: load_ring(ring)))
        (ring / "bad.key").unlink()
        (ring / f"{k1}.key").chmod(0o644)
        try:
            load_ring(ring)
            check("group/world-readable key refused", False)
        except PermissionError:
            check("group/world-readable key refused", True)
        (ring / f"{k1}.key").chmod(0o600)

        sub = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"aegis/identity/recovery-code/v1").derive(
            keys[k1]
        )
        code = "ABCD-EFGH-JKLM"  # synthetic
        digest = hmac.new(sub, code.encode(), "sha256").hexdigest()
        check(
            "recovery-code digest keyed (differs from plain SHA-256)",
            digest != hashlib.sha256(code.encode()).hexdigest() and len(digest) == 64,
        )

        backup_rows = dict(rows)
        backup_ring = {k: v for k, v in keys.items()}

        k2 = write_key(ring)
        keys = load_ring(ring)
        rows = {a: seal(keys, k2, a, open_(keys, a, rows[a])) for a in accounts}  # rewrap
        (ring / f"{k1}.key").unlink()  # retire the old key
        keys = load_ring(ring)
        check(
            "rotation: rewrapped to new key, old key retired",
            set(keys) == {k2} and all(open_(keys, a, rows[a]) == totp[a] for a in accounts),
        )
        check(
            "rotation: pre-rotation backup needs the retired key",
            fails_closed(lambda: open_(keys, "acct-0", backup_rows["acct-0"])),
        )
        check(
            "restore: backup rows with the backed-up key ring",
            all(open_(backup_ring, a, backup_rows[a]) == totp[a] for a in accounts),
        )
        check("restore without key ring fails closed", fails_closed(lambda: open_({}, "acct-0", backup_rows["acct-0"])))

    print("k1 probe:", "PASS" if fails == 0 else f"FAIL ({fails})")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
