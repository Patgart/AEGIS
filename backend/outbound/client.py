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
from urllib.parse import SplitResult, urljoin, urlsplit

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


RULE_NAMES: Final[frozenset[str]] = frozenset(
    {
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
    }
)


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


class ResolverSlots:
    """A bounded pool of lookup threads, shared across fetches (process-wide by default).

    A stalled ``getaddrinfo`` cannot be cancelled, so its thread holds a slot until the resolver
    returns, even after the deadline has abandoned it. When every slot is taken, a new lookup is
    refused at once with ``unavailable:resolution`` and the resolver is not called.
    """

    def __init__(self, size: int) -> None:
        if size < 1:
            raise ValueError("a resolver pool needs at least one slot")
        self.size = size
        self._free = threading.BoundedSemaphore(size)

    def take(self) -> bool:
        return self._free.acquire(blocking=False)

    def give_back(self) -> None:
        self._free.release()


DEFAULT_RESOLVER_SLOTS: Final = ResolverSlots(4)


def _resolve(
    resolver: Resolver,
    host: str,
    port: int,
    deadline: Deadline,
    where: str,
    slots: ResolverSlots,
) -> list[str]:
    """Run the resolver under the deadline; a stalled lookup is abandoned, not awaited."""
    if not slots.take():  # every lookup thread is busy: refuse without calling the resolver
        raise OutboundError("unavailable:resolution", where)
    outcome: list[object] = []

    def run() -> None:
        try:
            outcome.append(resolver(host, port))
        except BaseException as exc:  # handed back to the caller's thread
            outcome.append(exc)
        finally:
            slots.give_back()

    worker = threading.Thread(target=run, daemon=True)
    try:
        worker.start()
    except RuntimeError:
        slots.give_back()
        raise OutboundError("unavailable:resolution", where) from None
    worker.join(deadline.left(where))
    if not outcome:
        raise OutboundError("unavailable:deadline", where)
    result = outcome[0]
    if isinstance(result, BaseException):  # F-114: no original error object leaves here
        raise OutboundError("unavailable:resolution", where) from None
    return cast(list[str], result)


def _parse_answers(answers: list[str]) -> list[IPAddress] | None:
    """Parses every answer; None if any is not an address. No exception leaves this function."""
    parsed: list[IPAddress] = []
    for answer in answers:
        try:
            parsed.append(parse_address(answer))
        except ValueError:
            return None
    return parsed


def _split(url: str) -> tuple[SplitResult | None, int]:
    """Splits the URL and reads its port; (None, 0) if either is malformed (F-114)."""
    try:
        parts = urlsplit(url)
        return parts, parts.port or 443
    except ValueError:
        return None, 0


def _join(url: str, location: str) -> str | None:
    """Resolves a Location against the URL; None if it cannot be parsed (F-114)."""
    try:
        return urljoin(url, location)
    except ValueError:
        return None


def check_destination(
    policy: Policy,
    url: str,
    resolver: Resolver,
    trace: Trace,
    deadline: Deadline,
    slots: ResolverSlots = DEFAULT_RESOLVER_SLOTS,
) -> tuple[str, int, IPAddress, str]:
    """P1-P4 for one hop: returns host, port, the single pinned address and the target."""
    if not url.isascii():  # F-114: non-ASCII input never reaches an error or a request line
        raise OutboundError("malformed-url", "https://?:?")
    parts, port = _split(url)
    if parts is None:
        raise OutboundError("malformed-url", "https://?:?")
    host = (parts.hostname or "").rstrip(".").lower()
    where = redacted(host, port)
    if parts.scheme != "https":
        raise OutboundError("scheme-not-https", where)
    if parts.username is not None or parts.password is not None:
        raise OutboundError("userinfo-not-allowed", where)
    if port not in policy.allow.get(host, frozenset()):
        raise OutboundError("not-allowlisted", where)
    trace.resolutions.append(host)
    answers = _resolve(resolver, host, port, deadline, where, slots)
    if not answers:
        raise OutboundError("unavailable:resolution", where)
    addresses = _parse_answers(answers)
    if addresses is None:  # F-114: an unparsable answer is a resolution failure
        raise OutboundError("unavailable:resolution", where)
    for address in addresses:
        if forbidden(address) and not policy.authorises(host, port, address):
            raise OutboundError("forbidden-address", where)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return host, port, addresses[0], target


