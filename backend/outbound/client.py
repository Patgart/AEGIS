# SPDX-License-Identifier: AGPL-3.0-only
"""Pinned, deadline-bounded HTTPS fetch (WP-007, DEC-032 P1-P9, F-067).

Every hop: allowlist (P1), scheme and user information (P2), one resolution checked
address by address (P3), a connection to the validated address only (P4), verified TLS
with the configured CA bundle (P6), and one monotonic deadline for the whole fetch with a
watchdog for trickling peers (P8, F-067). Redirects are followed only when each hop passes
the same checks (P5). Errors name a closed rule and ``https://host:port`` only (P9).
"""

from __future__ import annotations

import base64
import contextlib
import http.client
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final, Literal, cast
from urllib.parse import urljoin, urlsplit

from outbound.policy import IPAddress, Policy, forbidden, parse_address

Resolver = Callable[[str, int], list[str]]
Clock = Callable[[], float]

Rule = Literal[
    "malformed-url",
    "scheme-not-https",
    "userinfo-not-allowed",
    "not-allowlisted",
    "unavailable:resolution",
    "forbidden-address",
    "unavailable:deadline",
    "unavailable:connect",
    "unavailable:timeout",
    "unavailable:protocol",
    "proxy-refused",
    "tls-verification-failed",
    "redirect-without-location",
    "too-many-redirects",
    "response-too-large",
]
REDIRECT_STATUSES: Final = frozenset({301, 302, 303, 307, 308})


class OutboundError(Exception):
    """A refused or failed outbound request. ``str`` carries no path, query or secret."""

    def __init__(self, rule: Rule, destination: str) -> None:
        super().__init__(f"outbound refused: {rule} ({destination})")
        self.rule: Rule = rule
        self.destination = destination


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    destination: str  # https://host:port of the final hop


@dataclass
class Trace:
    """Observations for tests and evidence: what was resolved, dialled and tunnelled."""

    resolutions: list[str] = field(default_factory=list)
    dialled: list[tuple[str, int]] = field(default_factory=list)
    tunnels: list[str] = field(default_factory=list)


