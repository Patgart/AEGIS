# SPDX-License-Identifier: AGPL-3.0-only
"""D7 proxy peer verification and the effective Caddy configuration guard
(COORD-20261222-PO-021, DEC-029 D7; isolated profile only).

Unit level: ``identity.edge`` (peer and subnet parsing, the deterministic edge plan with
collision refusal, the adapted-configuration guard on Caddy JSON shapes as ``caddy adapt``
produces them; the live adapt and Compose runs are in ``identity_tests/proxy_peer.py``).
View level: every credential and session operation from a TCP peer other than the configured
Caddy is refused like unavailable identity (503, ``getCurrentSession`` 401, sign-out still
works) before the header is read, with no admission slot, event, context or session change;
the configured peer per family (IPv4, IPv6, IPv4-mapped) is accepted; readiness counts the
unexpected peers.
"""

from __future__ import annotations

import copy
import ipaddress
from typing import Any

import pytest
from django.test import override_settings
from pytest_django import Settings

from identity import boundary, edge
from identity.models import SecurityEvent, SessionRecord
from identity_tests.conftest import Clock
from identity_tests.support import Admin, Browser, parity_errors
from identity_tests.test_boundary import attempt_rows, enrolled, seed_keys, sign_in  # noqa: F401

pytestmark_db = pytest.mark.django_db(transaction=True)
WRONG = "not-the-password-" + "x" * 8

# --- identity.edge: peers and subnets -------------------------------------------------------


@pytest.mark.parametrize(
    ("peers", "subnets", "ok"),
    [
        ("172.31.0.2", "172.31.0.0/24", True),
        ("172.31.0.2 fd00:ae1::2", "172.31.0.0/24 fd00:ae1::/64", True),
        ("fd00:ae1::2", "fd00:ae1::/64", True),
        ("172.31.0.2,fd00:ae1::2", "fd00:ae1::/64,172.31.0.0/24", True),
        ("172.31.0.2", "172.31.0.0/24 fd00:ae1::/64", False),  # IPv6 enabled, no IPv6 peer
        ("172.31.0.2 fd00:ae1::2", "172.31.0.0/24", False),  # IPv6 peer without subnet
        ("172.31.1.2", "172.31.0.0/24", False),  # outside the subnet
        ("172.31.0.0", "172.31.0.0/24", False),  # network address
        ("172.31.0.255", "172.31.0.0/24", False),  # broadcast
        ("172.31.0.2 172.31.0.3", "172.31.0.0/24", False),  # two IPv4 peers
        ("172.31.0.2/32", "172.31.0.0/24", False),  # a network, not an address
        ("172.031.0.2", "172.31.0.0/24", False),  # not canonical
        ("FD00:AE1::2", "fd00:ae1::/64", False),  # not canonical
        ("::ffff:172.31.0.2", "172.31.0.0/24", False),  # mapped
        ("fe80::2%eth0", "fe80::/64", False),  # zone
        ("0.0.0.0", "172.31.0.0/24", False),  # noqa: S104 - an invalid peer, not a bind
        ("", "172.31.0.0/24", False),
        ("172.31.0.2", "", False),
        ("172.31.0.2", "172.31.0.0/15", False),  # wider than /16
        ("172.31.0.2", "172.31.0.0/30", False),  # narrower than /29
        ("8.8.8.2", "8.8.8.0/24", False),  # not private
        ("172.31.0.2", "172.31.0.1/24", False),  # host bits set
        ("172.31.0.2", "172.31.0.0/24 172.31.1.0/24", False),  # two IPv4 subnets
        ("\uff11\uff17\uff12.31.0.2", "172.31.0.0/24", False),  # full-width digits
    ],
)
def test_peer_configuration(peers: str, subnets: str, ok: bool) -> None:
    def load() -> None:
        edge.validate(edge.parse_peers(peers), edge.parse_subnets(subnets))

    if ok:
        load()
    else:
        with pytest.raises(edge.EdgeError):
            load()


