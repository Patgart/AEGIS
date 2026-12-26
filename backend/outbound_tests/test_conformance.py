# SPDX-License-Identifier: AGPL-3.0-only
"""INT-001 conformance: the synthetic connector passes; broken variants must fail."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from outbound.client import OutboundError
from outbound.conformance import Harness, check_connector
from outbound.contract import Record, Settings
from outbound.health import HealthStatus
from outbound.synthetic import RESOURCE_ID, SyntheticFeedConnector
from outbound_tests.fixtures import CANARY

VALID: Mapping[str, str] = {"base_url": "https://feed.test"}
INVALID: Mapping[str, str] = {"base_url": f"http://feed.test/{CANARY}"}


@dataclass
class Upstream:
    available: bool = True
    calls: list[str] = field(default_factory=list)

    def fetch(self, url: str) -> bytes:
        self.calls.append(url)
        if not self.available:
            raise OutboundError("unavailable:connect", "https://feed.test:443")
        if "page=" in url:
            return json.dumps({"records": [{"id": "a3", "name": "z"}], "next": None}).encode()
        return json.dumps(
            {"records": [{"id": "a1", "name": "x"}, {"id": "a2", "name": "y"}], "next": "2"}
        ).encode()


def harness(upstream: Upstream, connector: SyntheticFeedConnector | None = None) -> Harness:
    now = [1_000.0]

    def tick() -> float:
        now[0] += 1
        return now[0]

    conn = connector or SyntheticFeedConnector(upstream.fetch, tick)
    return Harness(
        connector=conn,
        valid=VALID,
        invalid=INVALID,
        fetch_count=lambda: len(upstream.calls),
        set_upstream_available=lambda ok: setattr(upstream, "available", ok),
        canary=CANARY,
        resource_id=RESOURCE_ID,
        observe_health=lambda s: conn.observe_health(s),
    )


def test_synthetic_connector_conforms() -> None:
    assert check_connector(harness(Upstream())) == []


def test_mutant_validate_that_fetches_is_caught() -> None:
    class Eager(SyntheticFeedConnector):
        def validate(self, settings: Settings):  # type: ignore[no-untyped-def]
            self._fetch(self._url(settings, None))  # network inside validate: forbidden
            return super().validate(settings)

    upstream = Upstream()
    failed = check_connector(harness(upstream, Eager(upstream.fetch, lambda: 0.0)))
    assert "C3 validate no network" in failed


def test_mutant_non_idempotent_normalise_is_caught() -> None:
    class Counting(SyntheticFeedConnector):
        _n = 0

        def normalise(self, raw: Mapping[str, object]) -> Record:
            Counting._n += 1
            return Record(source_id=f"{raw['id']}-{Counting._n}")

    upstream = Upstream()
    failed = check_connector(harness(upstream, Counting(upstream.fetch, lambda: 0.0)))
    assert "C7 normalise idempotent" in failed


def test_mutant_health_that_forgets_the_last_success_is_caught() -> None:
    class Forgetful(SyntheticFeedConnector):
        def observe_health(self, settings: Settings) -> HealthStatus:
            status = super().observe_health(settings)
            self._health = HealthStatus(status.status, status.reason, None)
            return self._health

    upstream = Upstream()
    failed = check_connector(harness(upstream, Forgetful(upstream.fetch, lambda: 0.0)))
    assert "C8 unavailable keeps last success" in failed
