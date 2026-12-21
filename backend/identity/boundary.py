# SPDX-License-Identifier: AGPL-3.0-only
"""Client address and administrator source policy of increment I3b (ADR-034 r3 D7/D8,
COORD-20261221-PO-010, DEC-029).

One boundary for every identity operation:

1. **Configuration** (:func:`load`, validated at start-up by ``apidev.identity_wsgi`` and by
   the ``identity`` system check; cached per process):

   - ``AEGIS_PROXY_MODE``: ``integrated`` or ``relay`` (required).
   - ``AEGIS_CLIENT_ADDRESS``: the attestation of how Caddy derives the client address.
     Integrated mode requires ``peer``. Relay mode requires ``relay-trusted`` together with
     valid ``AEGIS_RELAY_TRUSTED_CIDRS`` (the ranges Caddy's ``trusted_proxies static …;
     trusted_proxies_strict`` uses); without an attestation identity is **unavailable** in
     relay mode (fixed 503 ``identity-unavailable``, handlers not invoked; readiness says
     why). Any other value, or a mode/attestation mismatch, refuses start-up.
   - ``AEGIS_ADMIN_SOURCE_CIDRS`` (optional, D8): unset means no source policy (reported by
     readiness). When set it must be a non-empty list of valid networks without
     ``0.0.0.0/0`` or ``::/0``; otherwise start-up is refused.

2. **Client address** (:func:`client_address`): only the ``X-Aegis-Client-Ip`` header, which
   Caddy overwrites on every proxied request with ``{client_ip}`` (integrated: the TCP peer;
   relay: the right-most untrusted ``X-Forwarded-For`` entry, strict). The app is reachable
   only through Caddy on the private application network; ``REMOTE_ADDR`` (Caddy itself) is
   never used. A missing, empty, repeated (comma-joined), padded, zone-scoped or otherwise
   unparsable value is refused (fail closed). An IPv4-mapped IPv6 address is reduced to IPv4.

3. **Source policy** (:func:`source_allowed`): optional CIDR membership of an address that
   step 2 already validated. With the policy set, a client address outside every configured
   network is refused (403 ``source-not-allowed``) before admission and before any credential
   is read.

   The address itself is required independently of the policy (F-057): every operation that
   verifies credentials or uses a session refuses a request without one valid address even
   when no policy is configured (``identity.views.request_address``).

Host recovery (D9) uses none of this: ``identity.recover`` never loads the boundary.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.signals import setting_changed
from django.dispatch import receiver

Network = ipaddress.IPv4Network | ipaddress.IPv6Network

HEADER_META = "HTTP_X_AEGIS_CLIENT_IP"
PROXY_MODES = ("integrated", "relay")
ATTESTATION = {"integrated": "peer", "relay": "relay-trusted"}
#: D7: nothing wider than IPv4 /16 or IPv6 /48 may be trusted as an operator proxy range.
RELAY_MIN_PREFIX = {4: 16, 6: 48}
MAX_ENTRIES = 64
UNAVAILABLE_RELAY = "relay client address not configured"

SETTING_NAMES = (
    "AEGIS_PROXY_MODE",
    "AEGIS_CLIENT_ADDRESS",
    "AEGIS_RELAY_TRUSTED_CIDRS",
    "AEGIS_ADMIN_SOURCE_CIDRS",
)


class BoundaryConfigurationError(ImproperlyConfigured):
    """The identity boundary configuration is invalid: start-up is refused."""


@dataclass(frozen=True)
class Boundary:
    proxy_mode: str
    available: bool
    reason: str | None  # why identity is unavailable (readiness), else None
    relay_networks: tuple[Network, ...]
    admin_networks: tuple[Network, ...] | None  # None: no source policy (D8 unset)

    def readiness(self) -> dict[str, Any]:
        policy = (
            "unset"
            if self.admin_networks is None
            else f"enforced ({len(self.admin_networks)} networks)"
        )
        return {
            "state": "available" if self.available else "unavailable",
            "reason": self.reason,
            "proxy_mode": self.proxy_mode,
            "admin_source_policy": policy,
        }


def _entries(text: str) -> list[str]:
    return [part for part in text.replace(",", " ").split() if part]


def _network(entry: str, name: str, position: int) -> Network:
    # Messages name the position, not the value: configuration text is not echoed.
    if not entry.isascii() or "%" in entry:
        raise BoundaryConfigurationError(f"{name}: entry {position} is not a network")
    try:
        # strict: host bits must be zero, so a mistyped range is refused, not widened.
        return ipaddress.ip_network(entry, strict=True)
    except ValueError:
        raise BoundaryConfigurationError(f"{name}: entry {position} is not a network") from None


def parse_networks(text: str | None, name: str) -> tuple[Network, ...]:
    """A non-empty list of networks (comma or space separated); never a /0 wildcard."""
    entries = _entries(text or "")
    if not entries:
        raise BoundaryConfigurationError(f"{name}: empty")
    if len(entries) > MAX_ENTRIES:
        raise BoundaryConfigurationError(f"{name}: more than {MAX_ENTRIES} networks")
    networks = tuple(_network(entry, name, i) for i, entry in enumerate(entries, 1))
    for i, network in enumerate(networks, 1):
        if network.prefixlen == 0:
            raise BoundaryConfigurationError(f"{name}: entry {i} allows every address")
    return networks


def validate_relay_cidrs(text: str | None) -> tuple[Network, ...]:
    """D7: not empty, valid, no wildcard, nothing wider than IPv4 /16 or IPv6 /48."""
    name = "AEGIS_RELAY_TRUSTED_CIDRS"
    networks = parse_networks(text, name)
    for i, network in enumerate(networks, 1):
        if network.prefixlen < RELAY_MIN_PREFIX[network.version]:
            raise BoundaryConfigurationError(
                f"{name}: entry {i} is wider than /{RELAY_MIN_PREFIX[network.version]}"
            )
    return networks


def validate_admin_cidrs(text: str | None) -> tuple[Network, ...] | None:
    """D8: unset (None) is no policy; a set value must be valid, non-empty, no wildcard."""
    if text is None:
        return None
    return parse_networks(text, "AEGIS_ADMIN_SOURCE_CIDRS")


def render_relay_servers_block(networks: tuple[Network, ...]) -> str:
    """The Caddy global ``servers`` block for relay mode (D7, control C1): only validated
    networks, and ``trusted_proxies_strict`` always."""
    ranges = " ".join(str(network) for network in networks)
    return f"\tservers {{\n\t\ttrusted_proxies static {ranges}\n\t\ttrusted_proxies_strict\n\t}}\n"


def load(source: Any = None) -> Boundary:
    """Validate the configuration; raises ``BoundaryConfigurationError`` (refuse start-up)."""
    conf = source if source is not None else settings
    mode = getattr(conf, "AEGIS_PROXY_MODE", None)
    attestation = getattr(conf, "AEGIS_CLIENT_ADDRESS", None) or None
    if mode not in PROXY_MODES:
        raise BoundaryConfigurationError("AEGIS_PROXY_MODE must be 'integrated' or 'relay'")
    admin = validate_admin_cidrs(getattr(conf, "AEGIS_ADMIN_SOURCE_CIDRS", None))
    if attestation is None and mode == "relay":
        return Boundary(mode, False, UNAVAILABLE_RELAY, (), admin)
    if attestation != ATTESTATION[mode]:
        raise BoundaryConfigurationError(
            f"AEGIS_CLIENT_ADDRESS must be {ATTESTATION[mode]!r} in {mode} mode"
        )
    relay: tuple[Network, ...] = ()
    if mode == "relay":
        relay = validate_relay_cidrs(getattr(conf, "AEGIS_RELAY_TRUSTED_CIDRS", None))
    return Boundary(mode, True, None, relay, admin)


_current: Boundary | None = None


def current() -> Boundary:
    global _current
    if _current is None:
        _current = load()
    return _current


def reset() -> None:
    global _current
    _current = None


@receiver(setting_changed)
def _setting_changed(*, setting: str, **kwargs: Any) -> None:
    if setting in SETTING_NAMES:
        reset()


def client_address(meta: dict[str, Any]) -> str | None:
    """The address Caddy wrote into ``X-Aegis-Client-Ip``, canonical, or None (refuse)."""
    raw = meta.get(HEADER_META)
    if not isinstance(raw, str) or not raw or len(raw) > 45:
        return None
    if raw != raw.strip() or "," in raw or "%" in raw or not raw.isascii():
        return None
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(address)


def source_allowed(boundary: Boundary, address: str) -> bool:
    """D8 membership only: True without a policy; with one, True inside a network.

    ``address`` must be a validated client address (:func:`client_address`); whether one is
    present at all is the caller's required check, not part of this optional policy (F-057).
    """
    parsed = ipaddress.ip_address(address)  # raises for an unvalidated value: fail closed
    if boundary.admin_networks is None:
        return True
    return any(parsed in network for network in boundary.admin_networks)
