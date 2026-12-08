from __future__ import annotations

import pytest

from app.domains.names import MAX_NAME_OCTETS, InvalidDomainName, challenge_record_name, normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("example.com", ("example.com", "example.com")),
        (" Example.COM. ", ("example.com", "example.com")),
        ("Bücher.Example", ("xn--bcher-kva.example", "bücher.example")),
        ("xn--bcher-kva.example", ("xn--bcher-kva.example", "bücher.example")),
        ("faß.de", ("xn--fa-hia.de", "faß.de")),  # non-transitional: ß is kept
        ("mail.example.net", ("mail.example.net", "mail.example.net")),
    ],
)
def test_normalization(raw: str, expected: tuple[str, str]) -> None:
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        ".",
        "localhost",
        "*.example.com",
        "a_b.example",
        "1.2.3.4",
        "[::1]",
        "ex..com",
        "example.123",
        "-bad.example",
        "a" * 64 + ".example",
    ],
)
def test_rejections(raw: str) -> None:
    with pytest.raises(InvalidDomainName):
        normalize(raw)


def _name(octets: int) -> str:
    # Labels of 63, joined by dots, ending in ".example", exactly `octets` long.
    tail = ".example"
    body = octets - len(tail)
    labels = []
    while body > 0:
        size = min(63, body)
        labels.append("a" * size)
        body -= size + 1
    name = ".".join(labels)[: octets - len(tail)] + tail
    assert len(name) == octets
    return name


def test_challenge_owner_name_fits_dns_limit_at_the_boundary() -> None:
    assert MAX_NAME_OCTETS == 236
    longest, _ = normalize(_name(236))
    assert len(challenge_record_name(longest)) == 253
    with pytest.raises(InvalidDomainName, match="too long"):
        normalize(_name(237))


def test_boundary_is_checked_after_idna_conversion() -> None:
    # 196 characters of Unicode input become 250 octets once converted to A-labels.
    unicode_label = "ü" * 20  # -> xn--... label of 26 octets
    raw = ".".join([unicode_label] * 9) + ".example"
    assert len(raw) < 236
    with pytest.raises(InvalidDomainName, match="too long"):
        normalize(raw)
