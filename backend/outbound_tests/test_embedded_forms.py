# SPDX-License-Identifier: AGPL-3.0-only
"""PO-030 F-141: an address in an embedded IPv4 form is judged by its inner address, and a
range in such a form cannot be authorised (client side; the admin side is tested on PostgreSQL)."""

from __future__ import annotations

import pytest

from outbound.policy import Policy, allow, forbidden, network, parse_address


@pytest.mark.parametrize(
    "text",
    [
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "64:ff9b::7f00:1",
        "::7f00:1",
        "::ffff:10.0.0.5",
    ],
)
def test_embedded_loopback_metadata_and_private_forms_are_forbidden(text: str) -> None:
    assert forbidden(parse_address(text))


def test_an_embedded_range_cannot_be_authorised() -> None:
    with pytest.raises(ValueError, match="embedded"):
        Policy(
            allow=allow("svc.example.test"),
            authorised={("svc.example.test", 443): (network("::ffff:10.0.0.0/104"),)},
            ca_file="ca.pem",
        )


def test_a_mapped_loopback_is_not_authorised_by_a_plain_range() -> None:
    policy = Policy(
        allow=allow("svc.example.test"),
        authorised={("svc.example.test", 443): (network("2001:db8::/32"),)},
        ca_file="ca.pem",
    )
    assert not policy.authorises("svc.example.test", 443, parse_address("::ffff:127.0.0.1"))


def test_ipv6_loopback_can_still_be_authorised_for_a_fixture() -> None:
    """::1 sits inside ::/96 but is the IPv6 loopback, not an embedded form (F-117 fixtures)."""
    policy = Policy(
        allow=allow("svc.example.test"),
        authorised={("svc.example.test", 443): (network("::1/128"),)},
        ca_file="ca.pem",
    )
    assert policy.authorises("svc.example.test", 443, parse_address("::1"))
