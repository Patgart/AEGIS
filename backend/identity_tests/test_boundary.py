# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3b (COORD-20261221-PO-010): client address and administrator source policy
(ADR-034 r3 D7/D8, DEC-029) in the internal identity profile.

Service and HTTP level, through the internal views, on PostgreSQL with the real K1 ring. The
same boundary behind real Caddy (integrated and authenticated relay, spoofed headers, client
certificates) is exercised by ``identity_tests/caddy-boundary.sh``. Synthetic addresses only
(RFC 5737 / RFC 3849 documentation ranges).
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from typing import Any

import pytest
from django.core import checks
from pytest_django import Settings

from identity import admission, boundary, enrolment, signin
from identity.enrolment import token_digest
from identity.models import (
    EnrolmentState,
    PendingSecondFactor,
    SecurityEvent,
    SessionRecord,
)
from identity_tests.conftest import Clock
from identity_tests.denial import django_execute, seed, snapshot
from identity_tests.support import (
    Admin,
    Browser,
    code_at,
    enrol_admin,
    parity_errors,
    secret_bytes,
)
from identity_tests.terminal import BACKEND

#: A synthetic wrong password (built so that secret scanners do not mistake it for a key).
WRONG = "-".join(("synthetic", "wrong", "pw"))

# --- configuration (no database) -------------------------------------------------------------


class Conf:
    def __init__(self, **values: Any) -> None:
        self.__dict__.update(values)


#: PO-021: the configured Caddy peer and edge subnet (``identity.edge``).
PEER = {"AEGIS_PROXY_PEERS": "172.31.0.2", "AEGIS_PROXY_EDGE_SUBNETS": "172.31.0.0/24"}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("192.0.2.7", "192.0.2.7"),
        ("2001:DB8::7", "2001:db8::7"),
        ("2001:0db8:0000::0007", "2001:db8::7"),
        ("::ffff:192.0.2.7", "192.0.2.7"),
        (None, None),
        ("", None),
        (" 192.0.2.7", None),
        ("192.0.2.7 ", None),
        ("192.0.2.7, 198.51.100.1", None),  # a repeated header, joined by the server
        ("192.0.2.7,192.0.2.8", None),
        ("fe80::1%eth0", None),
        ("192.0.2.256", None),
        ("192.0.2", None),
        ("unknown", None),
        ("\uff11\uff19\uff12.0.2.7", None),  # full-width digits
        ("192.0.2.7:443", None),
        ("[2001:db8::7]", None),
        ("2001:db8::7/128", None),
        ("1" * 46, None),
    ],
)
def test_client_address_is_the_single_caddy_value_or_refused(
    raw: str | None, expected: str | None
) -> None:
    meta = {"REMOTE_ADDR": "172.31.0.2"}
    if raw is not None:
        meta[boundary.HEADER_META] = raw
    assert boundary.client_address(meta) == expected


def test_remote_addr_is_never_the_client_address() -> None:
    assert boundary.client_address({"REMOTE_ADDR": "192.0.2.7"}) is None
    forwarded = {"HTTP_X_FORWARDED_FOR": "192.0.2.7", "HTTP_FORWARDED": "for=192.0.2.7"}
    assert boundary.client_address(forwarded) is None


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        " , ",
        "192.0.2.0/33",
        "192.0.2.1/24",  # host bits set: refused, not widened
        "not-a-network",
        "0.0.0.0/0",
        "::/0",
        "10.0.0.0/15",  # wider than /16
        "2001:db8::/47",  # wider than /48
        "192.0.2.0/24 0.0.0.0/0",
        "fe80::/64%eth0",
        " ".join(f"10.0.{i}.0/24" for i in range(65)),
    ],
)
def test_relay_cidrs_are_refused_when_empty_invalid_or_too_broad(value: str | None) -> None:
    with pytest.raises(boundary.BoundaryConfigurationError):
        boundary.validate_relay_cidrs(value)