def test_start_up_refuses_an_invalid_peer_configuration() -> None:
    from identity_tests.test_boundary import Conf

    base = {"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "peer"}
    for extra in (
        {"AEGIS_PROXY_PEERS": "172.31.1.2", "AEGIS_PROXY_EDGE_SUBNETS": "172.31.0.0/24"},
        {"AEGIS_PROXY_PEERS": "172.31.0.2"},  # subnet missing
        {"AEGIS_PROXY_EDGE_SUBNETS": "172.31.0.0/24"},  # peer missing
    ):
        with pytest.raises(boundary.BoundaryConfigurationError):
            boundary.load(Conf(**base, **extra))
    unconfigured = boundary.load(Conf(**base))
    assert (unconfigured.available, unconfigured.reason) == (False, "proxy peer not configured")


@pytest.mark.parametrize(
    ("remote", "ok"),
    [
        ("172.31.0.2", True),
        ("fd00:ae1::2", True),
        ("::ffff:172.31.0.2", True),  # dual-stack socket: the same IPv4 peer
        ("fd00:ae1:0::2", True),  # non-canonical text of the same address (gunicorn passes text)
        ("172.31.0.3", False),
        ("fd00:ae1::3", False),
        ("127.0.0.1", False),
        ("", False),
        (None, False),
        (" 172.31.0.2", False),
        ("172.31.0.2:443", False),
        ("fd00:ae1::2%eth0", False),
    ],
)
def test_peer_matches_exactly(remote: Any, ok: bool) -> None:
    peers = edge.parse_peers("172.31.0.2 fd00:ae1::2")
    assert edge.peer_matches(remote, peers) is ok


# --- identity.edge: plan ---------------------------------------------------------------------


def test_plan_is_deterministic_and_keeps_fixed_addresses_out_of_the_dynamic_range() -> None:
    first = edge.plan(["172.30.42.0/24", "fd00:a:e:42::/64"])
    again = edge.plan(["fd00:a:e:42::/64", "172.30.42.0/24"][::-1])
    assert first == again
    assert first.env() == {
        "AEGIS_PROXY_PEERS": "172.30.42.2 fd00:a:e:42::2",
        "AEGIS_PROXY_EDGE_SUBNETS": "172.30.42.0/24 fd00:a:e:42::/64",
    }
    assert first.ipam() == [
        {"subnet": "172.30.42.0/24", "ip_range": "172.30.42.128/25", "gateway": "172.30.42.1"},
        {
            "subnet": "fd00:a:e:42::/64",
            "ip_range": "fd00:a:e:42:8000::/65",
            "gateway": "fd00:a:e:42::1",
        },
    ]
    assert first.addresses() == {"ipv4_address": "172.30.42.2", "ipv6_address": "fd00:a:e:42::2"}
    smallest = edge.plan(["172.30.42.0/29"])
    assert smallest.families[0].ip_range == ipaddress.ip_network("172.30.42.4/30")


@pytest.mark.parametrize(
    ("subnets", "taken"),
    [
        (["172.30.42.0/24"], ["172.30.0.0/16"]),  # inside a network in use
        (["172.30.42.0/24"], ["172.30.42.128/25"]),  # overlaps part of it
        (["172.30.42.0/24", "fd00:a:e:42::/64"], ["fd00:a:e::/48"]),  # IPv6 collision
        (["172.30.42.0/24"], ["not-a-network"]),
        (["8.8.8.0/24"], []),
        (["172.30.42.0/30"], []),
        (["172.30.42.0/24", "172.30.43.0/24"], []),
    ],
)
def test_plan_refuses_collisions_and_invalid_subnets(subnets: list[str], taken: list[str]) -> None:
    with pytest.raises(edge.EdgeError):
        edge.plan(subnets, taken)


def test_plan_ignores_networks_of_the_other_family() -> None:
    assert edge.plan(["172.30.42.0/24"], ["fd00::/8", "10.0.0.0/8"]).families


# --- identity.edge: adapted configuration guard ----------------------------------------------


def proxy(**headers: Any) -> dict[str, Any]:
    node: dict[str, Any] = {"handler": "reverse_proxy", "upstreams": [{"dial": "app:8000"}]}
    if headers:
        node["headers"] = {"request": headers}
    return node


GOOD_SET = {"set": {"X-Aegis-Client-Ip": ["{http.vars.client_ip}"]}}


def adapted(*handlers: dict[str, Any], server: dict[str, Any] | None = None) -> dict[str, Any]:
    routes = [{"handle": [{"handler": "subroute", "routes": [{"handle": [h]} for h in handlers]}]}]
    return {
        "apps": {
            "http": {"servers": {"srv0": {"listen": [":443"], "routes": routes, **(server or {})}}}
        }
    }


RELAY = {
    "trusted_proxies": {"source": "static", "ranges": ["172.30.1.10/32"]},
    "trusted_proxies_strict": 1,
}


def check(config: dict[str, Any], mode: str = "integrated") -> list[str]:
    relay = ["172.30.1.10/32"] if mode == "relay" else []
    return edge.check_adapted(config, mode=mode, upstreams=["app:8000"], relay_ranges=relay)


def test_guard_accepts_the_rendered_shapes() -> None:
    assert check(adapted(proxy(**GOOD_SET))) == []
    assert check(adapted(proxy(**GOOD_SET), proxy(**GOOD_SET, delete=["X-Real-IP"]))) == []
    assert check(adapted(proxy(**GOOD_SET), server=RELAY), "relay") == []
    lower = {"set": {"x-aegis-client-ip": ["{http.vars.client_ip}"]}}
    assert check(adapted(proxy(**lower))) == []


@pytest.mark.parametrize(
    "config",
    [
        adapted(proxy()),  # no overwrite (N2)
        adapted(proxy(**GOOD_SET), proxy()),  # one route without it
        adapted(proxy(set={"X-Aegis-Client-Ip": ["{http.request.header.X-Forwarded-For}"]})),
        adapted(proxy(set={"X-Aegis-Client-Ip": ["{http.vars.client_ip}", "x"]})),
        adapted(proxy(**GOOD_SET, add={"X-Aegis-Client-Ip": ["192.0.2.1"]})),  # extra
        adapted(proxy(**GOOD_SET, delete=["X-Aegis-Client-Ip"])),
        adapted(proxy(add={"X-Aegis-Client-Ip": ["{http.vars.client_ip}"]})),  # add, not set
        adapted(proxy(**GOOD_SET), {"handler": "headers", "request": GOOD_SET}),
        adapted(
            proxy(**GOOD_SET),
            {"handler": "headers", "request": {"delete": ["x-aegis-client-ip"]}},
        ),
        adapted({**proxy(**GOOD_SET), "upstreams": [{"dial": "other:8000"}]}),  # other upstream
        adapted({**proxy(**GOOD_SET), "upstreams": []}),
        adapted({**proxy(**GOOD_SET), "dynamic_upstreams": {"source": "a"}}),
        adapted(),  # no route to the app at all
        adapted(proxy(**GOOD_SET), server=RELAY),  # integrated mode trusts no proxy
        adapted(proxy(**GOOD_SET), server={"client_ip_headers": ["X-Real-IP"]}),
        {"apps": {}},
    ],
)
def test_guard_refuses_integrated(config: dict[str, Any]) -> None:
    assert check(config) != []


@pytest.mark.parametrize(
    "server",
    [
        {},  # no trusted_proxies
        {**RELAY, "trusted_proxies_strict": 0},
        {"trusted_proxies": RELAY["trusted_proxies"]},  # strict missing
        {**RELAY, "trusted_proxies": {"source": "static", "ranges": ["172.30.1.0/24"]}},  # wider
        {
            **RELAY,
            "trusted_proxies": {"source": "static", "ranges": ["172.30.1.10/32", "10.0.0.0/8"]},
        },
        {**RELAY, "trusted_proxies": {"source": "cloudflare"}},
        {**RELAY, "client_ip_headers": ["CF-Connecting-IP"]},
    ],
)
def test_guard_refuses_relay(server: dict[str, Any]) -> None:
    assert check(adapted(proxy(**GOOD_SET), server=server), "relay") != []


def test_guard_finds_handlers_in_error_routes() -> None:
    config = adapted(proxy(**GOOD_SET))
    errors = copy.deepcopy(config)
    errors["apps"]["http"]["servers"]["srv0"]["errors"] = {"routes": [{"handle": [proxy()]}]}
    assert check(errors) != []


# --- views ----------------------------------------------------------------------------------


@pytestmark_db
def test_wrong_peer_is_refused_before_the_header_is_read(
    enrolled: Admin,  # noqa: F811 - the fixture imported above
    view_clock: Clock,
    client: Any,
) -> None:
    browser = Browser("192.0.2.5")
    assert sign_in(browser, enrolled, view_clock).json()["next"] == "done"
    seed_keys(view_clock, ["192.0.2.6", "192.0.2.5"], ["a", enrolled.username])
    before = attempt_rows()
    sessions = list(SessionRecord.objects.values_list("id", "last_seen_at"))
    events = SecurityEvent.objects.count()
    for remote in ("172.31.0.3", "172.31.0.1", "127.0.0.1", "192.0.2.6", "fd00::2", ""):
        other = Browser("192.0.2.6", REMOTE_ADDR=remote)
        hijack = Browser("192.0.2.5", REMOTE_ADDR=remote)
        hijack.client.cookies = browser.client.cookies
        calls = [
            (other, "post", "/api/v1/setup/token", {"token": "x" * 43}),
            (other, "post", "/api/v1/setup/complete", {}),
            (other, "post", "/api/v1/session", {"username": "a", "password": WRONG}),
            (other, "post", "/api/v1/session/second_factor", {"totp_code": "123456"}),
            (hijack, "post", "/api/v1/session/totp", None),
            (hijack, "post", "/api/v1/session/totp/confirm", {"totp_code": "123456"}),
        ]
        for who, method, path, body in calls:
            response = who.send(method.upper(), path, body)
            assert response.status_code == 503, (remote, path)
            assert response.json()["code"] == "identity-unavailable"
            assert parity_errors(path, method, response) == []
        current = hijack.get("/api/v1/session")
        assert current.status_code == 401
        assert parity_errors("/api/v1/session", "get", current) == []
    assert attempt_rows() == before  # no slot, no context, no streak
    assert SecurityEvent.objects.count() == events
    assert list(SessionRecord.objects.values_list("id", "last_seen_at")) == sessions
    ready = client.get("/readyz").json()["identity"]
    assert ready["state"] == "available"
    assert ready["unexpected_peer_requests"] >= 6 * 7
    assert browser.get("/api/v1/session").status_code == 200  # the genuine peer still works


@pytestmark_db
def test_sign_out_from_a_wrong_peer_records_no_client_address(
    enrolled: Admin,  # noqa: F811 - the fixture imported above
    view_clock: Clock,
) -> None:
    browser = Browser("192.0.2.5")
    assert sign_in(browser, enrolled, view_clock).json()["next"] == "done"
    rogue = Browser("198.51.100.9", REMOTE_ADDR="172.31.0.77")
    rogue.client.cookies = browser.client.cookies
    assert rogue.send("DELETE", "/api/v1/session").status_code == 204  # sign-out never refused
    assert not SessionRecord.objects.exists()
    event = SecurityEvent.objects.order_by("-id").first()
    assert event is not None
    assert event.client_address is None  # the forged header was not used


@pytestmark_db
@pytest.mark.parametrize(
    ("peers", "subnets", "remote"),
    [
        ("172.31.0.2 fd00:ae1::2", "172.31.0.0/24 fd00:ae1::/64", "fd00:ae1::2"),
        ("172.31.0.2 fd00:ae1::2", "172.31.0.0/24 fd00:ae1::/64", "172.31.0.2"),
        ("172.31.0.2 fd00:ae1::2", "172.31.0.0/24 fd00:ae1::/64", "::ffff:172.31.0.2"),
        ("fd00:ae1::2", "fd00:ae1::/64", "fd00:ae1::2"),
    ],
)
def test_configured_peer_per_family_is_accepted(
    view_clock: Clock, settings: Settings, peers: str, subnets: str, remote: str
) -> None:
    settings.AEGIS_PROXY_PEERS = peers
    settings.AEGIS_PROXY_EDGE_SUBNETS = subnets
    response = Browser("2001:db8::44", REMOTE_ADDR=remote).send(
        "POST", "/api/v1/session", {"username": "nobody", "password": WRONG}
    )
    assert response.status_code == 401
    event = SecurityEvent.objects.order_by("-id").first()
    assert event is not None
    assert event.client_address == "2001:db8::44"


@pytestmark_db
def test_ipv6_peer_does_not_admit_the_ipv4_neighbour(view_clock: Clock) -> None:
    with override_settings(
        AEGIS_PROXY_PEERS="fd00:ae1::2", AEGIS_PROXY_EDGE_SUBNETS="fd00:ae1::/64"
    ):
        response = Browser("192.0.2.9").send(  # REMOTE_ADDR 172.31.0.2: not the IPv6 peer
            "POST", "/api/v1/session", {"username": "nobody", "password": WRONG}
        )
        assert response.status_code == 503
    assert not SecurityEvent.objects.exists()


@pytestmark_db
def test_unconfigured_peer_makes_identity_unavailable(
    settings: Settings, client: Any, view_clock: Clock
) -> None:
    settings.AEGIS_PROXY_PEERS = None
    settings.AEGIS_PROXY_EDGE_SUBNETS = None
    response = Browser("192.0.2.9").send(
        "POST", "/api/v1/session", {"username": "nobody", "password": WRONG}
    )
    assert response.status_code == 503
    # Health compatibility: unavailable identity does not change the product readiness status
    # (the same answer as with identity available).
    body = client.get("/readyz").json()["identity"]
    assert (body["state"], body["reason"]) == ("unavailable", "proxy peer not configured")
