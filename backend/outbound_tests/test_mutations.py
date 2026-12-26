# SPDX-License-Identifier: AGPL-3.0-only
"""F-117 mutation controls for the outbound client.

Each control removes one protection in memory and re-runs the case that protects it. The
case must then change its outcome, which shows the test is sensitive to that protection.
The product package carries no mutation switches; the patches live only in these tests.
"""

from __future__ import annotations

import time

import pytest

import outbound.client as client
from outbound.client import OutboundError, fetch
from outbound.policy import IPNetwork, Policy, allow, network, parse_address
from outbound_tests.fixtures import FIXTURE_IP, Fixtures
from outbound_tests.test_client import fixed, policy, url


def test_mutant_forbidden_check_removed_stops_refusing_loopback(
    fx: Fixtures, monkeypatch: pytest.MonkeyPatch
) -> None:
    pol = policy(fx)
    real = fixed({"svc.test": ["127.0.0.1"]})
    with pytest.raises(OutboundError) as protected:
        fetch(pol, url(fx.port), resolver=real)
    assert protected.value.rule == "forbidden-address"

    monkeypatch.setattr(client, "forbidden", lambda address: False)
    with pytest.raises(OutboundError) as mutant:
        fetch(pol, url(fx.port), resolver=real)
    assert mutant.value.rule != "forbidden-address"  # the refusal moved: the case is sensitive


def test_mutant_authorisation_for_any_name_is_caught(
    fx: Fixtures, monkeypatch: pytest.MonkeyPatch
) -> None:
    pol = Policy(
        allow=allow(f"svc.test:{fx.port}", f"rebind.test:{fx.port}"),
        authorised={("svc.test", fx.port): (network(f"{FIXTURE_IP}/32"),)},
        ca_file=str(fx.ca),
        read_timeout=0.5,
    )
    resolver = fixed({"rebind.test": [FIXTURE_IP]})
    with pytest.raises(OutboundError) as protected:
        fetch(pol, url(fx.port, host="rebind.test"), resolver=resolver)
    assert protected.value.rule == "forbidden-address"

    def any_name(self: Policy, host: str, port: int, address: object) -> bool:
        nets: list[IPNetwork] = [n for ns in self.authorised.values() for n in ns]
        return any(address in net for net in nets)

    monkeypatch.setattr(Policy, "authorises", any_name)
    with pytest.raises(OutboundError) as mutant:
        fetch(pol, url(fx.port, host="rebind.test"), resolver=resolver)
    assert mutant.value.rule != "forbidden-address"


def test_mutant_redirect_target_unchecked_is_caught(
    fx: Fixtures, monkeypatch: pytest.MonkeyPatch
) -> None:
    redirect = url(fx.port, f"/redirect?https://evil.test:{fx.port}/ok")
    resolver = fixed({"svc.test": [FIXTURE_IP]})
    with pytest.raises(OutboundError) as protected:
        fetch(policy(fx), redirect, resolver=resolver)
    assert protected.value.rule == "not-allowlisted"

    real = client.check_destination
    hops: list[int] = []

    def first_hop_only(pol, target_url, res, trace, deadline, *rest):  # type: ignore[no-untyped-def]
        hops.append(1)
        if len(hops) > 1:  # the mutant trusts the first hop for every later hop
            return "svc.test", fx.port, parse_address(FIXTURE_IP), "/ok"
        return real(pol, target_url, res, trace, deadline, *rest)

    monkeypatch.setattr(client, "check_destination", first_hop_only)
    assert fetch(policy(fx), redirect, resolver=resolver).status == 200  # not refused


def test_mutant_unbounded_resolution_is_caught(
    fx: Fixtures, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stalled(host: str, port: int) -> list[str]:
        time.sleep(1.5)
        return [FIXTURE_IP]

    started = time.monotonic()
    with pytest.raises(OutboundError) as protected:
        fetch(policy(fx, deadline=0.5), url(fx.port), resolver=stalled)
    assert protected.value.rule == "unavailable:deadline"
    assert time.monotonic() - started < 1.2

    def unbounded(resolver, host, port, deadline, where, slots):  # type: ignore[no-untyped-def]
        return resolver(host, port)

    monkeypatch.setattr(client, "_resolve", unbounded)
    started = time.monotonic()
    with pytest.raises(OutboundError):
        fetch(policy(fx, deadline=0.5), url(fx.port), resolver=stalled)
    assert time.monotonic() - started >= 1.4  # the mutant waits for the whole lookup