def _context(policy: Policy) -> ssl.SSLContext:
    """TLS context from the explicit bundle only. Environment variables (SSLKEYLOGFILE,
    SSL_CERT_FILE) have no effect: no key log, and no default store is loaded (F-116)."""
    # SSLContext() itself reads no environment; only create_default_context honours SSLKEYLOGFILE.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=policy.ca_file)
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

    def __init__(
        self, sock: ssl.SSLSocket, host: str, port: int, timeout: float, ctx: ssl.SSLContext
    ) -> None:
        # Passing the context stops http.client building its own default one (F-116).
        super().__init__(host, port, timeout=timeout, context=ctx)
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
        conn = _PinnedConnection(tls, host, port, timeout(), ctx)
        host_header = host if port == 443 else f"{host}:{port}"
        conn.request("GET", target, headers={"Host": host_header, "Accept-Encoding": "identity"})
        tls.settimeout(timeout())
        resp = conn.getresponse()
        # F-138: conflicting Content-Length values make the length unknown; refuse them.
        lengths = {value.strip() for value in (resp.headers.get_all("Content-Length") or [])}
        if len(lengths) > 1 or any("," in value for value in lengths):
            raise OutboundError("unavailable:protocol", where)
        body = b""
        while not resp.isclosed() and len(body) <= policy.max_body:
            if tls.fileno() != -1:  # http.client closes the socket after a full response
                tls.settimeout(timeout())
            chunk = resp.read(min(16384, policy.max_body + 1 - len(body)))
            if not chunk:
                break
            body += chunk
        if len(body) <= policy.max_body:
            if resp.length:  # F-115: closed before the declared length
                raise OutboundError("unavailable:protocol", where)
            # F-131: no declared length and no chunking means the body ends at a close, which
            # cannot be told from a truncated body here. Refused (204, 304, 1xx have no body).
            no_body = resp.status in (204, 304) or resp.status < 200
            if resp.length is None and not resp.chunked and not no_body:
                raise OutboundError("unavailable:protocol", where)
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
    slots: ResolverSlots = DEFAULT_RESOLVER_SLOTS,
) -> Response:
    """GET an allowlisted HTTPS URL under the policy. Raises ``OutboundError`` on refusal."""
    trace = trace if trace is not None else Trace()
    deadline = Deadline(policy.deadline, clock)
    ctx = _context(policy)
    for _hop in range(policy.max_redirects + 1):
        host, port, address, target = check_destination(
            policy, url, resolver, trace, deadline, slots
        )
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
        joined = _join(url, location)  # every hop is checked again from the top (P5)
        if joined is None:  # F-114: a malformed Location
            raise OutboundError("malformed-url", where)
        url = joined
    raise OutboundError("too-many-redirects", redacted(urlsplit(url).hostname, None))


def bytes_fetcher(
    policy: Policy,
    *,
    resolver: Resolver = system_resolver,
    clock: Clock = time.monotonic,
    slots: ResolverSlots = DEFAULT_RESOLVER_SLOTS,
) -> Callable[[str], bytes]:
    """Adapts ``fetch`` to the connector ``Fetcher`` shape: the body of a 200 response."""

    def get(url: str) -> bytes:
        response = fetch(policy, url, resolver=resolver, clock=clock, slots=slots)
        if response.status != 200:
            raise OutboundError("unavailable:protocol", response.destination)
        return response.body

    return get
