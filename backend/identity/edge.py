# SPDX-License-Identifier: AGPL-3.0-only
"""Proxy peer identity and effective Caddy configuration checks (ADR-034 D7, DEC-029 D7;
COORD-20261222-PO-021). Standard library only, Python 3.10+, no Django: the identity boundary
uses it at start-up, the isolated Compose fixture (``identity_tests/proxy_peer.py``) uses it
from the host, and the release build packages this exact file into the deployment bundle as
``aegis_edge.py`` for ``aegisctl`` (O1 integration, COORD-20261224-PO-006): one source for the
installer, the bundle and the app. It therefore stays standard library only and importable by
Python 3.9 (``aegisctl``'s floor).

Four parts:

1. **Edge plan** (:func:`plan`, :func:`allocate`): from one RFC 1918 or ``fd00::/8`` subnet
   per enabled address family, a deterministic allocation for the internal ``edge`` network
   between Caddy and the app: the gateway is the first host, Caddy's fixed address (the
   *peer*) the second, and Docker's dynamic allocation is confined to the upper half of the
   subnet (``ip_range``), so no other container can be given the peer address. A subnet that
   overlaps a network already in use (other Docker networks, host routes, the relay or admin
   ranges) is refused (collision). The same input always gives the same plan: restart and
   upgrade keep the address.
2. **Peer verification** (:func:`parse_peers`, :func:`parse_subnets`, :func:`validate`,
   :func:`peer_matches`): the app is told the exact peer per family and the declared edge
   subnets; start-up refuses a peer other than the planned Caddy address of its subnet
   (F-073: the same :func:`allocate` as the plan, so neither the gateway nor a pool address
   can be configured), a family with a subnet but no peer (or the reverse), more than one
   address per family, and non-canonical values. Per request the TCP peer (``REMOTE_ADDR``)
   must equal the configured peer of its family exactly before ``X-Aegis-Client-Ip`` is read.
3. **Adapted configuration guard** (:func:`check_adapted`): over ``caddy adapt`` JSON, every
   ``reverse_proxy`` handler must dial only the expected upstreams and *set*
   ``X-Aegis-Client-Ip`` to ``{http.vars.client_ip}`` under exactly one key, compared
   case-insensitively (F-073), with no other operation on that header anywhere (add, delete,
   replace, a ``headers`` handler); relay mode requires exactly the
   validated ``trusted_proxies`` ranges with ``trusted_proxies_strict``, integrated mode none.
   Peer verification cannot see a genuine Caddy that omits the overwrite; this guard can.
4. **Relay ranges** (:func:`parse_relay_cidrs`): ``AEGIS_RELAY_TRUSTED_CIDRS`` validation of
   D7 (not empty, canonical networks, no wildcard, nothing wider than IPv4 /16 or IPv6 /48),
   shared by the app's boundary and by ``aegisctl``, which renders Caddy's ``trusted_proxies``
   only from the validated value.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Union

# typing.Union, not ``|``: evaluated at import, and aegisctl supports Python 3.9.
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]  # noqa: UP007 - Python 3.9 (aegisctl)
Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]  # noqa: UP007 - Python 3.9 (aegisctl)

CLIENT_HEADER = "x-aegis-client-ip"
CLIENT_PLACEHOLDER = "{http.vars.client_ip}"
#: Edge subnet size limits: big enough for the halves of the plan, never wider than the relay
#: limits of D7 (IPv4 /16, IPv6 /48).
PREFIX_LIMITS = {4: (16, 29), 6: (48, 124)}
#: The only ranges an edge subnet may come from (F-073): RFC 1918 for IPv4 and the locally
#: assigned half of the RFC 4193 unique local range for IPv6. ``is_private`` is deliberately not
#: used: it also admits loopback, link-local, documentation, benchmarking and other special
#: ranges, which are not a container network.
EDGE_RANGES: dict[int, tuple[Network, ...]] = {
    4: (
        ipaddress.IPv4Network("10.0.0.0/8"),
        ipaddress.IPv4Network("172.16.0.0/12"),
        ipaddress.IPv4Network("192.168.0.0/16"),
    ),
    6: (ipaddress.IPv6Network("fd00::/8"),),
}


#: D7: nothing wider than IPv4 /16 or IPv6 /48 may be trusted as an operator proxy range.
RELAY_MIN_PREFIX = {4: 16, 6: 48}
MAX_RELAY_ENTRIES = 64


class EdgeError(ValueError):
    """Invalid peer, subnet or plan input (refuse start-up or the allocation)."""


def _entries(text: str | None) -> list[str]:
    return [part for part in (text or "").replace(",", " ").split() if part]


def _address(entry: str, name: str, position: int) -> Address:
    # Messages name the position, not the value (configuration text is not echoed).
    if not entry.isascii() or "%" in entry or "/" in entry:
        raise EdgeError(f"{name}: entry {position} is not a single address")
    try:
        address = ipaddress.ip_address(entry)
    except ValueError:
        raise EdgeError(f"{name}: entry {position} is not a single address") from None
    if str(address) != entry:
        raise EdgeError(f"{name}: entry {position} is not in canonical form")
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        raise EdgeError(f"{name}: entry {position} is an IPv4-mapped address")
    if address.is_unspecified or address.is_multicast:
        raise EdgeError(f"{name}: entry {position} is not a host address")
    return address


def parse_peers(text: str | None) -> tuple[Address, ...]:
    """``AEGIS_PROXY_PEERS``: Caddy's exact address, at most one per address family."""
    name = "AEGIS_PROXY_PEERS"
    entries = _entries(text)
    if not entries:
        raise EdgeError(f"{name}: empty")
    peers = tuple(_address(e, name, i) for i, e in enumerate(entries, 1))
    families = [p.version for p in peers]
    if len(families) != len(set(families)):
        raise EdgeError(f"{name}: more than one address for one address family")
    return peers


