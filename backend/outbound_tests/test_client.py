# SPDX-License-Identifier: AGPL-3.0-only
"""WP-007 outbound client: cases N-1 to N-8 and the F-067 deadline cases (local fixtures)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from outbound.client import OutboundError, ResolverSlots, Trace, fetch
from outbound.policy import IPNetwork, Policy, Proxy, allow, forbidden, network, parse_address
from outbound_tests.fixtures import CANARY, FIXTURE_IP, Fixtures, closed_port

Resolver = Callable[[str, int], list[str]]
LOOPBACK = network(f"{FIXTURE_IP}/32")


def fixed(answers: dict[str, list[str]]) -> Resolver:
    return lambda host, _port: list(answers[host])


def policy(fx: Fixtures, *names: str, **kwargs: object) -> Policy:
    port = fx.port
    entries = [f"{name}:{port}" for name in (names or ("svc.test",))]
    options: dict[str, object] = {"ca_file": str(fx.ca), "read_timeout": 0.5, **kwargs}
    authorised: dict[tuple[str, int], tuple[IPNetwork, ...]] = {
        (name, port): (LOOPBACK,) for name in names or ("svc.test",)
    }
    return Policy(
        allow=allow(*entries),
        authorised=authorised,
        **options,  # type: ignore[arg-type]
    )


def url(port: int, path: str = "/ok", host: str = "svc.test") -> str:
    return f"https://{host}:{port}{path}"


def refused(rule: str, call: Callable[[], object]) -> OutboundError:
    with pytest.raises(OutboundError) as info:
        call()
    assert info.value.rule == rule, info.value
    return info.value


# ---- P3: the address classification ---------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254",
        "100.64.0.1", "224.0.0.1", "0.0.0.0", "::1", "fd00:ec2::254", "fe80::1",
        "fc00::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "64:ff9b::a00:1",
        "2002:0a00:0001::1", "::10.0.0.1", "fec0::1",
    ],
)  # fmt: skip
def test_forbidden_address_forms(address: str) -> None:
    assert forbidden(parse_address(address))


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_public_address_forms_are_not_forbidden(address: str) -> None:
    assert not forbidden(parse_address(address))


def test_zone_identifier_does_not_change_the_decision() -> None:
    assert forbidden(parse_address("fe80::1%eth0"))


# ---- N-1: allowed, pinned, verified ------------------------------------------------------


def test_n1_allowed_destination_is_pinned_and_verified(fx: Fixtures) -> None:
    trace = Trace()
    response = fetch(
        policy(fx), url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]}), trace=trace
    )
    assert response.status == 200
    assert response.body == b'{"ok": true}'
    assert trace.dialled == [(FIXTURE_IP, fx.port)]
    assert trace.resolutions == ["svc.test"]


# ---- N-2: refused before resolution ----------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.test/ok",
        "https://svc.test:8443/ok",
        "http://svc.test/ok",
        f"https://user:{CANARY}@svc.test/ok",
        f"https://evil.test/{CANARY}?token={CANARY}",
    ],
)
def test_n2_refused_before_resolution_without_leaking_path_or_credentials(
    fx: Fixtures, target: str
) -> None:
    calls: list[str] = []

    def resolver(host: str, port: int) -> list[str]:
        calls.append(host)
        return [FIXTURE_IP]

    trace = Trace()
    err = refused(
        "scheme-not-https"
        if target.startswith("http:")
        else ("userinfo-not-allowed" if "@" in target else "not-allowlisted"),
        lambda: fetch(policy(fx), target, resolver=resolver, trace=trace),
    )
    assert calls == [] and trace.resolutions == []
    assert CANARY not in str(err)
    assert CANARY not in err.destination


# ---- N-3: forbidden answers, whole answer refused ----------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "127.0.0.1",
        "10.0.0.5",
        "169.254.169.254",
        "fd00:ec2::254",
        "::ffff:10.0.0.1",
        "64:ff9b::a00:1",
        "100.64.0.9",
        "::1",
    ],
)  # fmt: skip
def test_n3_forbidden_answer_is_refused_and_not_dialled(fx: Fixtures, answer: str) -> None:
    trace = Trace()
    refused(
        "forbidden-address",
        lambda: fetch(
            policy(fx), url(fx.port), resolver=fixed({"svc.test": [answer]}), trace=trace
        ),
    )
    assert trace.dialled == []


def test_n3_one_forbidden_answer_refuses_a_mixed_answer(fx: Fixtures) -> None:
    trace = Trace()
    refused(
        "forbidden-address",
        lambda: fetch(
            policy(fx),
            url(fx.port),
            resolver=fixed({"svc.test": [FIXTURE_IP, "10.0.0.1"]}),
            trace=trace,
        ),
    )
    assert trace.dialled == []


def test_n3_authorisation_applies_only_to_its_own_name(fx: Fixtures) -> None:
    pol = Policy(
        allow=allow(f"svc.test:{fx.port}", f"other.test:{fx.port}"),
        authorised={("svc.test", fx.port): (LOOPBACK,)},
        ca_file=str(fx.ca),
    )
    resolver = fixed({"svc.test": [FIXTURE_IP], "other.test": [FIXTURE_IP]})
    assert fetch(pol, url(fx.port), resolver=resolver).status == 200
    refused(
        "forbidden-address", lambda: fetch(pol, url(fx.port, host="other.test"), resolver=resolver)
    )


# ---- N-4: DNS rebinding --------------------------------------------------------------------


def test_n4_rebinding_second_answer_is_never_used(fx: Fixtures) -> None:
    answers = iter([[FIXTURE_IP], ["127.0.0.1"]])
    trace = Trace()

    def resolver(host: str, port: int) -> list[str]:
        return next(answers)

    assert fetch(policy(fx), url(fx.port), resolver=resolver, trace=trace).status == 200
    refused(
        "forbidden-address", lambda: fetch(policy(fx), url(fx.port), resolver=resolver, trace=trace)
    )
    assert trace.dialled == [(FIXTURE_IP, fx.port)]
    assert trace.resolutions == ["svc.test", "svc.test"]


# ---- N-5: redirects are checked at every hop ----------------------------------------------


def test_n5_redirect_to_unlisted_name_is_refused(fx: Fixtures) -> None:
    refused(
        "not-allowlisted",
        lambda: fetch(
            policy(fx),
            url(fx.port, f"/redirect?https://evil.test:{fx.port}/ok"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )


def test_n5_downgrade_to_http_is_refused(fx: Fixtures) -> None:
    refused(
        "scheme-not-https",
        lambda: fetch(
            policy(fx),
            url(fx.port, f"/redirect?http://svc.test:{fx.port}/ok"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )


def test_n5_redirect_to_a_private_address_is_refused_at_the_hop(fx: Fixtures) -> None:
    pol = policy(fx, "svc.test", "rebind.test")
    resolver = fixed({"svc.test": [FIXTURE_IP], "rebind.test": ["10.0.0.1"]})
    trace = Trace()
    refused(
        "forbidden-address",
        lambda: fetch(
            pol,
            url(fx.port, f"/redirect?https://rebind.test:{fx.port}/ok"),
            resolver=resolver,
            trace=trace,
        ),
    )
    assert trace.dialled == [(FIXTURE_IP, fx.port)]


def test_n5_redirect_loop_stops_after_the_hop_limit(fx: Fixtures) -> None:
    before = len(fx.https.hits)
    refused(
        "too-many-redirects",
        lambda: fetch(
            policy(fx, max_redirects=3),
            url(fx.port, "/loop"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )
    assert fx.https.hits[before:].count("/loop") == 4  # one request per hop, then refused


def test_n5_redirect_without_location_is_refused(fx: Fixtures) -> None:
    refused(
        "redirect-without-location",
        lambda: fetch(
            policy(fx), url(fx.port, "/redirect?"), resolver=fixed({"svc.test": [FIXTURE_IP]})
        ),
    )


# ---- N-6: explicit proxy, CONNECT to the validated address --------------------------------


def test_n6_only_the_configured_proxy_is_used_and_it_receives_the_literal(
    fx: Fixtures, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://10.9.9.9:3128")
    monkeypatch.setenv("https_proxy", "http://10.9.9.9:3128")
    fx.require_proxy_auth("relay", "s3cret")
    seen_before = len(fx.proxy.seen)
    pol = policy(
        fx,
        proxy=Proxy(FIXTURE_IP, fx.proxy.port, "relay", "s3cret"),
        proxy_authorised=(LOOPBACK,),
    )
    trace = Trace()
    response = fetch(pol, url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]}), trace=trace)
    assert response.status == 200
    assert fx.proxy.seen[seen_before:] == [f"{FIXTURE_IP}:{fx.port}"]
    assert trace.tunnels == [f"{FIXTURE_IP}:{fx.port}"]
    fx.proxy.required_auth = None


def test_n6_wrong_proxy_credentials_are_refused_without_echo(fx: Fixtures) -> None:
    fx.require_proxy_auth("relay", "s3cret")
    pol = policy(
        fx,
        proxy=Proxy(FIXTURE_IP, fx.proxy.port, "relay", "wrong-password"),
        proxy_authorised=(LOOPBACK,),
    )
    err = refused(
        "proxy-refused",
        lambda: fetch(pol, url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]})),
    )
    assert "wrong-password" not in str(err) and "relay" not in str(err)
    fx.proxy.required_auth = None


def test_n6_forbidden_destination_is_refused_before_the_proxy_is_contacted(fx: Fixtures) -> None:
    seen_before = len(fx.proxy.seen)
    pol = policy(fx, proxy=Proxy(FIXTURE_IP, fx.proxy.port), proxy_authorised=(LOOPBACK,))
    refused("not-allowlisted", lambda: fetch(pol, url(fx.port, host="evil.test")))
    assert len(fx.proxy.seen) == seen_before


def test_n6_a_forbidden_proxy_address_needs_an_authorisation() -> None:
    with pytest.raises(ValueError, match="proxy address"):
        Policy(allow=allow("svc.test"), proxy=Proxy("10.0.0.2", 3128))


# ---- N-7: custom CA ----------------------------------------------------------------------


def test_n7_without_the_bundle_no_policy_can_be_built(fx: Fixtures) -> None:
    # F-116: the system and environment trust stores are not used; the bundle is required.
    with pytest.raises(ValueError, match="CA bundle"):
        Policy(allow=allow(f"svc.test:{fx.port}"), authorised={("svc.test", fx.port): (LOOPBACK,)})


def test_n7_another_authority_is_refused(fx: Fixtures) -> None:
    pol = policy(fx)
    pol = Policy(**{**pol.__dict__, "ca_file": str(fx.rogue)})
    refused(
        "tls-verification-failed",
        lambda: fetch(pol, url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]})),
    )


def test_n7_a_name_outside_the_certificate_is_refused(fx: Fixtures) -> None:
    pol = Policy(
        allow=allow(f"svc.test:{fx.port}", f"other.test:{fx.port}"),
        authorised={("other.test", fx.port): (LOOPBACK,)},
        ca_file=str(fx.ca),
        read_timeout=0.5,
    )
    refused(
        "tls-verification-failed",
        lambda: fetch(
            pol, url(fx.port, host="other.test"), resolver=fixed({"other.test": [FIXTURE_IP]})
        ),
    )


# ---- N-8: failures are bounded, classified and redacted ------------------------------------


def test_n8_closed_port_is_unavailable_at_once(fx: Fixtures) -> None:
    port = closed_port()
    pol = Policy(
        allow=allow(f"svc.test:{port}"),
        authorised={("svc.test", port): (LOOPBACK,)},
        ca_file=str(fx.ca),
    )
    started = time.monotonic()
    refused(
        "unavailable:connect",
        lambda: fetch(pol, url(port), resolver=fixed({"svc.test": [FIXTURE_IP]})),
    )
    assert time.monotonic() - started < 2


def test_n8_resolution_failure_is_unavailable(fx: Fixtures) -> None:
    def broken(host: str, port: int) -> list[str]:
        raise OSError("resolver down")

    refused("unavailable:resolution", lambda: fetch(policy(fx), url(fx.port), resolver=broken))


def test_n8_silent_server_times_out_once_without_retry(fx: Fixtures) -> None:
    before = len(fx.https.hits)
    refused(
        "unavailable:timeout",
        lambda: fetch(
            policy(fx), url(fx.port, "/silent"), resolver=fixed({"svc.test": [FIXTURE_IP]})
        ),
    )
    time.sleep(3.2)  # let the fixture handler finish before counting
    assert len(fx.https.hits) - before == 0  # the handler never answered inside the timeout


def test_n8_oversized_response_is_refused(fx: Fixtures) -> None:
    refused(
        "response-too-large",
        lambda: fetch(
            policy(fx, read_timeout=5.0),
            url(fx.port, "/big"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )


# ---- F-067: one monotonic deadline ----------------------------------------------------------


def test_f067_trickled_body_stops_at_the_deadline(fx: Fixtures) -> None:
    started = time.monotonic()
    refused(
        "unavailable:deadline",
        lambda: fetch(
            policy(fx, deadline=1.5),
            url(fx.port, "/trickle"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )
    elapsed = time.monotonic() - started
    assert 1.4 <= elapsed < 2.6


def test_f067_stalled_resolver_is_abandoned_at_the_deadline(fx: Fixtures) -> None:
    def stalled(host: str, port: int) -> list[str]:
        time.sleep(3)
        return [FIXTURE_IP]

    started = time.monotonic()
    refused(
        "unavailable:deadline",
        lambda: fetch(policy(fx, deadline=1.0), url(fx.port), resolver=stalled),
    )
    assert time.monotonic() - started < 1.8


def test_f067_no_result_after_the_deadline_on_an_injected_clock(fx: Fixtures) -> None:
    now = [0.0]

    def clock() -> float:
        return now[0]

    def slow(host: str, port: int) -> list[str]:
        now[0] += 4.0  # a four-second step on the injected clock
        return [FIXTURE_IP]

    refused(
        "unavailable:deadline",
        lambda: fetch(policy(fx, deadline=1.0), url(fx.port), resolver=slow, clock=clock),
    )


def test_f067_success_inside_the_deadline_is_returned(fx: Fixtures) -> None:
    response = fetch(
        policy(fx, deadline=5.0), url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]})
    )
    assert response.status == 200


# ---- policy validation --------------------------------------------------------------------


def test_policy_rejects_authorisation_for_an_unlisted_name() -> None:
    with pytest.raises(ValueError):
        Policy(allow=allow("svc.test"), authorised={("other.test", 443): (LOOPBACK,)})


def test_policy_rejects_bad_allowlist_entries_and_timeouts() -> None:
    with pytest.raises(ValueError):
        Policy(allow={"Svc.test": frozenset({443})})
    with pytest.raises(ValueError):
        Policy(allow={"svc.test": frozenset({70000})})
    with pytest.raises(ValueError):
        Policy(allow=allow("svc.test"), deadline=0)


def test_proxy_repr_never_shows_credentials() -> None:
    assert "s3cret" not in repr(Proxy("127.0.0.2", 3128, "relay", "s3cret"))


# ---- F-114: every input-driven failure is a closed rule, without the original ---------


@pytest.mark.parametrize(
    "target",
    [
        f"https://svc.test/{CANARY}\u00e9",  # non-ASCII path
        "https://svc.test/\u00e9\u00e9?q=\u20ac",  # non-ASCII path and query
    ],
)
def test_f114_non_ascii_input_is_a_closed_rule(fx: Fixtures, target: str) -> None:
    err = refused(
        "malformed-url",
        lambda: fetch(policy(fx), target, resolver=fixed({"svc.test": [FIXTURE_IP]})),
    )
    assert CANARY not in str(err)
    assert err.__cause__ is None and err.__context__ is None


def test_f114_non_ascii_redirect_is_a_closed_rule(fx: Fixtures) -> None:
    err = refused(
        "malformed-url",
        lambda: fetch(
            policy(fx),
            url(fx.port, f"/redirect?/caf\u00e9-{CANARY}"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )
    assert CANARY not in str(err)
    assert err.__cause__ is None and err.__context__ is None


def test_f114_unparsable_resolver_answer_is_resolution_failure(fx: Fixtures) -> None:
    err = refused(
        "unavailable:resolution",
        lambda: fetch(
            policy(fx), url(fx.port), resolver=fixed({"svc.test": [f"not-an-ip-{CANARY}"]})
        ),
    )
    assert CANARY not in str(err)
    assert err.__cause__ is None and err.__context__ is None


def test_f114_resolver_exception_is_resolution_failure_without_its_text(fx: Fixtures) -> None:
    def broken(host: str, port: int) -> list[str]:
        raise ValueError(f"resolver said {CANARY}")

    err = refused(
        "unavailable:resolution", lambda: fetch(policy(fx), url(fx.port), resolver=broken)
    )
    assert CANARY not in str(err)
    assert err.__cause__ is None and err.__context__ is None


# ---- F-115: an incomplete body is refused -------------------------------------------


def test_f115_truncated_body_is_refused_not_returned(fx: Fixtures) -> None:
    refused(
        "unavailable:protocol",
        lambda: fetch(
            policy(fx), url(fx.port, "/truncated"), resolver=fixed({"svc.test": [FIXTURE_IP]})
        ),
    )


# ---- F-116: environment and special-purpose ranges ----------------------------------


def test_f116_environment_does_not_add_keylog_or_trust(
    fx: Fixtures, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    keylog = tmp_path / "keys.log"
    monkeypatch.setenv("SSLKEYLOGFILE", str(keylog))
    monkeypatch.setenv("SSL_CERT_FILE", str(fx.rogue))
    response = fetch(policy(fx), url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]}))
    assert response.status == 200
    assert not keylog.exists()


@pytest.mark.parametrize("address", ["192.88.99.1", "2001:20::1"])
def test_f116_special_purpose_ranges_are_forbidden(address: str) -> None:
    assert forbidden(parse_address(address))


# ---- F-117: IPv6 fixtures (skipped where ::1 cannot be bound, run in CI) ------------------


@pytest.fixture(scope="module")
def ipv6_server(fx: Fixtures) -> int:
    if fx.https6 is None:
        pytest.skip("no IPv6 loopback on this host; the CI runner provides it")
    return fx.https6.port


def test_f117_ipv6_destination_is_pinned_and_verified(fx: Fixtures, ipv6_server: int) -> None:
    pol = Policy(
        allow=allow(f"svc.test:{ipv6_server}"),
        authorised={("svc.test", ipv6_server): (network("::1/128"),)},
        ca_file=str(fx.ca),
        read_timeout=0.5,
    )
    trace = Trace()
    response = fetch(pol, url(ipv6_server), resolver=fixed({"svc.test": ["::1"]}), trace=trace)
    assert response.status == 200
    assert trace.dialled == [("::1", ipv6_server)]


def test_f117_ipv6_forbidden_answer_is_refused(fx: Fixtures, ipv6_server: int) -> None:
    pol = Policy(
        allow=allow(f"svc.test:{ipv6_server}"),
        ca_file=str(fx.ca),
        read_timeout=0.5,
    )
    trace = Trace()
    refused(
        "forbidden-address",
        lambda: fetch(pol, url(ipv6_server), resolver=fixed({"svc.test": ["::1"]}), trace=trace),
    )
    assert trace.dialled == []


# ---- F-131: a body without a declared length is refused --------------------------------


def test_f131_body_read_until_close_is_refused(fx: Fixtures) -> None:
    refused(
        "unavailable:protocol",
        lambda: fetch(
            policy(fx), url(fx.port, "/nolength"), resolver=fixed({"svc.test": [FIXTURE_IP]})
        ),
    )


# ---- bounded resolver pool: stalled lookups hold their slots -----------------------------


def test_pool_stalled_lookups_exhaust_slots_and_later_lookups_are_refused(fx: Fixtures) -> None:
    gate = threading.Event()
    calls: list[str] = []

    def stalled(host: str, port: int) -> list[str]:
        calls.append(host)
        gate.wait(10)
        return [FIXTURE_IP]

    slots = ResolverSlots(2)
    pol = policy(fx, deadline=0.3)
    for _ in range(2):  # each lookup outlives its deadline and keeps its slot
        refused(
            "unavailable:deadline", lambda: fetch(pol, url(fx.port), resolver=stalled, slots=slots)
        )
    started = time.monotonic()
    refused(
        "unavailable:resolution", lambda: fetch(pol, url(fx.port), resolver=stalled, slots=slots)
    )
    assert time.monotonic() - started < 0.2  # refused at once
    assert len(calls) == 2  # the third resolver call never happened

    gate.set()  # the stalled lookups return and give their slots back
    time.sleep(0.3)
    assert (
        fetch(
            policy(fx), url(fx.port), resolver=fixed({"svc.test": [FIXTURE_IP]}), slots=slots
        ).status
        == 200
    )


def test_pool_needs_at_least_one_slot() -> None:
    with pytest.raises(ValueError):
        ResolverSlots(0)


# ---- F-138: conflicting Content-Length values are refused -----------------------------


def test_f138_conflicting_content_length_values_are_refused(fx: Fixtures) -> None:
    refused(
        "unavailable:protocol",
        lambda: fetch(
            policy(fx),
            url(fx.port, "/conflicting-length"),
            resolver=fixed({"svc.test": [FIXTURE_IP]}),
        ),
    )
