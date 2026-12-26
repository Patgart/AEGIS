# SPDX-License-Identifier: AGPL-3.0-only
"""Redaction for logs, metrics text and diagnostic bundles (SEC-003, ADM-014, T-1, F-123).

Registered values are removed exactly. The pattern rules cover common credential shapes: JSON and
quoted key/value pairs, URL user information, Authorization and Cookie headers (whole value),
key=value pairs with credential-like names, Bearer tokens and PEM private key blocks. Patterns are
a second line of defence: the primary control is that callers register the secrets they hold and
that diagnostics are built from an allowlist.
"""

from __future__ import annotations

import logging
import re
import traceback
from collections.abc import Iterable

REDACTED = "[redacted]"
_MIN_SECRET_LENGTH = 4
_KEY_WORDS = r"(?:password|passwd|pwd|secret|token|api[_-]?key|cookie|session|dsn|csrf[\w-]*)"

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.DOTALL
)
_QUOTED_PAIR = re.compile(
    r"""(?P<q>["'])(?P<k>[^"'\r\n]*""" + _KEY_WORDS + r"""[^"'\r\n]*)(?P=q)(?P<sep>\s*:\s*)"""
    r"""(?P<vq>["'])(?P<v>[^"'\r\n]*)(?P=vq)""",
    re.IGNORECASE,
)
_URL_USERINFO = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s@]+@")
_AUTHORIZATION = re.compile(r"(?i)\bauthorization\s*:\s*[^\r\n]+")
_COOKIE = re.compile(r"(?i)\b(?:set-)?cookie\s*:\s*[^\r\n]+")
_KEY_VALUE = re.compile(
    r"(?i)\b([\w.-]*" + _KEY_WORDS + r"[\w.-]*)(\s*[=:]\s*)(?!bearer\b)([^\s,;&\"']+)"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")


class Redactor:
    """Removes registered secret values and common credential shapes from text."""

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
        text = _QUOTED_PAIR.sub(
            lambda m: (
                f"{m.group('q')}{m.group('k')}{m.group('q')}{m.group('sep')}"
                f"{m.group('vq')}{REDACTED}{m.group('vq')}"
            ),
            text,
        )
        text = _URL_USERINFO.sub(lambda m: f"{m.group('scheme')}{REDACTED}@", text)
        text = _AUTHORIZATION.sub(f"Authorization: {REDACTED}", text)
        text = _COOKIE.sub(f"Cookie: {REDACTED}", text)
        text = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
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