def _subnet(entry: str, name: str, position: int) -> Network:
    if not entry.isascii() or "%" in entry:
        raise EdgeError(f"{name}: entry {position} is not a network")
    try:
        network = ipaddress.ip_network(entry, strict=True)
    except ValueError:
        raise EdgeError(f"{name}: entry {position} is not a network") from None
    low, high = PREFIX_LIMITS[network.version]
    if not low <= network.prefixlen <= high:
        raise EdgeError(f"{name}: entry {position} must be /{low} to /{high}")
    if not any(network.subnet_of(r) for r in EDGE_RANGES[network.version]):  # type: ignore[arg-type]
        raise EdgeError(
            f"{name}: entry {position} is not inside 10.0.0.0/8, 172.16.0.0/12, "
            "192.168.0.0/16 or fd00::/8"
        )
    return network


def parse_subnets(text: str | None) -> tuple[Network, ...]:
    """``AEGIS_PROXY_EDGE_SUBNETS``: the edge network's subnet, at most one per family."""
    name = "AEGIS_PROXY_EDGE_SUBNETS"
    entries = _entries(text)
    if not entries:
        raise EdgeError(f"{name}: empty")
    subnets = tuple(_subnet(e, name, i) for i, e in enumerate(entries, 1))
    families = [s.version for s in subnets]
    if len(families) != len(set(families)):
        raise EdgeError(f"{name}: more than one subnet for one address family")
    return subnets


def validate(peers: tuple[Address, ...], subnets: tuple[Network, ...]) -> None:
    """Every enabled family has exactly one peer, and it is the address the one edge allocation
    (:func:`allocate`) gives Caddy in that family's subnet (F-073): not the gateway, not an
    address of Docker's dynamic pool, not any other host of the subnet."""
    by_family = {s.version: s for s in subnets}
    if {p.version for p in peers} != set(by_family):
        raise EdgeError("AEGIS_PROXY_PEERS: one address per edge subnet family is required")
    for peer in peers:
        planned = allocate(by_family[peer.version])
        if peer != planned.peer:
            raise EdgeError(
                f"AEGIS_PROXY_PEERS: the IPv{peer.version} peer is not the planned proxy "
                "address of its edge subnet"
            )


def canonical_remote(remote: Any) -> Address | None:
    """``REMOTE_ADDR`` as an address (IPv4-mapped reduced), or None if it is not one."""
    if not isinstance(remote, str) or not remote or len(remote) > 45 or not remote.isascii():
        return None
    if remote != remote.strip() or "%" in remote:
        return None
    try:
        address = ipaddress.ip_address(remote)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def peer_matches(remote: Any, peers: tuple[Address, ...]) -> bool:
    """True only if the TCP peer is exactly the configured peer of its family."""
    address = canonical_remote(remote)
    return address is not None and any(address == p for p in peers)


