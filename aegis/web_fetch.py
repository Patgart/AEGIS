"""HTTPS requests to names that come from DNS. Only public addresses are contacted."""

import http.client
import socket
import ssl
from urllib.parse import urlsplit


class FetchError(Exception):
    pass


def fetch(dns, url: str, limit: int, accept: str = "*/*", timeout: float = 8) -> tuple[int, bytes]:
    """GET without following redirects. The address is checked and then used, so it cannot change in between."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443):
        raise FetchError("unsupported address")
    addresses = dns.global_addresses(parts.hostname)
    if not addresses:
        raise FetchError("no public address")
    problem = None
    for address in sorted(addresses, key=lambda a: ":" in a)[:3]:
        try:
            with socket.create_connection((address, 443), timeout=8) as raw:
                with ssl.create_default_context().wrap_socket(raw, server_hostname=parts.hostname) as sock:
                    sock.settimeout(timeout)
                    connection = http.client.HTTPConnection(parts.hostname, timeout=timeout)
                    connection.sock = sock
                    connection.request("GET", parts.path + (f"?{parts.query}" if parts.query else ""),
                                       headers={"Accept": accept, "User-Agent": "AEGIS", "Connection": "close"})
                    response = connection.getresponse()
                    body = response.read(limit + 1)
                    if len(body) > limit:
                        raise FetchError("the answer is too large")
                    return response.status, body
        except (OSError, http.client.HTTPException) as e:
            problem = e
    raise FetchError(str(problem)[:200])
