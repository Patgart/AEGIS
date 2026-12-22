# SPDX-License-Identifier: AGPL-3.0-only
"""WP-007 outbound client prototype for the DEC-032 policy (COORD-20261222-PO-010).

DESIGN EVIDENCE ONLY: not imported by the product. Standard library only. It fixes the rules
of the proposed central outbound policy so that local fixtures (``check_outbound.py``) can test
cases N-1 to N-8 of the WP-007 inventory.

Policy rules (P1-P9):

- P1 Central allowlist of exact host names, each with its allowed ports. A name outside it is
  refused **before** resolution (``not-allowlisted``).
- P2 Only ``https``. No user information in the URL.
- P3 Resolution goes through one injected resolver. Every answer is checked; one forbidden
  answer refuses the request (``forbidden-address``). Forbidden: loopback, private, link-local
  (including ``169.254.169.254`` and ``fd00:ec2::254``), unique-local, multicast, reserved,
  unspecified, shared address space, IPv4-mapped/compatible/NAT64/6to4/Teredo forms of a
  forbidden IPv4 address. An explicit authorisation names a CIDR per host (fixtures:
  ``127.0.0.2/32`` only).
- P4 Pinning: the connection goes to the validated address; the name is used only for SNI and
  certificate verification. One resolution per hop, so a rebinding answer is never used.
- P5 Redirects: at most ``max_redirects`` (default 5). Every hop is re-checked by P1-P4;
  ``http`` (downgrade) is refused.
- P6 TLS: verification always on, with the configured CA bundle (system default otherwise);
  hostname checking always on; minimum TLS 1.2. There is no switch to disable it.
- P7 Proxy: only an explicitly configured proxy (never ``HTTPS_PROXY``/``NO_PROXY`` from the
  environment). The client resolves and validates the destination itself and sends
  ``CONNECT <validated address>:<port>``, so the proxy cannot resolve the name differently.
  The proxy address is configuration, validated as an authorised address. Proxy credentials
  are sent only in ``Proxy-Authorization`` and never appear in errors.
- P8 Bounded: a connect and read timeout per hop, a total deadline, a response size limit.
  No automatic retry.
- P9 Errors name the rule and a redacted destination (``https://host:port``), never the path,
  query, user information or proxy credentials.
"""

from __future__ import annotations

import base64
import http.client
import ipaddress
import os
import socket
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

Resolver = Callable[[str, int], list[str]]

# Mutation controls for check_outbound.py only; each must make a fixture case fail.
MUTATIONS = (
    "no-pin",
    "redirect-unchecked",
    "authorisation-any-name",
    "proxy-by-name",
    "first-answer-only",
)
MUTATION = os.environ.get("AEGIS_OUTBOUND_MUTATION", "")

_SHARED = ipaddress.ip_network("100.64.0.0/10")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_V4COMPAT = ipaddress.ip_network("::/96")


class OutboundError(Exception):
    def __init__(self, rule: str, destination: str) -> None:
        super().__init__(f"outbound refused: {rule} ({destination})")
        self.rule = rule
        self.destination = destination


