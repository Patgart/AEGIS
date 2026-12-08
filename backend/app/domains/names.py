"""Domain name normalization (docs/api/DOMAINS.md, "Name normalization")."""

from __future__ import annotations

import ipaddress

import idna

CHALLENGE_LABEL = "_aegis-challenge"
# The challenge owner name "_aegis-challenge.<name>" must fit the 253-octet limit
# (RFC 1035, dotted form without the root dot): 253 - len("_aegis-challenge.") = 236.
MAX_NAME_OCTETS = 253 - len(CHALLENGE_LABEL) - 1


class InvalidDomainName(ValueError):
    """The input is not a verifiable fully qualified domain name."""


def normalize(raw: str) -> tuple[str, str]:
    """Return ``(ascii_name, display_name)`` or raise InvalidDomainName.

    Trim, drop one trailing dot, map with UTS 46 (non-transitional) to IDNA 2008
    A-labels in lower case. Reject single labels, IP literals, wildcards, underscores
    and names whose challenge record would exceed the DNS limit.
    """
    name = raw.strip()
    name = name.removesuffix(".")
    if not name or "*" in name:
        raise InvalidDomainName("Enter a fully qualified domain name such as example.com")
    try:
        ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        pass
    else:
        raise InvalidDomainName("IP addresses cannot be verified as domains")
    try:
        ascii_name = idna.encode(name, uts46=True, transitional=False).decode("ascii").lower()
        display = idna.decode(ascii_name)
    except (idna.IDNAError, UnicodeError):
        raise InvalidDomainName("Enter a fully qualified domain name such as example.com") from None
    labels = ascii_name.split(".")
    if len(labels) < 2 or labels[-1].isdigit():
        raise InvalidDomainName("Enter a fully qualified domain name such as example.com")
    if len(ascii_name) > MAX_NAME_OCTETS:
        raise InvalidDomainName("Domain name is too long to verify")
    return ascii_name, display


def challenge_record_name(ascii_name: str) -> str:
    return f"{CHALLENGE_LABEL}.{ascii_name}"