def parse_relay_cidrs(text: str | None) -> tuple[Network, ...]:
    """``AEGIS_RELAY_TRUSTED_CIDRS`` (D7): a non-empty list (comma or space separated) of
    networks with zero host bits, no ``/0`` wildcard, nothing wider than IPv4 /16 or IPv6 /48,
    at most 64 entries. Messages name the position, never the value."""
    name = "AEGIS_RELAY_TRUSTED_CIDRS"
    entries = _entries(text)
    if not entries:
        raise EdgeError(f"{name}: empty")
    if len(entries) > MAX_RELAY_ENTRIES:
        raise EdgeError(f"{name}: more than {MAX_RELAY_ENTRIES} networks")
    networks: list[Network] = []
    for i, entry in enumerate(entries, 1):
        if not entry.isascii() or "%" in entry:
            raise EdgeError(f"{name}: entry {i} is not a network")
        try:
            # strict: host bits must be zero, so a mistyped range is refused, not widened.
            networks.append(ipaddress.ip_network(entry, strict=True))
        except ValueError:
            raise EdgeError(f"{name}: entry {i} is not a network") from None
    for i, network in enumerate(networks, 1):
        if network.prefixlen == 0:
            raise EdgeError(f"{name}: entry {i} allows every address")
    for i, network in enumerate(networks, 1):
        if network.prefixlen < RELAY_MIN_PREFIX[network.version]:
            raise EdgeError(f"{name}: entry {i} is wider than /{RELAY_MIN_PREFIX[network.version]}")
    return tuple(networks)


# --- edge plan -------------------------------------------------------------------------------


@dataclass(frozen=True)
class FamilyPlan:
    subnet: Network
    gateway: Address
    peer: Address
    ip_range: Network  # Docker's dynamic allocation only here (upper half)


@dataclass(frozen=True)
class EdgePlan:
    families: tuple[FamilyPlan, ...]

    def env(self) -> dict[str, str]:
        return {
            "AEGIS_PROXY_PEERS": " ".join(str(f.peer) for f in self.families),
            "AEGIS_PROXY_EDGE_SUBNETS": " ".join(str(f.subnet) for f in self.families),
        }

    def ipam(self) -> list[dict[str, str]]:
        return [
            {"subnet": str(f.subnet), "ip_range": str(f.ip_range), "gateway": str(f.gateway)}
            for f in self.families
        ]

    def addresses(self) -> dict[str, str]:
        """Compose ``ipv4_address`` / ``ipv6_address`` of the Caddy service."""
        return {f"ipv{f.peer.version}_address": str(f.peer) for f in self.families}


def allocate(subnet: Network) -> FamilyPlan:
    """The one edge allocation of a validated subnet, used by both :func:`plan` (Compose) and
    :func:`validate` (the app's settings): gateway = network + 1, Caddy = network + 2, Docker's
    dynamic pool = the upper half. The fixed addresses are outside the pool by construction
    (the smallest subnet, /29 or /124, puts the pool at offset 4 or 8)."""
    base = subnet.network_address
    middle = base + subnet.num_addresses // 2
    pool = ipaddress.ip_network(f"{middle}/{subnet.prefixlen + 1}")
    result = FamilyPlan(subnet, base + 1, base + 2, pool)
    if result.peer in pool or result.gateway in pool:  # pragma: no cover - by construction
        raise EdgeError("edge plan: fixed addresses must stay outside the dynamic range")
    return result


def plan(subnets: Iterable[str], taken: Iterable[str] = ()) -> EdgePlan:
    """Deterministic edge allocation; refuses invalid input and collisions (no change)."""
    parsed = parse_subnets(" ".join(subnets))
    used: list[Network] = []
    for i, entry in enumerate(taken, 1):
        try:
            used.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            raise EdgeError(f"taken: entry {i} is not a network") from None
    families = []
    for subnet in parsed:
        for other in used:
            if other.version == subnet.version and other.overlaps(subnet):
                raise EdgeError(f"edge IPv{subnet.version} subnet collides with a network in use")
        families.append(allocate(subnet))
    result = EdgePlan(tuple(families))
    validate(tuple(f.peer for f in families), parsed)
    return result