def test_relay_cidrs_accept_the_documented_bounds() -> None:
    networks = boundary.validate_relay_cidrs("10.1.0.0/16, 192.0.2.10/32 2001:db8:1::/48 ::1/128")
    assert [str(n) for n in networks] == [
        "10.1.0.0/16",
        "192.0.2.10/32",
        "2001:db8:1::/48",
        "::1/128",
    ]
    block = boundary.render_relay_servers_block(networks)
    assert "trusted_proxies static 10.1.0.0/16 192.0.2.10/32 2001:db8:1::/48 ::1/128" in block
    assert "trusted_proxies_strict" in block


def test_configuration_errors_do_not_echo_the_value() -> None:
    with pytest.raises(boundary.BoundaryConfigurationError) as refused:
        boundary.validate_relay_cidrs("192.0.2.0/24 synthetic-marker-text")
    assert "synthetic-marker-text" not in str(refused.value)
    assert "entry 2" in str(refused.value)


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        (None, True),  # unset: no policy
        ("192.0.2.0/28", True),
        ("0.0.0.0/1 128.0.0.0/1", True),  # broad but explicit; only /0 is a wildcard
        ("2001:db8:1::/64, 192.0.2.0/28", True),
        ("", False),  # set but empty while enabled
        ("0.0.0.0/0", False),
        ("::/0", False),
        ("192.0.2.0/28 ::/0", False),
        ("192.0.2.5/28", False),
        ("nope", False),
    ],
)
def test_admin_source_cidrs_validation(value: str | None, valid: bool) -> None:
    if valid:
        networks = boundary.validate_admin_cidrs(value)
        assert (networks is None) == (value is None)
    else:
        with pytest.raises(boundary.BoundaryConfigurationError):
            boundary.validate_admin_cidrs(value)


