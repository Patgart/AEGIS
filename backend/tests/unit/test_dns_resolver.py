"""ServerResolver against a local in-process DNS server (no network access)."""

from __future__ import annotations

import socket
import threading
from collections.abc import Iterator

import dns.message
import dns.rcode
import dns.rdatatype
import dns.rrset
import pytest

from app.core.config import Settings
from app.domains.resolver import ResolverUnavailable, resolver_for

ZONE = {
    "_aegis-challenge.example.com.": ["aegis-domain-verification=abc", "v=spf1 -all"],
    "_aegis-challenge.split.example.": [("aegis-domain-", "verification=split")],
    "_aegis-challenge.nodata.example.": [],
}


class FakeDnsServer:
    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.queries: list[str] = []
        self.servfail = False
        self._stop = False
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self.sock.settimeout(0.1)
        while not self._stop:
            try:
                data, peer = self.sock.recvfrom(4096)
            except TimeoutError:
                continue
            query = dns.message.from_wire(data)
            question = query.question[0]
            name = question.name.to_text()
            self.queries.append(f"{name} {dns.rdatatype.to_text(question.rdtype)}")
            response = dns.message.make_response(query)
            if self.servfail:
                response.set_rcode(dns.rcode.SERVFAIL)
            elif name not in ZONE:
                response.set_rcode(dns.rcode.NXDOMAIN)
            else:
                values = []
                for value in ZONE[name]:
                    parts = value if isinstance(value, tuple) else (value,)
                    values.append(" ".join(f'"{p}"' for p in parts))
                if values:
                    response.answer.append(dns.rrset.from_text(name, 60, "IN", "TXT", *values))
            self.sock.sendto(response.to_wire(), peer)

    def close(self) -> None:
        self._stop = True
        self._thread.join()
        self.sock.close()


@pytest.fixture
def server() -> Iterator[FakeDnsServer]:
    s = FakeDnsServer()
    yield s
    s.close()


def _resolver(port: int, **overrides: object):  # type: ignore[no-untyped-def]
    values: dict[str, object] = {
        "dns_resolver": "servers",
        "dns_resolver_addresses": "127.0.0.1",
        "dns_resolver_port": port,
        "dns_deadline_seconds": 1.0,
    }
    values.update(overrides)
    return resolver_for(Settings(**values))  # type: ignore[arg-type]


def test_txt_records_are_read_and_strings_concatenated(server: FakeDnsServer) -> None:
    r = _resolver(server.port)
    assert set(r.lookup_txt("_aegis-challenge.example.com").records) == {
        "aegis-domain-verification=abc",
        "v=spf1 -all",
    }
    assert r.lookup_txt("_aegis-challenge.split.example").records == (
        "aegis-domain-verification=split",
    )
    # Only TXT queries are ever sent.
    assert all(q.endswith(" TXT") for q in server.queries)


def test_nxdomain_and_nodata_are_empty_answers(server: FakeDnsServer) -> None:
    r = _resolver(server.port)
    assert r.lookup_txt("_aegis-challenge.missing.example").records == ()
    assert r.lookup_txt("_aegis-challenge.nodata.example").records == ()


def test_servfail_and_timeout_are_unavailable(server: FakeDnsServer) -> None:
    server.servfail = True
    with pytest.raises(ResolverUnavailable):
        _resolver(server.port).lookup_txt("_aegis-challenge.example.com")
    silent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    silent.bind(("127.0.0.1", 0))
    try:
        with pytest.raises(ResolverUnavailable):
            _resolver(silent.getsockname()[1], dns_deadline_seconds=0.3).lookup_txt("x.example")
    finally:
        silent.close()


@pytest.mark.parametrize(
    "overrides",
    [
        {"dns_resolver": "servers"},
        {"dns_resolver": "servers", "dns_resolver_addresses": "resolver.example"},
    ],
)
def test_servers_mode_requires_ip_addresses(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="AEGIS_DNS_RESOLVER"):
        Settings(**overrides)  # type: ignore[arg-type]
