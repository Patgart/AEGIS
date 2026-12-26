# SPDX-License-Identifier: AGPL-3.0-only
"""INT-001 connector contract, proposal v0.1 (WP-007 outcome 2). Not approved.

A connector is a versioned module that a source plugs into. It has seven operations:

- ``validate``: pure check of non-secret settings. No network, no secret resolution.
- ``test_connection``: one attempt to reach the source; returns a closed result.
- ``capabilities``: the optional operations the connector implements.
- ``discover``: the resources a source offers, with stable identifiers (optional capability).
- ``collect``: one page of raw records for a resource, with an opaque cursor.
- ``normalise``: maps one raw record to the common ``Record`` shape. Pure and idempotent.
- ``health``: the NFR-019 status, keeping the time of the last success.

Credentials are not part of this contract: they are referenced by WP-006 and resolved by the
host, never passed in settings or returned in a result. Every outbound call goes through
the central client (``outbound.client.fetch``) under its policy; a connector receives a
``Fetcher`` and never opens a socket itself.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import ClassVar, Final, Literal, Protocol

from outbound.health import HealthStatus

CONTRACT_VERSION: Final = "INT-001/0.1"
Capability = Literal["discovery"]
KNOWN_CAPABILITIES: Final[frozenset[str]] = frozenset({"discovery"})
Settings = Mapping[str, str]
Fetcher = Callable[[str], bytes]  # the host's policy-checked GET; raises on refusal


@dataclass(frozen=True)
class Validation:
    ok: bool
    problems: tuple[str, ...] = ()  # closed, human-readable reasons; never echo a value


@dataclass(frozen=True)
class ConnectionResult:
    ok: bool
    reason: str = ""  # closed token, e.g. "unavailable:timeout"


@dataclass(frozen=True)
class Resource:
    resource_id: str
    label: str


@dataclass(frozen=True)
class Batch:
    records: tuple[Mapping[str, object], ...]
    next_cursor: str | None


@dataclass(frozen=True)
class Record:
    source_id: str
    fields: Mapping[str, str] = field(default_factory=dict)


class Connector(Protocol):
    contract_version: ClassVar[str]

    def capabilities(self) -> frozenset[str]: ...

    def validate(self, settings: Settings) -> Validation: ...

    def test_connection(self, settings: Settings) -> ConnectionResult: ...

    def discover(self, settings: Settings) -> tuple[Resource, ...]: ...

    def collect(self, settings: Settings, resource_id: str, cursor: str | None) -> Batch: ...

    def normalise(self, raw: Mapping[str, object]) -> Record: ...

    def health(self) -> HealthStatus: ...
