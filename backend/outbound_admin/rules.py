# SPDX-License-Identifier: AGPL-3.0-only
"""Which destination addresses may be authorised (DEC-032, DEC-093 D3). Pure functions."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from outbound.policy import EMBEDDED_PREFIXES, IPNetwork, network


class Verdict(StrEnum):
    PUBLIC = "public"  # needs no authorisation
    INTERNAL = "internal"  # private ranges: organisation scope, second factor, own audit event
    NEVER = "never"  # loopback, link-local, metadata, unspecified, multicast, AEGIS networks


_NEVER: tuple[IPNetwork, ...] = (
    network("127.0.0.0/8"),
    network("::1/128"),
    network("169.254.0.0/16"),
    network("fe80::/10"),
    network("169.254.169.254/32"),
    network("fd00:ec2::254/128"),
    network("0.0.0.0/8"),
    network("::/128"),
    network("224.0.0.0/4"),
    network("ff00::/8"),
)


_INTERNAL: tuple[IPNetwork, ...] = (
    network("100.64.0.0/10"),  # shared address space
    network("fc00::/7"),  # unique local
    network("fec0::/10"),  # deprecated site-local
)


def _within(candidate: IPNetwork, outer: IPNetwork) -> bool:
    return candidate.version == outer.version and candidate.subnet_of(outer)  # type: ignore[arg-type]


def classify_network(candidate: IPNetwork, aegis_networks: Iterable[IPNetwork]) -> Verdict:
    """Classifies an authorisation range. A range that overlaps any never-authorisable range
    (or any AEGIS network) is NEVER, even if it also covers private space."""
    if any(candidate.overlaps(net) for net in (*_NEVER, *aegis_networks)):
        return Verdict.NEVER
    # F-141: a range in an embedded IPv4 form is refused, whatever its inner address.
    if any(candidate.overlaps(form) for form in EMBEDDED_PREFIXES):
        return Verdict.NEVER
    if candidate.is_private or any(_within(candidate, net) for net in _INTERNAL):
        return Verdict.INTERNAL
    if candidate.is_global:
        return Verdict.PUBLIC
    # Reserved and special-purpose ranges (for example 192.88.99.0/24) are not authorisable.
    return Verdict.NEVER