def system_resolver(host: str, port: int) -> list[str]:
    """Production resolver. Tests inject their own; the client never reads proxy variables."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def redacted(host: str | None, port: int | None) -> str:
    return f"https://{host or '?'}:{port or 443}"


class Deadline:
    """One monotonic deadline for a whole fetch (P8, F-067)."""

    def __init__(self, seconds: float, clock: Clock) -> None:
        self._clock = clock
        self._end = clock() + seconds

    def left(self, where: str) -> float:
        remaining = self._end - self._clock()
        if remaining <= 0:
            raise OutboundError("unavailable:deadline", where)
        return remaining

    def passed(self) -> bool:
        return self._end - self._clock() <= 0


class _Watchdog:
    """Shuts the socket down when the deadline passes, interrupting a blocked read."""

    def __init__(self, sock: socket.socket, seconds: float) -> None:
        self.fired = False
        self._sock: socket.socket = sock
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def watch(self, sock: socket.socket) -> None:
        """Follow the socket that owns the descriptor now (``wrap_socket`` detaches the old)."""
        self._sock = sock

    def _fire(self) -> None:
        self.fired = True
        # The plain socket method: ends the descriptor without touching TLS state.
        with contextlib.suppress(OSError):
            socket.socket.shutdown(self._sock, socket.SHUT_RDWR)

    def cancel(self) -> None:
        self._timer.cancel()


def _resolve(resolver: Resolver, host: str, port: int, deadline: Deadline, where: str) -> list[str]:
    """Run the resolver under the deadline; a stalled lookup is abandoned, not awaited."""
    outcome: list[object] = []

    def run() -> None:
        try:
            outcome.append(resolver(host, port))
        except BaseException as exc:  # handed back to the caller's thread
            outcome.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(deadline.left(where))
    if not outcome:
        raise OutboundError("unavailable:deadline", where)
    result = outcome[0]
    if isinstance(result, OSError):
        raise OutboundError("unavailable:resolution", where)
    if isinstance(result, BaseException):
        raise result
    return cast(list[str], result)


def check_destination(
    policy: Policy,
    url: str,
    resolver: Resolver,
    trace: Trace,
    deadline: Deadline,
) -> tuple[str, int, IPAddress, str]:
    """P1-P4 for one hop: returns host, port, the single pinned address and the target."""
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
    answers = _resolve(resolver, host, port, deadline, where)
    if not answers:
        raise OutboundError("unavailable:resolution", where)
    addresses = [parse_address(answer) for answer in answers]
    for address in addresses:
        if forbidden(address) and not policy.authorises(host, address):
            raise OutboundError("forbidden-address", where)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return host, port, addresses[0], target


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


def _dial(
    policy: Policy, host: str, port: int, address: IPAddress, trace: Trace, deadline: Deadline
) -> socket.socket:
    """Connect to the pinned address, directly or through the configured CONNECT proxy."""
    where = redacted(host, port)
    timeout = min(policy.connect_timeout, deadline.left(where))
    literal = str(address)
    if policy.proxy is None:
        trace.dialled.append((literal, port))
        try:
            return socket.create_connection((literal, port), timeout=timeout)
        except TimeoutError:
            raise OutboundError("unavailable:timeout", where) from None
        except OSError:
            raise OutboundError("unavailable:connect", where) from None
    proxy = policy.proxy
    trace.dialled.append((proxy.address, proxy.port))
    try:
        sock = socket.create_connection((proxy.address, proxy.port), timeout=timeout)
    except OSError:
        raise OutboundError("unavailable:connect", where) from None
    authority = f"[{literal}]:{port}" if address.version == 6 else f"{literal}:{port}"
    trace.tunnels.append(authority)
    request = f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n"
    if proxy.username:
        token = base64.b64encode(f"{proxy.username}:{proxy.password}".encode()).decode()
        request += f"Proxy-Authorization: Basic {token}\r\n"
    try:
        sock.sendall((request + "\r\n").encode("ascii"))
        reply = b""
        while b"\r\n\r\n" not in reply and len(reply) < 8192:
            sock.settimeout(min(policy.read_timeout, deadline.left(where)))
            chunk = sock.recv(1024)
            if not chunk:
                break
            reply += chunk
    except OSError:
        sock.close()
        raise OutboundError("proxy-refused", where) from None
    status = reply.split(b"\r\n", 1)[0].split()
    if len(status) < 2 or status[1] != b"200":
        sock.close()
        raise OutboundError("proxy-refused", where)
    return sock


class _PinnedConnection(http.client.HTTPSConnection):
    """An HTTPS connection over a socket that is already connected and verified."""

    def __init__(self, sock: ssl.SSLSocket, host: str, port: int, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self.sock = sock

    def connect(self) -> None:
        return


def _exchange(
    policy: Policy,
    ctx: ssl.SSLContext,
    host: str,
    port: int,
    address: IPAddress,
    target: str,
    trace: Trace,
    deadline: Deadline,
) -> tuple[int, str | None, bytes]:
    """One hop under the deadline: dial, tunnel, TLS, request, headers, bounded body."""
    where = redacted(host, port)
    watchdog: _Watchdog | None = None
    conn: _PinnedConnection | None = None
    raw: socket.socket | None = None
    tls: ssl.SSLSocket | None = None

    def timeout() -> float:
        return min(policy.read_timeout, deadline.left(where))

    try:
        raw = _dial(policy, host, port, address, trace, deadline)
        watchdog = _Watchdog(raw, deadline.left(where))
        raw.settimeout(timeout())
        tls = ctx.wrap_socket(raw, server_hostname=host, do_handshake_on_connect=False)
        raw = None  # the TLS socket owns the descriptor now
        watchdog.watch(tls)  # before the handshake, so a trickled handshake is bounded too
        tls.do_handshake()
        conn = _PinnedConnection(tls, host, port, timeout())
        host_header = host if port == 443 else f"{host}:{port}"
        conn.request("GET", target, headers={"Host": host_header, "Accept-Encoding": "identity"})
        tls.settimeout(timeout())
        resp = conn.getresponse()
        body = b""
        while not resp.isclosed() and len(body) <= policy.max_body:
            if tls.fileno() != -1:  # http.client closes the socket after a full response
                tls.settimeout(timeout())
            chunk = resp.read(min(16384, policy.max_body + 1 - len(body)))
            if not chunk:
                break
            body += chunk
        return resp.status, resp.getheader("Location"), body
    except ssl.SSLCertVerificationError:
        raise OutboundError("tls-verification-failed", where) from None
    except OutboundError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        if (watchdog is not None and watchdog.fired) or deadline.passed():
            raise OutboundError("unavailable:deadline", where) from None
        if isinstance(exc, TimeoutError):
            raise OutboundError("unavailable:timeout", where) from None
        if conn is None:
            raise OutboundError("unavailable:connect", where) from None
        raise OutboundError("unavailable:protocol", where) from None
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if conn is not None:
            conn.close()  # closes the TLS socket
        elif tls is not None:
            tls.close()
        elif raw is not None:
            raw.close()


def fetch(
    policy: Policy,
    url: str,
    *,
    resolver: Resolver = system_resolver,
    trace: Trace | None = None,
    clock: Clock = time.monotonic,
) -> Response:
    """GET an allowlisted HTTPS URL under the policy. Raises ``OutboundError`` on refusal."""
    trace = trace if trace is not None else Trace()
    deadline = Deadline(policy.deadline, clock)
    ctx = _context(policy)
    for _hop in range(policy.max_redirects + 1):
        host, port, address, target = check_destination(policy, url, resolver, trace, deadline)
        where = redacted(host, port)
        status, location, body = _exchange(
            policy, ctx, host, port, address, target, trace, deadline
        )
        deadline.left(where)  # nothing is returned or followed after the deadline (F-067)
        if len(body) > policy.max_body:
            raise OutboundError("response-too-large", where)
        if status not in REDIRECT_STATUSES:
            return Response(status, body, where)
        if not location:
            raise OutboundError("redirect-without-location", where)
        url = urljoin(url, location)  # every hop is checked again from the top (P5)
    raise OutboundError("too-many-redirects", redacted(urlsplit(url).hostname, None))


def bytes_fetcher(
    policy: Policy, *, resolver: Resolver = system_resolver, clock: Clock = time.monotonic
) -> Callable[[str], bytes]:
    """Adapts ``fetch`` to the connector ``Fetcher`` shape: the body of a 200 response."""

    def get(url: str) -> bytes:
        response = fetch(policy, url, resolver=resolver, clock=clock)
        if response.status != 200:
            raise OutboundError("unavailable:protocol", response.destination)
        return response.body

    return get
