# SPDX-License-Identifier: AGPL-3.0-only
"""Redaction for logs, metrics text and diagnostic bundles (SEC-003, ADM-014, T-1, F-123, F-132).

Registered values are removed exactly. Pattern rules cover credential shapes: JSON and quoted
pairs (including escaped quotes), lists under a secret key, key=value and key: value pairs,
URL user information, Authorization and Cookie header lines, Bearer tokens and PEM private key
blocks (also when truncated). Every pattern uses bounded quantifiers and no overlapping
wildcards, so the cost grows linearly with the input (F-132). Patterns are a second line of
defence: callers register the secrets they hold and diagnostics are built from an allowlist.
"""

from __future__ import annotations

import logging
import re
import traceback
from collections.abc import Iterable

REDACTED = "[redacted]"
MAX_TEXT = 8192  # F-132: text past this length is dropped before any pattern runs
TRUNCATED = "[truncated]"
_MIN_SECRET_LENGTH = 4
_LONG_WORDS = (
    "password", "passwd", "secret", "token", "apikey", "api_key", "api-key", "cookie",
    "session", "dsn", "csrf", "passphrase", "credential", "private_key", "private-key",
    "authorization", "totp", "otpcode", "otp_code", "recovery", "mfa",
)  # fmt: skip
_SHORT_PARTS = frozenset({"otp", "pwd"})
_KEY = r"[A-Za-z0-9_.\-]{1,128}"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----"
    r".*?-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----",
    re.DOTALL,
)
_PRIVATE_KEY_OPEN = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----.*", re.DOTALL)
_QUOTED_PAIR = re.compile(
    r"""\\?(?P<q>["'])(?P<k>[^"'\\\r\n]{1,128})\\?(?P=q)"""
    r"""(?P<sep>\s*:\s*)\\?(?P<vq>["'])(?P<v>(?:\\.|[^"'\\\r\n])*)\\?(?P=vq)"""
)
_TUPLE_PAIR = re.compile(
    r"""(?P<q>["'])(?P<k>[^"'\\\r\n]{1,128})(?P=q)(?P<sep>\s*,\s*)"""
    r"""(?P<vq>["'])(?P<v>(?:\\.|[^"'\\\r\n])*)(?P=vq)"""
)
_LIST_PAIR = re.compile(
    r"""(?P<q>["']?)(?P<k>[A-Za-z0-9_.\-]{1,128})(?P=q)\s*:\s*\[[^\[\]\r\n]*\]"""
)
_URL_USERINFO = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]{0,31}://)[^\s@]+@")
_AUTHORIZATION = re.compile(r"(?i)\bauthorization\s*:[^\r\n]*")
_COOKIE = re.compile(r"(?i)\b(?:set-)?cookie\s*:[^\r\n]*")
_KEY_VALUE = re.compile(
    rf"(?P<k>{_KEY})(?P<sep>\s*[=:]\s*)"
    rf"(?:(?P<q>[\"'])(?P<qv>[^\"'\r\n]*)(?P=q)|(?P<v>[^\s,;&\"'\r\n]+))"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")


def is_secret_key(key: str) -> bool:
    """True for names that hold credentials. Matching is on whole words and substrings only."""
    lowered = key.lower()
    if any(word in lowered for word in _LONG_WORDS):
        return True
    return bool(_SHORT_PARTS & set(re.split(r"[_.\-]", lowered)))


def _quoted(match: re.Match[str]) -> str:
    if not is_secret_key(match.group("k")):
        return match.group(0)
    return f"{match.group('q')}{match.group('k')}{match.group('q')}{match.group('sep')}" \
        f"{match.group('vq')}{REDACTED}{match.group('vq')}"  # fmt: skip


def _tuple(match: re.Match[str]) -> str:
    if not is_secret_key(match.group("k")):
        return match.group(0)
    return f"{match.group('q')}{match.group('k')}{match.group('q')}{match.group('sep')}" \
        f"{match.group('vq')}{REDACTED}{match.group('vq')}"  # fmt: skip


def _list(match: re.Match[str]) -> str:
    if not is_secret_key(match.group("k")):
        return match.group(0)
    return f'{match.group("q")}{match.group("k")}{match.group("q")}: "{REDACTED}"'


def _key_value(match: re.Match[str]) -> str:
    key, sep = match.group("k"), match.group("sep")
    if not is_secret_key(key):
        return match.group(0)
    if match.group("qv") is not None:
        quote = match.group("q")
        return f"{key}{sep}{quote}{REDACTED}{quote}"
    if (match.group("v") or "").lower() == "bearer":
        return match.group(0)
    return f"{key}{sep}{REDACTED}"


class Redactor:
    """Removes registered secret values and credential shapes from text.

    Callers register the secrets they hold and log only allowlisted fields. The patterns are a
    second line of defence and do not promise to find every shape of credential.
    """

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets: tuple[str, ...] = ()
        for secret in secrets:
            self.register(secret)

    def register(self, secret: str) -> None:
        if len(secret) >= _MIN_SECRET_LENGTH and secret not in self._secrets:
            self._secrets = tuple(sorted({*self._secrets, secret}, key=len, reverse=True))

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + TRUNCATED
        text = _PRIVATE_KEY.sub("[redacted private key]", text)
        text = _PRIVATE_KEY_OPEN.sub("[redacted private key]", text)
        text = _QUOTED_PAIR.sub(_quoted, text)
        text = _TUPLE_PAIR.sub(_tuple, text)
        text = _LIST_PAIR.sub(_list, text)
        text = _URL_USERINFO.sub(lambda m: f"{m.group('scheme')}{REDACTED}@", text)
        text = _AUTHORIZATION.sub(f"Authorization: {REDACTED}", text)
        text = _COOKIE.sub(f"Cookie: {REDACTED}", text)
        text = _KEY_VALUE.sub(_key_value, text)
        return _BEARER.sub(f"Bearer {REDACTED}", text)


_STANDARD_ATTRS = frozenset(
    set(vars(logging.LogRecord("n", logging.INFO, "p", 0, "m", (), None))) | {"message", "asctime"}
)


class RedactingFilter(logging.Filter):
    """Rewrites every record through a Redactor, including tracebacks, stack text and extras."""

    def __init__(self, redactor: Redactor) -> None:
        super().__init__()
        self._redact = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        parts = [record.getMessage()]
        if record.exc_info:
            parts.append("".join(traceback.format_exception(*record.exc_info)))
        if record.stack_info:
            parts.append(record.stack_info)
        record.msg = self._redact("\n".join(parts))
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        for key in list(vars(record)):
            if key not in _STANDARD_ATTRS and key != "msg":
                setattr(record, key, self._redact(str(getattr(record, key))))
        return True
