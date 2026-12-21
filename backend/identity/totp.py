# SPDX-License-Identifier: AGPL-3.0-only
"""TOTP (RFC 6238 over RFC 4226 HOTP) and recovery codes with the standard library (ADR-034
r3 D4, DR-9; P-3 reference probe).

- TOTP: SHA-1, 6 digits, 30 s step, the current step and one step either side. Every candidate
  is compared in constant time, and a step at or below the last accepted step is refused
  (replay rule; the caller holds the device row lock).
- Secrets: 20 random bytes (160 bits), shown as unpadded base32 and in an ``otpauth://`` URI.
- Recovery codes: 10 codes of 16 base32 characters (80 bits), shown once in groups of four.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime
from urllib.parse import quote

STEP_SECONDS = 30
DIGITS = 6
SKEW_STEPS = 1
SECRET_BYTES = 20
ISSUER = "AEGIS"
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_CHARS = 16
_BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def hotp(key: bytes, counter: int, digits: int = DIGITS, algorithm: str = "sha1") -> str:
    mac = hmac.new(key, struct.pack(">Q", counter), getattr(hashlib, algorithm)).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**digits
    return f"{code:0{digits}d}"


def step_of(moment: datetime) -> int:
    return int(moment.timestamp()) // STEP_SECONDS


def totp(key: bytes, moment: datetime, digits: int = DIGITS, algorithm: str = "sha1") -> str:
    return hotp(key, step_of(moment), digits, algorithm)


def matching_step(key: bytes, code: str, moment: datetime, last_step: int | None) -> int | None:
    """The accepted step for ``code`` at ``moment``, or None.

    All three candidates are compared whatever the outcome, so the timing does not reveal
    which one matched; a step at or below ``last_step`` never matches (replay).
    """
    if len(code) != DIGITS or not code.isascii() or not code.isdigit():
        return None
    now = step_of(moment)
    accepted = None
    for step in range(now - SKEW_STEPS, now + SKEW_STEPS + 1):
        matches = hmac.compare_digest(hotp(key, step), code)
        if matches and (last_step is None or step > last_step) and accepted is None:
            accepted = step
    return accepted


def new_secret() -> bytes:
    return secrets.token_bytes(SECRET_BYTES)


def secret_text(key: bytes) -> str:
    return base64.b32encode(key).decode("ascii").rstrip("=")


def provisioning_uri(key: bytes, label: str) -> str:
    name = quote(f"{ISSUER}:{label}", safe=":")
    return (
        f"otpauth://totp/{name}?secret={secret_text(key)}&issuer={ISSUER}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


def new_recovery_codes() -> list[str]:
    codes: set[str] = set()
    while len(codes) < RECOVERY_CODE_COUNT:
        codes.add("".join(secrets.choice(_BASE32) for _ in range(RECOVERY_CODE_CHARS)))
    return [format_recovery_code(c) for c in sorted(codes)]


def format_recovery_code(code: str) -> str:
    return "-".join(code[i : i + 4] for i in range(0, len(code), 4))


def normalise_recovery_code(raw: str) -> str | None:
    """Upper case without separators; None unless exactly 16 base32 characters remain."""
    code = raw.replace("-", "").replace(" ", "").upper()
    if len(code) != RECOVERY_CODE_CHARS or any(c not in _BASE32 for c in code):
        return None
    return code
