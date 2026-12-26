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
_MIN_SECRET_LENGTH = 4
_LONG_WORDS = (
    "password", "passwd", "secret", "token", "apikey", "api_key", "api-key", "cookie",
    "session", "dsn", "csrf", "passphrase", "credential", "private_key", "private-key",
)  # fmt: skip
_SHORT_PARTS = frozenset({"otp", "pwd"})
_KEY = r"[A-Za-z0-9_.\-]{1,128}"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----"
    r".{0,20000}?-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----",
    re.DOTALL,
)
_PRIVATE_KEY_OPEN = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----.*", re.DOTALL)
_QUOTED_PAIR = re.compile(
    r"""\\?(?P<q>["'])(?P<k>[^"'\\\r\n]{1,128})\\?(?P=q)"""
    r"""(?P<sep>\s{0,4}:\s{0,4})\\?(?P<vq>["'])(?P<v>(?:\\.|[^"'\\\r\n]){0,512})\\?(?P=vq)"""
)
_LIST_PAIR = re.compile(
    r"""(?P<q>["']?)(?P<k>[A-Za-z0-9_.\-]{1,128})(?P=q)\s{0,4}:\s{0,4}\[[^\[\]\r\n]{0,512}\]"""
)
_URL_USERINFO = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]{0,31}://)[^/\s@]{1,256}@")
_AUTHORIZATION = re.compile(r"(?i)\bauthorization\s{0,4}:[^\r\n]{0,2048}")
_COOKIE = re.compile(r"(?i)\b(?:set-)?cookie\s{0,4}:[^\r\n]{0,4096}")
_KEY_VALUE = re.compile(
    rf"(?P<k>{_KEY})(?P<sep>\s{{0,4}}[=:]\s{{0,4}})(?P<q>[\"']?)(?P<v>[^\s,;&\"'\r\n]{{1,512}})"
)
_BEARER = re.compile(r"(?i)\bbearer\s{1,4}[A-Za-z0-9._~+/=-]{1,2048}")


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


def _list(match: re.Match[str]) -> str:
    if not is_secret_key(match.group("k")):
        return match.group(0)
    return f'{match.group("q")}{match.group("k")}{match.group("q")}: "{REDACTED}"'


def _key_value(match: re.Match[str]) -> str:
    key, value = match.group("k"), match.group("v")
    if value.lower() == "bearer" or not is_secret_key(key):
        return match.group(0)
    return f"{key}{match.group('sep')}{match.group('q')}{REDACTED}"


class Redactor:
    """Removes registered secret values and credential shapes from text."""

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
        text = _PRIVATE_KEY.sub("[redacted private key]", text)
        text = _PRIVATE_KEY_OPEN.sub("[redacted private key]", text)
        text = _QUOTED_PAIR.sub(_quoted, text)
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