def system_resolver(host: str, port: int) -> list[str]:
    return sorted(
        {ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    )


def embedded_ipv4(addr: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    if addr.sixtofour is not None:
        return addr.sixtofour
    if addr.teredo is not None:
        return addr.teredo[1]
    if addr in _NAT64 or (addr in _V4COMPAT and int(addr) > 1):
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    return None


def forbidden(address: str) -> bool:
    addr = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(addr, ipaddress.IPv6Address):
        inner = embedded_ipv4(addr)
        if inner is not None and forbidden(str(inner)):
            return True
    return bool(
        addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or (isinstance(addr, ipaddress.IPv4Address) and addr in _SHARED)
        or (isinstance(addr, ipaddress.IPv6Address) and addr.is_site_local)
        or not addr.is_global
    )


@dataclass(frozen=True)
class Proxy:
    address: str  # validated literal address, configuration only
    port: int
    username: str = field(default="", repr=False)
    password: str = field(default="", repr=False)


@dataclass(frozen=True)
class Policy:
    allow: dict[str, frozenset[int]]
    authorised: dict[str, tuple[str, ...]] = field(
        default_factory=dict
    )  # host -> CIDRs
    ca_file: str | None = None
    proxy: Proxy | None = None
    connect_timeout: float = 5.0
    read_timeout: float = 10.0
    deadline: float = 30.0
    max_redirects: int = 5
    max_body: int = 1 << 20


@dataclass
class Trace:
    resolutions: list[str] = field(default_factory=list)
    connected: list[tuple[str, int]] = field(
        default_factory=list
    )  # address actually dialled
    tunnels: list[str] = field(
        default_factory=list
    )  # CONNECT targets sent to the proxy


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    url: str


def redacted(host: str | None, port: int | None) -> str:
    return f"https://{host or '?'}:{port or 443}"


def _authorised(policy: Policy, host: str, address: str) -> bool:
    addr = ipaddress.ip_address(address.split("%", 1)[0])
    if MUTATION == "authorisation-any-name":
        return any(
            addr in ipaddress.ip_network(c)
            for cs in policy.authorised.values()
            for c in cs
        )
    return any(addr in ipaddress.ip_network(c) for c in policy.authorised.get(host, ()))


def check_destination(
    policy: Policy, url: str, resolver: Resolver, trace: Trace
) -> tuple[str, int, str, str]:
    """P1-P4: returns host, port, the single pinned address and the request target."""
    try:
        parts = urlsplit(url)
        port = parts.port or 443
    except ValueError:
        raise OutboundError("malformed-url", "https://?:?") from None
    host = (parts.hostname or "").rstrip(".").lower()
    where = redacted(host, port)
    if parts.scheme != "https":
        raise OutboundError("scheme-not-https", where)
    if parts.username is not None or parts.password is not None:
        raise OutboundError("userinfo-not-allowed", where)
    if port not in policy.allow.get(host, frozenset()):
        raise OutboundError("not-allowlisted", where)
    trace.resolutions.append(host)
    try:
        answers = resolver(host, port)
    except OSError:
        raise OutboundError("unavailable:resolution", where) from None
    if not answers:
        raise OutboundError("unavailable:resolution", where)
    for address in answers[:1] if MUTATION == "first-answer-only" else answers:
        if forbidden(address) and not _authorised(policy, host, address):
            raise OutboundError("forbidden-address", where)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return host, port, answers[0], target


def _context(policy: Policy) -> ssl.SSLContext:
    ctx = (
        ssl.create_default_context(cafile=policy.ca_file)
        if policy.ca_file
        else ssl.create_default_context()
    )
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


resolver_of_last_resort: Resolver = lambda host, port: system_resolver(host, port)[0]


def _dial(
    policy: Policy, host: str, port: int, address: str, trace: Trace, budget: float
) -> socket.socket:
    timeout = min(policy.connect_timeout, budget)
    if MUTATION == "no-pin":
        address = resolver_of_last_resort(host, port)
    if policy.proxy is None:
        trace.connected.append((address, port))
        return socket.create_connection((address, port), timeout=timeout)
    proxy = policy.proxy
    trace.connected.append((proxy.address, proxy.port))
    sock = socket.create_connection((proxy.address, proxy.port), timeout=timeout)
    literal = f"[{address}]" if ":" in address else address
    if MUTATION == "proxy-by-name":
        literal = host
    trace.tunnels.append(f"{literal}:{port}")
    request = f"CONNECT {literal}:{port} HTTP/1.1\r\nHost: {literal}:{port}\r\n"
    if proxy.username:
        token = base64.b64encode(f"{proxy.username}:{proxy.password}".encode()).decode()
        request += f"Proxy-Authorization: Basic {token}\r\n"
    sock.sendall((request + "\r\n").encode())
    reply = b""
    while b"\r\n\r\n" not in reply and len(reply) < 8192:
        chunk = sock.recv(1024)
        if not chunk:
            break
        reply += chunk
    status = reply.split(b"\r\n", 1)[0].split()
    if len(status) < 2 or status[1] != b"200":
        sock.close()
        raise OutboundError("proxy-refused", redacted(host, port))
    return sock


class _PinnedConnection(http.client.HTTPSConnection):
    def __init__(
        self, sock: ssl.SSLSocket, host: str, port: int, timeout: float
    ) -> None:
        super().__init__(host, port, timeout=timeout)
        self.sock = sock

    def connect(self) -> None:  # the socket is already connected and verified
        return


def fetch(
    policy: Policy,
    url: str,
    *,
    resolver: Resolver = system_resolver,
    trace: Trace | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Response:
    trace = trace if trace is not None else Trace()
    start = clock()
    ctx = _context(policy)
    for _hop in range(policy.max_redirects + 1):
        host, port, address, target = check_destination(policy, url, resolver, trace)
        where = redacted(host, port)
        budget = policy.deadline - (clock() - start)
        if budget <= 0:
            raise OutboundError("unavailable:deadline", where)
        try:
            raw = _dial(policy, host, port, address, trace, budget)
            raw.settimeout(min(policy.read_timeout, budget))
            tls = ctx.wrap_socket(raw, server_hostname=host)
        except ssl.SSLCertVerificationError:
            raise OutboundError("tls-verification-failed", where) from None
        except OutboundError:
            raise
        except TimeoutError:
            raise OutboundError("unavailable:timeout", where) from None
        except OSError:
            raise OutboundError("unavailable:connect", where) from None
        conn = _PinnedConnection(tls, host, port, min(policy.read_timeout, budget))
        try:
            conn.request(
                "GET",
                target,
                headers={
                    "Host": host if port == 443 else f"{host}:{port}",
                    "Accept-Encoding": "identity",
                },
            )
            resp = conn.getresponse()
            body = resp.read(policy.max_body + 1)
        except TimeoutError:
            raise OutboundError("unavailable:timeout", where) from None
        except (OSError, http.client.HTTPException):
            raise OutboundError("unavailable:protocol", where) from None
        finally:
            conn.close()
        if len(body) > policy.max_body:
            raise OutboundError("response-too-large", where)
        if resp.status in (301, 302, 303, 307, 308):
            location = resp.getheader("Location")
            if not location:
                raise OutboundError("redirect-without-location", where)
            url = urljoin(url, location)
            if MUTATION == "redirect-unchecked":
                policy = Policy(
                    {
                        **policy.allow,
                        (urlsplit(url).hostname or ""): frozenset(
                            {urlsplit(url).port or 443}
                        ),
                    },
                    {
                        **policy.authorised,
                        (urlsplit(url).hostname or ""): ("0.0.0.0/0", "::/0"),
                    },
                    policy.ca_file,
                    policy.proxy,
                )
            continue
        return Response(resp.status, body, redacted(host, port))
    raise OutboundError("too-many-redirects", redacted(urlsplit(url).hostname, None))


@dataclass
class Health:
    """NFR-019 shape: unavailable with the time of the last success; no retry storm."""

    last_success: float | None = None
    status: str = "unknown"
    reason: str = ""

    def observe(
        self, call: Callable[[], Response], now: Callable[[], float] = time.time
    ) -> None:
        try:
            call()
        except OutboundError as exc:
            self.status, self.reason = "unavailable", exc.rule
        else:
            self.status, self.reason, self.last_success = "available", "", now()


def allow(*entries: str) -> dict[str, frozenset[int]]:
    out: dict[str, set[int]] = {}
    for entry in entries:
        host, _, port = entry.partition(":")
        out.setdefault(host.lower(), set()).add(int(port or 443))
    return {h: frozenset(p) for h, p in out.items()}
