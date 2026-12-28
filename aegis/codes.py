"""One-time codes (TOTP, RFC 6238) and recovery codes for sign-in."""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

import segno

STEP = 30
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # without characters that look alike


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7FFFFFFF) % 10**6:06d}"


def match(secret: str, text: str, used: int, at: float | None = None) -> int:
    """The time step the code belongs to, or 0. A step up to the last used one is refused, so no code works twice."""
    current, text = int((at or time.time()) // STEP), "".join(text.split())
    found = 0
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(code(secret, step).encode(), text.encode()) and step > used:
            found = step
    return found


def qr(secret: str, name: str) -> str:
    """An inline SVG for the authenticator app."""
    uri = f"otpauth://totp/{quote('AEGIS:' + name)}?secret={secret}&issuer=AEGIS"
    return segno.make(uri, error="m").svg_inline(scale=5, light="#ffffff")


def new_recovery() -> list[str]:
    return ["-".join("".join(secrets.choice(ALPHABET) for _ in range(5)) for _ in range(3)) for _ in range(8)]


def digest(text: str) -> str:
    # The codes are random and long enough, so a plain hash is safe.
    return hashlib.sha256("".join(c for c in text.lower() if c.isalnum()).encode()).hexdigest()


def accept(store, user, text: str) -> bool:
    """Check a one-time or recovery code and use it up."""
    if not user["totp"]:
        return False
    step = match(store.decrypt(user["totp"])["secret"], text, user["totp_used"])
    with store.db() as db:
        if step:
            return bool(db.execute("UPDATE users SET totp_used=? WHERE id=? AND totp_used<?", (step, user["id"], step)).rowcount)
        left = json.loads(user["recovery"] or "[]")
        if digest(text) not in left:
            return False
        left.remove(digest(text))
        return bool(db.execute("UPDATE users SET recovery=? WHERE id=? AND recovery=?",
                               (json.dumps(left), user["id"], user["recovery"])).rowcount)
