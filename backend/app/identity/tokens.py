"""Session and CSRF tokens.

The session token is 256 random bits sent only in an HttpOnly cookie; the database
stores its SHA-256 digest. The CSRF token is derived from the session token, so it
needs no storage, changes with every session, and cannot be computed by a page that
cannot read the cookie.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii", "ignore")).digest()


def csrf_token_for(session_token: str) -> str:
    digest = hashlib.sha256(b"aegis-csrf-v1:" + session_token.encode("ascii", "ignore")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def csrf_matches(session_token: str, presented: str | None) -> bool:
    if not presented:
        return False
    return hmac.compare_digest(csrf_token_for(session_token), presented)