@pytest.mark.parametrize(
    ("values", "outcome"),
    [
        ({"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "peer", **PEER}, "available"),
        (
            {
                "AEGIS_PROXY_MODE": "relay",
                "AEGIS_CLIENT_ADDRESS": "relay-trusted",
                "AEGIS_RELAY_TRUSTED_CIDRS": "192.0.2.10/32",
                **PEER,
            },
            "available",
        ),
        # PO-021: without a configured Caddy peer identity is unavailable (fail closed)
        ({"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "peer"}, "unavailable"),
        ({"AEGIS_PROXY_MODE": "relay"}, "unavailable"),
        ({"AEGIS_PROXY_MODE": "relay", "AEGIS_CLIENT_ADDRESS": ""}, "unavailable"),
        ({}, "refused"),
        ({"AEGIS_PROXY_MODE": "integrated"}, "refused"),  # missing attestation, enabled mode
        ({"AEGIS_PROXY_MODE": "sideways", "AEGIS_CLIENT_ADDRESS": "peer"}, "refused"),
        ({"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "relay-trusted"}, "refused"),
        ({"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "header"}, "refused"),
        ({"AEGIS_PROXY_MODE": "relay", "AEGIS_CLIENT_ADDRESS": "peer"}, "refused"),
        ({"AEGIS_PROXY_MODE": "relay", "AEGIS_CLIENT_ADDRESS": "relay-trusted"}, "refused"),
        (
            {
                "AEGIS_PROXY_MODE": "relay",
                "AEGIS_CLIENT_ADDRESS": "relay-trusted",
                "AEGIS_RELAY_TRUSTED_CIDRS": "0.0.0.0/0",
            },
            "refused",
        ),
        (
            {
                "AEGIS_PROXY_MODE": "integrated",
                "AEGIS_CLIENT_ADDRESS": "peer",
                "AEGIS_ADMIN_SOURCE_CIDRS": "::/0",
            },
            "refused",
        ),
        (
            {"AEGIS_PROXY_MODE": "relay", "AEGIS_ADMIN_SOURCE_CIDRS": "bad"},
            "refused",  # an invalid policy refuses start-up in the unavailable mode too
        ),
    ],
)
def test_load_validates_mode_attestation_and_policy(values: dict[str, str], outcome: str) -> None:
    conf = Conf(**values)
    if outcome == "refused":
        with pytest.raises(boundary.BoundaryConfigurationError):
            boundary.load(conf)
        return
    loaded = boundary.load(conf)
    assert loaded.readiness()["state"] == outcome
    if outcome == "unavailable":
        expected = (
            "proxy peer not configured"
            if values.get("AEGIS_CLIENT_ADDRESS")
            else "relay client address not configured"
        )
        assert loaded.reason == expected


def test_system_check_reports_an_invalid_configuration(settings: Settings) -> None:
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "0.0.0.0/0"
    assert checks.run_checks(tags=["identity"]) == []  # not a default check (migrate runs those)
    found = checks.run_checks(tags=["identity"], include_deployment_checks=True)
    assert [message.id for message in found] == ["identity.E001"]
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "192.0.2.0/28"
    assert checks.run_checks(tags=["identity"], include_deployment_checks=True) == []


@pytest.mark.parametrize(
    ("env", "starts"),
    [
        ({"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "peer"}, True),
        ({"AEGIS_PROXY_MODE": "relay"}, True),  # identity unavailable, service starts
        ({"AEGIS_PROXY_MODE": "integrated"}, False),
        ({"AEGIS_PROXY_MODE": "relay", "AEGIS_CLIENT_ADDRESS": "relay-trusted"}, False),
        (
            {
                "AEGIS_PROXY_MODE": "integrated",
                "AEGIS_CLIENT_ADDRESS": "peer",
                "AEGIS_ADMIN_SOURCE_CIDRS": "",
            },
            False,
        ),
    ],
)
def test_wsgi_start_up_is_refused_with_an_invalid_configuration(
    env: dict[str, str], starts: bool
) -> None:
    clean = {
        k: v
        for k, v in os.environ.items()
        if k not in boundary.SETTING_NAMES and k != "DJANGO_SETTINGS_MODULE"
    }
    clean["AEGIS_SECRET_KEY"] = secrets.token_urlsafe(48)
    clean["PYTHONPATH"] = os.pathsep.join([str(BACKEND / "src"), str(BACKEND)])
    # Fixed code and the current interpreter; no external input.
    result = subprocess.run(
        [sys.executable, "-c", "import apidev.identity_wsgi"],
        env={**clean, **env},
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert (result.returncode == 0) == starts
    if not starts:
        assert "BoundaryConfigurationError" in result.stderr


def test_host_recovery_does_not_load_the_boundary() -> None:
    """D9: the recovery modules import nothing from the client-address boundary."""
    for module in ("recover.py", "recovery.py"):
        text = (BACKEND / "identity" / module).read_text()
        assert "boundary" not in text


# --- HTTP, integrated mode with peer attestation ---------------------------------------------

pytestmark_db = pytest.mark.usefixtures("fresh_state", "key_ring")


def attempt_rows() -> dict[str, Any]:
    """Value-level state a denied request must not change (PO-011): admission attempts per
    key and window, budget usage, context attempts, events, streaks, devices, codes and the
    session registry including last activity (``identity_tests.denial``)."""
    return snapshot(django_execute)


def seed_keys(clock: Clock, addresses: list[str], usernames: list[str] = []) -> None:  # noqa: B006
    """Existing admission rows for the keys a denied request would use, so that a wrong
    increment changes a value rather than adding a row."""
    seed(
        django_execute,
        window=admission.window_start(clock()),
        address_keys=[admission.address_key(a) for a in addresses],
        account_keys=[admission.account_key(signin.fold(u)) for u in usernames],
    )


@pytestmark_db
def test_missing_or_invalid_header_is_400_and_takes_no_slot(view_clock: Clock) -> None:
    for header in ({}, {"HTTP_X_AEGIS_CLIENT_IP": "198.51.100.1, 192.0.2.3"}):
        browser = Browser("192.0.2.40")
        if not header:
            del browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"]
        else:
            browser.client.defaults.update(header)
        seed_keys(view_clock, ["192.0.2.40"], ["nobody"])
        before = attempt_rows()
        response = browser.send(
            "POST", "/api/v1/session", {"username": "nobody", "password": WRONG}
        )
        assert response.status_code == 400
        assert response.json()["code"] == "validation-error"
        assert parity_errors("/api/v1/session", "post", response) == []
        assert attempt_rows() == before


@pytestmark_db
def test_spoofed_remote_addr_and_forwarding_headers_change_nothing(view_clock: Clock) -> None:
    """Admission keys on the Caddy value only: 30 failures of one client address with forged
    forwarding headers exhaust the same address key. (Before PO-021 the ``REMOTE_ADDR`` varied
    here too; a request from any address but the configured Caddy peer is now refused before
    admission, see ``test_proxy_peer.py``.)"""
    for i in range(30):
        browser = Browser(
            "192.0.2.41",
            HTTP_X_FORWARDED_FOR=f"198.51.100.{i}",
            HTTP_FORWARDED=f"for=198.51.100.{i}",
        )
        response = browser.send(
            "POST", "/api/v1/session", {"username": f"nobody{i}", "password": WRONG}
        )
        assert response.status_code == 401
    refused = Browser("192.0.2.41").send(
        "POST", "/api/v1/session", {"username": "nobody99", "password": WRONG}
    )
    assert refused.status_code == 429
    other = Browser("192.0.2.42").send(
        "POST", "/api/v1/session", {"username": "nobody98", "password": WRONG}
    )
    assert other.status_code == 401
    addresses = set(
        SecurityEvent.objects.exclude(client_address=None).values_list("client_address", flat=True)
    )
    assert addresses == {"192.0.2.41", "192.0.2.42"}


# --- D8: administrator source policy -----------------------------------------------------------


@pytest.fixture
def enrolled(fresh_state: None, key_ring: Any, view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    admin = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    return admin


def sign_in(browser: Browser, admin: Admin, clock: Clock) -> Any:
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    if first.status_code != 200:
        return first
    return browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, clock())}
    )


def assert_denied(response: Any, path: str, method: str) -> None:
    assert response.status_code == 403
    assert response.json()["code"] == "source-not-allowed"
    assert parity_errors(path, method, response) == []


@pytestmark_db
@pytest.mark.parametrize(
    ("policy", "allowed", "denied"),
    [
        ("192.0.2.0/28", "192.0.2.5", "192.0.2.100"),
        ("2001:db8:1::/64", "2001:db8:1::5", "2001:db8:2::5"),
        ("192.0.2.0/28 2001:db8:1::/64", "::ffff:192.0.2.6", "198.51.100.6"),
    ],
)
def test_sign_in_from_outside_the_policy_is_refused_before_admission(
    enrolled: Admin, view_clock: Clock, settings: Settings, policy: str, allowed: str, denied: str
) -> None:
    settings.AEGIS_ADMIN_SOURCE_CIDRS = policy
    outside = Browser(denied)
    seed_keys(view_clock, [denied], [enrolled.username])
    before = attempt_rows()
    streak = enrolled_streak(enrolled)
    for password in (enrolled.password, "synthetic-wrong-password"):
        response = outside.send(
            "POST", "/api/v1/session", {"username": enrolled.username, "password": password}
        )
        assert_denied(response, "/api/v1/session", "post")
    assert attempt_rows() == before  # no admission slot, no event, no context
    assert enrolled_streak(enrolled) == streak  # nothing verified, nothing counted
    assert (
        "next"
        not in outside.send(
            "POST",
            "/api/v1/session",
            {"username": enrolled.username, "password": enrolled.password},
        ).json()
    )
    inside = Browser(allowed)
    done = sign_in(inside, enrolled, view_clock)
    assert done.status_code == 200 and done.json()["next"] == "done"


def enrolled_streak(admin: Admin) -> int:
    from identity.models import Account

    return Account.objects.get(username=admin.username).failed_streak


@pytestmark_db
def test_csrf_is_still_checked_first(enrolled: Admin, settings: Settings) -> None:
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "192.0.2.0/28"
    response = Browser("198.51.100.9").send(
        "POST",
        "/api/v1/session",
        {"username": enrolled.username, "password": enrolled.password},
        csrf=False,
    )
    assert response.status_code == 403
    assert response.json()["code"] == "csrf-failed"


@pytestmark_db
def test_second_factor_from_outside_is_refused_and_consumes_nothing(
    enrolled: Admin, view_clock: Clock, settings: Settings
) -> None:
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "192.0.2.0/28"
    browser = Browser("192.0.2.5")
    first = browser.send(
        "POST", "/api/v1/session", {"username": enrolled.username, "password": enrolled.password}
    )
    assert first.status_code == 200
    context = PendingSecondFactor.objects.get()
    seed_keys(view_clock, ["198.51.100.20"], [enrolled.username])
    before = attempt_rows()
    browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"] = "198.51.100.20"  # the source changed
    for body in (
        {"totp_code": code_at(enrolled.secret, view_clock())},
        {"recovery_code": enrolled.recovery_codes[0]},
    ):
        denied = browser.send("POST", "/api/v1/session/second_factor", body)
        assert_denied(denied, "/api/v1/session/second_factor", "post")
    assert attempt_rows() == before
    assert PendingSecondFactor.objects.get().attempts == context.attempts
    assert not SessionRecord.objects.exists()
    browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"] = "192.0.2.5"
    done = browser.send(
        "POST",
        "/api/v1/session/second_factor",
        {"recovery_code": enrolled.recovery_codes[0]},  # not consumed by the refused attempt
    )
    assert done.status_code == 200 and done.json()["next"] == "enrol_totp"


@pytestmark_db
def test_setup_from_outside_is_refused_before_the_token_is_used(
    view_clock: Clock, settings: Settings
) -> None:
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "192.0.2.0/28"
    token = secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=view_clock)
    seed_keys(view_clock, ["203.0.113.5"])
    before = attempt_rows()
    outside = Browser("203.0.113.5")
    assert_denied(
        outside.send("POST", "/api/v1/setup/token", {"token": token}),
        "/api/v1/setup/token",
        "post",
    )
    complete = {
        "username": "admin",
        "display_name": "Synthetic Administrator",
        "password": "synthetic-" + secrets.token_hex(10),
        "totp_code": "123456",
    }
    assert_denied(
        outside.send("POST", "/api/v1/setup/complete", complete),
        "/api/v1/setup/complete",
        "post",
    )
    assert attempt_rows() == before
    assert EnrolmentState.objects.get().state == EnrolmentState.OPEN
    inside = Browser("192.0.2.3")
    started = inside.send("POST", "/api/v1/setup/token", {"token": token})
    assert started.status_code == 200  # the token still works from an allowed source
    secret = secret_bytes(started.json()["totp"]["secret"])
    complete["totp_code"] = code_at(secret, view_clock())
    assert inside.send("POST", "/api/v1/setup/complete", complete).status_code == 201


@pytestmark_db
def test_a_live_session_used_from_outside_loses_its_capability_there(
    enrolled: Admin, view_clock: Clock, settings: Settings
) -> None:
    browser = Browser("192.0.2.5")
    assert sign_in(browser, enrolled, view_clock).json()["next"] == "done"
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "192.0.2.0/28"  # policy enabled while signed in
    assert browser.get("/api/v1/session").status_code == 200
    browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"] = "198.51.100.30"
    current = browser.get("/api/v1/session")
    assert current.status_code == 401  # revision 5 declares 401, not 403
    assert parity_errors("/api/v1/session", "get", current) == []
    assert_denied(browser.send("POST", "/api/v1/session/totp"), "/api/v1/session/totp", "post")
    assert_denied(
        browser.send("POST", "/api/v1/session/totp/confirm", {"totp_code": "123456"}),
        "/api/v1/session/totp/confirm",
        "post",
    )
    del browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"]  # unknown address: denied too
    assert_denied(browser.send("POST", "/api/v1/session/totp"), "/api/v1/session/totp", "post")
    browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"] = "192.0.2.5"
    assert browser.get("/api/v1/session").status_code == 200  # not revoked, only refused
    browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"] = "198.51.100.30"
    assert browser.send("DELETE", "/api/v1/session").status_code == 204  # sign-out always
    assert not SessionRecord.objects.exists()


# --- D7: relay mode ----------------------------------------------------------------------------


@pytestmark_db
def test_relay_with_attestation_uses_the_caddy_value(
    enrolled: Admin, view_clock: Clock, settings: Settings
) -> None:
    settings.AEGIS_PROXY_MODE = "relay"
    settings.AEGIS_CLIENT_ADDRESS = "relay-trusted"
    settings.AEGIS_RELAY_TRUSTED_CIDRS = "172.31.250.10/32"
    browser = Browser("198.51.100.44", REMOTE_ADDR="172.31.0.2")
    assert sign_in(browser, enrolled, view_clock).json()["next"] == "done"
    assert SessionRecord.objects.get().client_address == "198.51.100.44"


@pytestmark_db
def test_relay_without_attestation_disables_identity_handlers(
    enrolled: Admin, view_clock: Clock, settings: Settings, client: Any
) -> None:
    browser = Browser("192.0.2.5")
    assert sign_in(browser, enrolled, view_clock).json()["next"] == "done"
    settings.AEGIS_PROXY_MODE = "relay"
    settings.AEGIS_CLIENT_ADDRESS = None
    seed_keys(view_clock, ["192.0.2.6", "192.0.2.5"], ["a", enrolled.username])
    before = attempt_rows()
    sessions = SessionRecord.objects.count()
    other = Browser("192.0.2.6")
    calls = [
        (other, "post", "/api/v1/setup/token", {"token": "x" * 43}),
        (other, "post", "/api/v1/setup/complete", {}),
        (other, "post", "/api/v1/session", {"username": "a", "password": "b"}),
        (other, "post", "/api/v1/session/second_factor", {"totp_code": "123456"}),
        (browser, "post", "/api/v1/session/totp", None),
        (browser, "post", "/api/v1/session/totp/confirm", {"totp_code": "123456"}),
    ]
    for who, method, path, body in calls:
        response = who.send(method.upper(), path, body)
        assert response.status_code == 503, path
        assert response.json()["code"] == "identity-unavailable"
        assert parity_errors(path, method, response) == []
    current = browser.get("/api/v1/session")
    assert current.status_code == 401
    assert parity_errors("/api/v1/session", "get", current) == []
    assert attempt_rows() == before  # no handler ran: no slot, no event, no context
    assert SessionRecord.objects.count() == sessions
    assert other.get("/api/v1/auth/csrf").status_code == 200
    ready = client.get("/readyz").json()
    assert ready["identity"] == {
        "state": "unavailable",
        "reason": "relay client address not configured",
        "proxy_mode": "relay",
        "admin_source_policy": "unset",
        "proxy_peer": "configured",
        "proxy_peers": ["172.31.0.2"],  # the test client is loopback: internal detail
        "unexpected_peer_requests": 0,
    }
    assert browser.send("DELETE", "/api/v1/session").status_code == 204  # sign-out works
    assert not SessionRecord.objects.exists()


@pytestmark_db
def test_readiness_reports_the_policy_explicitly(settings: Settings, client: Any) -> None:
    unset = client.get("/readyz").json()["identity"]
    assert unset == {
        "state": "available",
        "reason": None,
        "proxy_mode": "integrated",
        "admin_source_policy": "unset",
        "proxy_peer": "configured",
        "proxy_peers": ["172.31.0.2"],  # the test client is loopback: internal detail
        "unexpected_peer_requests": 0,
    }
    settings.AEGIS_ADMIN_SOURCE_CIDRS = "192.0.2.0/28 2001:db8:1::/64"
    assert client.get("/readyz").json()["identity"]["admin_source_policy"] == (
        "enforced (2 networks)"
    )
