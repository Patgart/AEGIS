"""DNS TXT lookup adapters for domain verification (reads only).

AEGIS never writes DNS and holds no DNS provider credentials. The resolver is chosen by
configuration (AEGIS_DNS_RESOLVER); there is no implicit fallback to the host resolver.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import Settings


class ResolverUnavailable(Exception):
    """The lookup failed or timed out; the caller answers 503 dns_unavailable."""


@dataclass(frozen=True)
class TxtAnswer:
    """TXT strings at a name; each record's character-strings already concatenated.

    An empty tuple means the lookup succeeded but found no TXT record (NXDOMAIN or
    NODATA), which is distinct from a resolver failure.
    """

    records: tuple[str, ...]


class TxtResolver(Protocol):
    def lookup_txt(self, name: str) -> TxtAnswer: ...


class UnconfiguredResolver:
    def lookup_txt(self, name: str) -> TxtAnswer:
        raise ResolverUnavailable("no DNS resolver is configured")


class FakeResolver:
    """Answers from a JSON file, re-read on every lookup (tests and local demos).

    Format: ``{"<fqdn>": ["txt value", ...] | "unavailable" | "slow"}``. Names are
    compared in lower case without a trailing dot. ``"slow"`` sleeps past the deadline.
    """

    def __init__(self, path: Path, deadline_seconds: float) -> None:
        self._path = path
        self._deadline = deadline_seconds

    def lookup_txt(self, name: str) -> TxtAnswer:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ResolverUnavailable("fake DNS records file unreadable") from None
        entry = data.get(name.lower().removesuffix("."), [])
        if entry == "unavailable":
            raise ResolverUnavailable("fake DNS failure")
        if entry == "slow":
            time.sleep(min(self._deadline, 0.05))
            raise ResolverUnavailable("fake DNS timeout")
        if not isinstance(entry, list) or not all(isinstance(v, str) for v in entry):
            raise ResolverUnavailable("fake DNS entry malformed")
        return TxtAnswer(tuple(entry))


class BoundedResolver:
    """Applies the attempt limit and overall deadline around another resolver."""

    def __init__(self, inner: TxtResolver, max_attempts: int, deadline_seconds: float) -> None:
        self._inner = inner
        self._attempts = max_attempts
        self._deadline = deadline_seconds

    def lookup_txt(self, name: str) -> TxtAnswer:
        started = time.monotonic()
        for _ in range(self._attempts):
            if time.monotonic() - started >= self._deadline:
                break
            try:
                return self._inner.lookup_txt(name)
            except ResolverUnavailable:
                continue
        raise ResolverUnavailable("DNS lookup failed within the deadline")


def resolver_for(settings: Settings) -> TxtResolver:
    inner: TxtResolver
    if settings.dns_resolver == "fake" and settings.dns_fake_records_file is not None:
        inner = FakeResolver(settings.dns_fake_records_file, settings.dns_deadline_seconds)
    else:
        inner = UnconfiguredResolver()
    return BoundedResolver(inner, settings.dns_max_attempts, settings.dns_deadline_seconds)
