"""A snapshot of the public mail records of one domain. Scheduled monitoring comes in step 3."""

import re

import dns.exception
import dns.resolver

LABEL = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")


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


def _lookup(resolver, name, kind):
    """Return (values, error). An answer of 'does not exist' is an empty list without an error."""
    try:
        answer = resolver.resolve(name, kind)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return [], None
    except dns.exception.DNSException as e:
        return [], type(e).__name__
    if kind == "TXT":
        return [b"".join(r.strings).decode("utf-8", "replace") for r in answer], None
    return sorted(r.to_text() for r in answer), None


def snapshot(domain: str) -> dict:
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 6
    result = {}
    for key, name, kind, prefix in (
        ("dmarc", f"_dmarc.{domain}", "TXT", "v=dmarc1"),
        ("spf", domain, "TXT", "v=spf1"),
        ("mx", domain, "MX", None),
    ):
        values, error = _lookup(resolver, name, kind)
        if prefix:
            values = [v for v in values if v.strip().lower().startswith(prefix)]
        result[key] = {"values": values, "error": error}
    return result
