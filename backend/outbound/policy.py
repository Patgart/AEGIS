# SPDX-License-Identifier: AGPL-3.0-only
"""Destination policy for outbound HTTPS (WP-007, DEC-032 P1, P2, P3, P6).

The policy is data. It decides, before any resolution, whether a host name and port may be
dialled, and after resolution, whether each answer is an address that may be used.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from typing import Final

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_SHARED: Final = ipaddress.ip_network("100.64.0.0/10")
_NAT64: Final = ipaddress.ip_network("64:ff9b::/96")
_V4_COMPATIBLE: Final = ipaddress.ip_network("::/96")
_METADATA: Final = frozenset(
    {ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254")}
)
# Special-purpose ranges treated as not public (F-116): 6to4 relay anycast, ORCHIDv2.
_SPECIAL: Final = (
    ipaddress.ip_network("192.88.99.0/24"),
    ipaddress.ip_network("2001:20::/28"),
)
# Address forms that carry an IPv4 address (PO-030 F-141). A range in these forms is refused
# as an authorisation; an address in them is judged by the inner IPv4 address.
EMBEDDED_PREFIXES: Final = (
    ipaddress.ip_network("::ffff:0:0/96"),  # IPv4-mapped
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64 well-known prefix
    ipaddress.ip_network("64:ff9b:1::/48"),  # NAT64 local-use prefix
    ipaddress.ip_network("::/96"),  # IPv4-compatible (deprecated)
    ipaddress.ip_network("2002::/16"),  # 6to4
    ipaddress.ip_network("2001::/32"),  # Teredo
)
_UNSPECIFIED_AND_LOOPBACK: Final = ipaddress.ip_network("::/127")
DEFAULT_MAX_REDIRECTS: Final = 5
DEFAULT_MAX_BODY: Final = 1 << 20


def parse_address(text: str) -> IPAddress:
    """Parse an address literal; a zone identifier is never part of the policy decision."""
    return ipaddress.ip_address(text.split("%", 1)[0])


def embedded_ipv4(addr: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address carried by a mapped, translated, 6to4 or Teredo IPv6 address."""
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    if addr.sixtofour is not None:
        return addr.sixtofour
    if addr.teredo is not None:
        return addr.teredo[1]
    if addr in _NAT64 or (addr in _V4_COMPATIBLE and int(addr) > 1):
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    return None


def _in_embedded_form(net: IPNetwork) -> bool:
    """True when a range reaches into an embedded IPv4 form. The IPv6 unspecified and loopback
    addresses (::/127) sit inside ::/96 but are not embedded forms, so they are not refused."""
    if net.version == 6 and net.subnet_of(_UNSPECIFIED_AND_LOOPBACK):  # type: ignore[arg-type]
        return False
    return any(net.overlaps(form) for form in EMBEDDED_PREFIXES)


def forbidden(address: IPAddress) -> bool:
    """True for every address class P3 refuses unless it is explicitly authorised."""
    if address in _METADATA or any(address in net for net in _SPECIAL):
        return True
    if isinstance(address, ipaddress.IPv6Address):
        inner = embedded_ipv4(address)
        if inner is not None and forbidden(inner):
            return True
        if address.is_site_local:
            return True
    elif address in _SHARED:
        return True
    return bool(
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or not address.is_global
    )


@dataclass(frozen=True)
class Proxy:
    """An explicitly configured CONNECT proxy. Credentials never appear in repr or errors."""

    address: str
    port: int
    username: str = field(default="", repr=False)
    password: str = field(default="", repr=False)


@dataclass(frozen=True)
class Policy:
    """Central allowlist and limits.

    ``allow`` maps an exact host name to its allowed ports (P1). ``authorised`` maps a host
    name to the CIDR ranges that may be used for it despite P3 (never shared between names).
    ``proxy_authorised`` names the CIDR ranges a configured proxy address may use.
    """

    allow: dict[str, frozenset[int]]
    authorised: dict[tuple[str, int], tuple[IPNetwork, ...]] = field(default_factory=dict)
    proxy_authorised: tuple[IPNetwork, ...] = ()
    ca_file: str | None = None  # required: the explicit bundle is the only trust (F-116)
    proxy: Proxy | None = None
    connect_timeout: float = 5.0
    read_timeout: float = 10.0
    deadline: float = 30.0
    max_redirects: int = DEFAULT_MAX_REDIRECTS
    max_body: int = DEFAULT_MAX_BODY

    def __post_init__(self) -> None:
        for host, ports in self.allow.items():
            if host != host.lower().rstrip(".") or not host or not ports:
                raise ValueError("allowlist entries need a lower-case host and a port")
            if any(not 0 < p < 65536 for p in ports):
                raise ValueError("allowlist port out of range")
        for (host, port), networks in self.authorised.items():
            if port not in self.allow.get(host, frozenset()) or not networks:
                raise ValueError("an authorisation names an allowlisted host and port")
            for net in networks:
                if _in_embedded_form(net):
                    raise ValueError("embedded IPv4 forms cannot be authorised")
        if self.proxy is not None:
            address = parse_address(self.proxy.address)
            if forbidden(address) and not any(address in net for net in self.proxy_authorised):
                raise ValueError("proxy address is forbidden without an authorisation")
        if self.ca_file is None:
            # F-116: no system or environment trust store. The bundle is explicit.
            raise ValueError("an explicit CA bundle is required (ca_file)")
        if self.deadline <= 0 or self.connect_timeout <= 0 or self.read_timeout <= 0:
            raise ValueError("timeouts must be positive")
        if self.max_redirects < 0 or self.max_body <= 0:
            raise ValueError("limits must be non-negative")

    def authorises(self, host: str, port: int, address: IPAddress) -> bool:
        if isinstance(address, ipaddress.IPv6Address):
            inner = embedded_ipv4(address)
            if inner is not None and forbidden(inner):
                return False  # F-141: ::ffff:127.0.0.1 is judged by its inner address
        return any(address in net for net in self.authorised.get((host, port), ()))


def allow(*entries: str) -> dict[str, frozenset[int]]:
    """Build an allowlist from ``host`` or ``host:port`` entries (default port 443)."""
    out: dict[str, set[int]] = {}
    for entry in entries:
        host, _, port = entry.partition(":")
        out.setdefault(host.lower().rstrip("."), set()).add(int(port or 443))
    return {host: frozenset(ports) for host, ports in out.items()}


def network(text: str) -> IPNetwork:
    return ipaddress.ip_network(text, strict=True)