# --- adapted Caddy configuration -------------------------------------------------------------


def _walk(node: Any, path: str) -> Iterable[tuple[str, dict[str, Any]]]:
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from _walk(value, f"{path}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk(value, f"{path}/{i}")


def _is_client_header(key: Any) -> bool:
    # Case-insensitive, and surrounding white space does not hide the name (F-073).
    return str(key).strip().lower() == CLIENT_HEADER


def _header_ops(ops: Any) -> list[tuple[str, str, Any]]:
    """Every entry of a Caddy header-ops object that names ``X-Aegis-Client-Ip``, in any case:
    ``(operation, key, value)``. Each differently spelt key is a separate entry: Caddy applies
    them in Go map order, so two spellings make the result depend on iteration order."""
    found: list[tuple[str, str, Any]] = []
    if not isinstance(ops, dict):
        return found
    for op in ("add", "set", "replace"):
        entries = ops.get(op) or {}
        if isinstance(entries, dict):
            found += [(op, str(k), v) for k, v in entries.items() if _is_client_header(k)]
        elif entries:
            found.append((op, "", entries))  # unexpected shape: never accepted
    deleted = ops.get("delete") or []
    if isinstance(deleted, list):
        found += [("delete", str(k), None) for k in deleted if _is_client_header(k)]
    elif deleted:
        found.append(("delete", "", deleted))
    return found


def check_adapted(
    config: dict[str, Any],
    *,
    mode: str,
    upstreams: Iterable[str],
    relay_ranges: Iterable[str] = (),
) -> list[str]:
    """Problems of an adapted Caddy JSON configuration; an empty list means it passes."""
    problems: list[str] = []
    expected_dials = set(upstreams)
    proxies = 0
    for path, node in _walk(config, ""):
        handler = node.get("handler")
        if handler == "reverse_proxy":
            proxies += 1
            dials = {u.get("dial") for u in node.get("upstreams") or [] if isinstance(u, dict)}
            if not dials or not dials <= expected_dials or node.get("dynamic_upstreams"):
                problems.append(f"{path}: upstreams are not exactly the app")
            request = (node.get("headers") or {}).get("request")
            ops = _header_ops(request)
            exactly_one_set = (
                len(ops) == 1
                and ops[0][0] == "set"
                and ops[0][1] == ops[0][1].strip()
                and ops[0][2] == [CLIENT_PLACEHOLDER]
            )
            if not exactly_one_set:
                problems.append(
                    f"{path}: X-Aegis-Client-Ip must be set to {{client_ip}} exactly once"
                )
            response = (node.get("headers") or {}).get("response")
            if isinstance(response, dict) and _header_ops(response):
                problems.append(f"{path}: response headers touch X-Aegis-Client-Ip")
        elif handler == "headers":
            for side in ("request", "response"):
                if _header_ops(node.get(side)):
                    problems.append(f"{path}: a headers handler touches X-Aegis-Client-Ip")
    if proxies == 0:
        problems.append("no reverse_proxy route to the app")
    servers = (((config.get("apps") or {}).get("http") or {}).get("servers")) or {}
    wanted = sorted(str(ipaddress.ip_network(r, strict=True)) for r in relay_ranges)
    for name, server in servers.items():
        trusted = server.get("trusted_proxies")
        strict = server.get("trusted_proxies_strict")
        if mode == "integrated":
            if trusted is not None or server.get("client_ip_headers"):
                problems.append(f"server {name}: integrated mode trusts no proxy")
        elif mode == "relay":
            ranges = (trusted or {}).get("ranges") if isinstance(trusted, dict) else None
            if (
                not isinstance(trusted, dict)
                or trusted.get("source") != "static"
                or sorted(ranges or []) != wanted
                or strict not in (1, True)
                or server.get("client_ip_headers")
            ):
                problems.append(
                    f"server {name}: relay mode needs exactly the validated trusted_proxies "
                    "with trusted_proxies_strict"
                )
        else:
            problems.append(f"unknown mode {mode!r}")
    if not servers:
        problems.append("no HTTP server")
    return problems
