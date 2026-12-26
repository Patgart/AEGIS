# SPDX-License-Identifier: AGPL-3.0-only
"""A synthetic INT-001 connector for the conformance suite. No real provider, no secret."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import ClassVar

from outbound.client import OutboundError
from outbound.contract import (
    CONTRACT_VERSION,
    KNOWN_CAPABILITIES,
    Batch,
    ConnectionResult,
    Fetcher,
    Record,
    Resource,
    Settings,
    Validation,
)
from outbound.health import HealthStatus, observe

FEED_PATH = "/v1/records"
PAGE_SIZE = 2
RESOURCE_ID = "demo-feed"


class SyntheticFeedConnector:
    """Reads a synthetic JSON feed through the host's fetcher. Settings: ``base_url`` only."""

    contract_version: ClassVar[str] = CONTRACT_VERSION

    def __init__(self, fetch: Fetcher, now: Callable[[], float]) -> None:
        self._fetch = fetch
        self._now = now
        self._health = HealthStatus()

    def capabilities(self) -> frozenset[str]:
        return KNOWN_CAPABILITIES

    def validate(self, settings: Settings) -> Validation:
        problems: list[str] = []
        base = settings.get("base_url", "")
        if not base:
            problems.append("base_url is required")
        elif not base.startswith("https://") or "@" in base.split("//", 1)[1]:
            problems.append("base_url must be https without user information")
        unknown = sorted(set(settings) - {"base_url"})
        if unknown:
            problems.append("unknown setting names are not accepted")
        return Validation(ok=not problems, problems=tuple(problems))

    def _url(self, settings: Settings, cursor: str | None) -> str:
        query = f"?page={cursor}" if cursor else ""
        return f"{settings['base_url'].rstrip('/')}{FEED_PATH}{query}"

    def test_connection(self, settings: Settings) -> ConnectionResult:
        try:
            self._fetch(self._url(settings, None))
        except OutboundError as exc:
            return ConnectionResult(ok=False, reason=exc.rule)
        return ConnectionResult(ok=True)

    def discover(self, settings: Settings) -> tuple[Resource, ...]:
        return (Resource(RESOURCE_ID, "Synthetic demo feed"),)

    def collect(self, settings: Settings, resource_id: str, cursor: str | None) -> Batch:
        if resource_id != RESOURCE_ID:
            raise KeyError("unknown resource")
        payload = json.loads(self._fetch(self._url(settings, cursor)))
        records = tuple(payload["records"])
        return Batch(records=records, next_cursor=payload.get("next"))

    def normalise(self, raw: Mapping[str, object]) -> Record:
        return Record(
            source_id=str(raw["id"]),
            fields={str(k): str(v) for k, v in sorted(raw.items()) if k != "id"},
        )

    def health(self) -> HealthStatus:
        return self._health

    def observe_health(self, settings: Settings) -> HealthStatus:
        """One availability attempt (a test connection) that updates the NFR-019 status."""
        self._health = observe(
            self._health, lambda: self._fetch(self._url(settings, None)), self._now
        )
        return self._health
