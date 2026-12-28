"""DNS lookups that keep 'does not exist' apart from 'could not find out'."""

import ipaddress
import re
from dataclasses import dataclass, field

import dns.exception
import dns.flags
import dns.message
import dns.name
import dns.query
import dns.rcode
import dns.rdataclass
import dns.rdatatype
import dns.resolver
from publicsuffixlist import PublicSuffixList

LABEL = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")
ICANN = PublicSuffixList(only_icann=True, accept_unknown=False)  # None for internal endings such as .local
ALL_SUFFIXES = PublicSuffixList()


def clean_domain(text: str) -> str:
    """Return the lower-case ASCII form or raise ValueError."""
    name = text.strip().rstrip(".").lower()
    if not name.isascii():
        try:
            name = name.encode("idna").decode()
        except UnicodeError as e:
            raise ValueError("This is not a valid domain name.") from e
    labels = name.split(".")
    if len(name) > 253 or len(labels) < 2 or not all(LABEL.fullmatch(x) for x in labels) or labels[-1].isdigit():
        raise ValueError("This is not a valid domain name.")
    return name


def is_name(text: str) -> bool:
    try:
        return clean_domain(text) == text
    except ValueError:
        return False


def registrable(name: str) -> str | None:
    """The domain somebody would register, for example example.co.uk for a.b.example.co.uk."""
    return ICANN.privatesuffix(name)


def within(name: str, domain: str) -> bool:
    return name == domain or name.endswith("." + domain)


@dataclass
class Answer:
    status: str  # ok, nodata, nxdomain, error
    values: list = field(default_factory=list)
    target: str = ""  # the name that finally answered, after all aliases
    error: str = ""
    rrset: object = None
    rrsig: object = None

    @property
    def known(self):
        return self.status != "error"


class Dns:
    """One instance per pass: every question is asked once."""

    def __init__(self, servers=(), port=53, timeout=3.0):
        self.servers = list(servers) or self._system_servers()
        self.port, self.timeout, self.cache = port, timeout, {}

    @staticmethod
    def _system_servers():
        try:
            return [s for s in dns.resolver.Resolver().nameservers if isinstance(s, str)]
        except dns.exception.DNSException:
            return []

    def get(self, name: str, kind: str) -> Answer:
        key = (name.lower().rstrip("."), kind)
        if key not in self.cache:
            self.cache[key] = self._get(*key)
        return self.cache[key]

    def _get(self, name, kind):
        target = name
        for _ in range(8):
            try:
                response = self._ask(target, kind)
            except (dns.exception.DNSException, OSError, ValueError) as e:
                return Answer("error", target=target, error=type(e).__name__)
            code = response.rcode()
            if code not in (dns.rcode.NOERROR, dns.rcode.NXDOMAIN):
                return Answer("error", target=target, error=dns.rcode.to_text(code))
            before = target
            aliases = {r.name.to_text(True).lower(): r[0].target.to_text(True).lower()
                       for r in response.answer if r.rdtype == dns.rdatatype.CNAME}
            while kind != "CNAME" and target in aliases and len(aliases) > 0:
                target = aliases.pop(target)
            owner = dns.name.from_text(target)
            rdtype = dns.rdatatype.from_text(kind)
            rrset = response.get_rrset(response.answer, owner, dns.rdataclass.IN, rdtype)
            if rrset:
                rrsig = response.get_rrset(response.answer, owner, dns.rdataclass.IN, dns.rdatatype.RRSIG, rdtype)
                return Answer("ok", self._texts(rrset, kind), target, rrset=rrset, rrsig=rrsig)
            if code == dns.rcode.NXDOMAIN:
                return Answer("nxdomain", target=target)
            if target == before:
                return Answer("nodata", target=target)
        return Answer("error", target=target, error="too many aliases")

    def _ask(self, name, kind):
        query = dns.message.make_query(name, kind, want_dnssec=True, payload=1232)
        query.flags |= dns.flags.CD  # signatures are checked here, so that a broken one can be explained
        problem, answer = dns.exception.Timeout(), None
        for server in self.servers * 2:
            try:
                answer, _ = dns.query.udp_with_fallback(query, server, self.timeout, self.port)
                if answer.rcode() in (dns.rcode.NOERROR, dns.rcode.NXDOMAIN):
                    return answer
            except (dns.exception.DNSException, OSError) as e:
                problem = e
        if answer is not None:
            return answer
        raise problem

    @staticmethod
    def _texts(rrset, kind):
        if kind == "TXT":
            return sorted(b"".join(r.strings).decode("utf-8", "replace") for r in rrset)
        if kind == "MX":
            return [f"{r.preference} {r.exchange.to_text(True).lower() or '.'}"
                    for r in sorted(rrset, key=lambda r: (r.preference, r.exchange))]
        if kind in ("NS", "CNAME", "PTR"):
            return sorted(r.target.to_text(True).lower() for r in rrset)
        return sorted(r.to_text() for r in rrset)

    def addresses(self, name) -> tuple[list[str], bool]:
        """(addresses, certain)"""
        a, aaaa = self.get(name, "A"), self.get(name, "AAAA")
        return a.values + aaaa.values, a.known and aaaa.known

    def global_addresses(self, name) -> list[str]:
        return [x for x in self.addresses(name)[0] if ipaddress.ip_address(x).is_global]
