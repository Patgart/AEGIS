"""AC-04: the only outbound operations the application performs are DNS TXT reads.

Static check over app/: network client libraries may be imported only by the resolver
module, and the resolver only ever issues TXT queries (no host resolv.conf, no
search domains). PostgreSQL is reached through SQLAlchemy/psycopg on the internal
Compose network and is not an outbound operation.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import dns.rdatatype
import dns.resolver
import pytest

from app.domains.resolver import ServerResolver

APP = Path(__file__).resolve().parents[2] / "app"
RESOLVER_MODULE = APP / "domains" / "resolver.py"

# Modules that open outbound connections or send mail/HTTP. "dns" is dnspython.
NETWORK_MODULES = (
    "socket",
    "ssl",
    "http.client",
    "urllib.request",
    "urllib3",
    "requests",
    "httpx",
    "aiohttp",
    "smtplib",
    "ftplib",
    "telnetlib",
    "xmlrpc.client",
    "dns",
)


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return found


def _is_network(module: str) -> bool:
    return any(module == m or module.startswith(m + ".") for m in NETWORK_MODULES)


def test_only_the_resolver_module_uses_the_network() -> None:
    offenders = {
        str(path.relative_to(APP)): sorted(m for m in _imports(path) if _is_network(m))
        for path in APP.rglob("*.py")
        if path != RESOLVER_MODULE
    }
    assert {k: v for k, v in offenders.items() if v} == {}
    assert {m for m in _imports(RESOLVER_MODULE) if _is_network(m)} <= {
        "dns.exception",
        "dns.rdatatype",
        "dns.resolver",
    }


def test_resolver_sends_only_txt_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def fake_resolve(self: dns.resolver.Resolver, qname: str, rdtype: object, **kw: Any) -> Any:
        calls.append({"rdtype": rdtype, "search": kw.get("search"), "ns": list(self.nameservers)})
        raise dns.resolver.NXDOMAIN

    monkeypatch.setattr(dns.resolver.Resolver, "resolve", fake_resolve)
    resolver = ServerResolver(["192.0.2.53"], 53, 1.0)
    for name in ("_aegis-challenge.example.com", "_aegis-challenge.xn--bcher-kva.example"):
        assert resolver.lookup_txt(name).records == ()
    assert calls == [
        {"rdtype": dns.rdatatype.TXT, "search": False, "ns": ["192.0.2.53"]},
        {"rdtype": dns.rdatatype.TXT, "search": False, "ns": ["192.0.2.53"]},
    ]
