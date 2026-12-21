# SPDX-License-Identifier: AGPL-3.0-only
"""PO-011 corrections of I3b: F-056 (a denied request must not refresh a session's idle time),
F-057 (a missing or malformed client address is refused even without a source policy) and the
value-level denial evidence (``identity_tests.denial``).

PostgreSQL with a controlled clock (``view_clock``); synthetic administrator and addresses
from the documentation ranges.
"""

from __future__ import annotations

from typing import Any

import pytest
from pytest_django import Settings

from identity import admission, signin
from identity.models import SessionLevel, SessionRecord, TotpDevice
from identity_tests.conftest import Clock
from identity_tests.denial import differences, django_execute, seed, snapshot
from identity_tests.support import Admin, Browser, code_at, enrol_admin, parity_errors

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

INSIDE = "192.0.2.5"
OUTSIDE = "198.51.100.30"
POLICY = "192.0.2.0/24"
#: Values of X-Aegis-Client-Ip that are not one valid address (None: header absent). A
#: duplicated header reaches the app comma-joined, as WSGI joins repeated headers.
NOT_AN_ADDRESS = [
    None,
    "",
    "192.0.2.5, 192.0.2.6",
    "192.0.2.5,192.0.2.5",
    "999.1.1.1",
    "192.0.2.5%eth0",
    " 192.0.2.5",
    "fe80::1%eth0",
    "unknown",
]
TOTP_PATH = "/api/v1/session/totp"
CONFIRM_PATH = "/api/v1/session/totp/confirm"


@pytest.fixture
def enrolled(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    admin = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    return admin


def signed_in(admin: Admin, clock: Clock, level: str) -> Browser:
    """A browser with a session of ``level`` signed in from INSIDE at ``clock()``."""
    browser = Browser(INSIDE)
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200
    body = (
        {"totp_code": code_at(admin.secret, clock())}
        if level == SessionLevel.AUTHENTICATED
        else {"recovery_code": admin.recovery_codes[0]}
    )
    done = browser.send("POST", "/api/v1/session/second_factor", body)
    assert done.status_code == 200
    assert SessionRecord.objects.get().level == level
    return browser


def set_address(browser: Browser, value: str | None) -> None:
    if value is None:
        browser.client.defaults.pop("HTTP_X_AEGIS_CLIENT_IP", None)
    else:
        browser.client.defaults["HTTP_X_AEGIS_CLIENT_IP"] = value


def state() -> dict[str, Any]:
    return snapshot(django_execute)


def last_seen() -> Any:
    return SessionRecord.objects.get().last_seen_at


# --- F-056: denial never refreshes idle time -----------------------------------------------------

#: (name, session level, policy, address, method, path, body, expected status, expected code)
DENIALS = [
    ("read-outside", "authenticated", POLICY, OUTSIDE, "GET", "/api/v1/session", None, 401, None),
    ("read-no-address", "authenticated", None, None, "GET", "/api/v1/session", None, 401, None),
    ("read-restricted", "restricted-recovery", None, INSIDE, "GET", "/api/v1/session", None, 401,
     None),
    ("start-outside", "authenticated", POLICY, OUTSIDE, "POST", TOTP_PATH, None, 403,
     "source-not-allowed"),
    ("start-no-address", "authenticated", None, None, "POST", TOTP_PATH, None, 403,
     "source-not-allowed"),
    ("start-restricted-outside", "restricted-recovery", POLICY, OUTSIDE, "POST", TOTP_PATH, None,
     403, "source-not-allowed"),
    ("confirm-outside", "authenticated", POLICY, OUTSIDE, "POST", CONFIRM_PATH,
     {"totp_code": "123456"}, 403, "source-not-allowed"),
    ("confirm-restricted-outside", "restricted-recovery", POLICY, OUTSIDE, "POST", CONFIRM_PATH,
     {"totp_code": "123456"}, 403, "source-not-allowed"),
    ("confirm-no-address", "authenticated", None, None, "POST", CONFIRM_PATH,
     {"totp_code": "123456"}, 400, "validation-error"),
]  # fmt: skip


def denied(browser: Browser, method: str, path: str, body: Any) -> Any:
    if method == "GET":
        return browser.get(path)
    return browser.send(method, path, body)


@pytest.mark.parametrize(
    ("level", "policy", "address", "method", "path", "body", "status", "code"),
    [d[1:] for d in DENIALS],
    ids=[d[0] for d in DENIALS],
)
def test_a_denial_at_minute_29_leaves_the_idle_expiry_unchanged(
    enrolled: Admin,
    view_clock: Clock,
    settings: Settings,
    level: str,
    policy: str | None,
    address: str | None,
    method: str,
    path: str,
    body: Any,
    status: int,
    code: str | None,
) -> None:
    browser = signed_in(enrolled, view_clock, level)
    settings.AEGIS_ADMIN_SOURCE_CIDRS = policy
    started = last_seen()
    view_clock.advance(minutes=29)
    if address is not None:
        seed(
            django_execute,
            window=admission.window_start(view_clock()),
            address_keys=[admission.address_key(address)],
        )
    set_address(browser, address)
    before = state()
    response = denied(browser, method, path, body)
    assert response.status_code == status
    if code is not None:
        assert response.json()["code"] == code
    assert parity_errors(path, method.lower(), response) == []
    assert differences(before, state()) == []  # last_seen_at included: no refresh
    assert last_seen() == started
    # The original 30-minute idle expiry holds: 90 s later the session is gone even from an
    # allowed address.
    view_clock.advance(seconds=90)
    set_address(browser, INSIDE)
    settings.AEGIS_ADMIN_SOURCE_CIDRS = None
    after = (
        browser.get("/api/v1/session")
        if level == SessionLevel.AUTHENTICATED
        else browser.send("POST", TOTP_PATH)
    )
    assert after.status_code == 401
    assert not SessionRecord.objects.exists()


@pytest.mark.parametrize("level", ["authenticated", "restricted-recovery"])
def test_permitted_activity_at_minute_29_still_extends_the_session(
    enrolled: Admin, view_clock: Clock, settings: Settings, level: str
) -> None:
    browser = signed_in(enrolled, view_clock, level)
    settings.AEGIS_ADMIN_SOURCE_CIDRS = POLICY
    started = last_seen()
    view_clock.advance(minutes=29)
    if level == SessionLevel.AUTHENTICATED:
        assert browser.get("/api/v1/session").status_code == 200
    else:
        assert browser.send("POST", TOTP_PATH).status_code == 200
    assert last_seen() == started + (view_clock() - started)
    view_clock.advance(seconds=90)
    if level == SessionLevel.AUTHENTICATED:
        assert browser.get("/api/v1/session").status_code == 200
    else:
        assert browser.send("POST", TOTP_PATH).status_code == 200


def test_sign_out_from_outside_or_without_an_address_still_ends_the_session(
    enrolled: Admin, view_clock: Clock, settings: Settings
) -> None:
    for address in (OUTSIDE, None):
        browser = signed_in(enrolled, view_clock, SessionLevel.AUTHENTICATED)
        settings.AEGIS_ADMIN_SOURCE_CIDRS = POLICY
        view_clock.advance(minutes=29)
        set_address(browser, address)
        assert browser.send("DELETE", "/api/v1/session").status_code == 204
        assert not SessionRecord.objects.exists()
        settings.AEGIS_ADMIN_SOURCE_CIDRS = None
        view_clock.advance(seconds=30)


def test_authentication_and_csrf_still_come_first(
    enrolled: Admin, view_clock: Clock, settings: Settings
) -> None:
    settings.AEGIS_ADMIN_SOURCE_CIDRS = POLICY
    anonymous = Browser(OUTSIDE)
    set_address(anonymous, None)
    assert anonymous.get("/api/v1/session").status_code == 401
    unauthenticated = anonymous.send("POST", TOTP_PATH)
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["code"] == "unauthenticated"
    browser = signed_in(enrolled, view_clock, SessionLevel.AUTHENTICATED)
    started = last_seen()
    view_clock.advance(minutes=10)
    set_address(browser, OUTSIDE)
    before = state()
    for path, body in ((TOTP_PATH, None), (CONFIRM_PATH, {"totp_code": "123456"})):
        response = browser.send("POST", path, body, csrf=False)
        assert response.status_code == 403
        assert response.json()["code"] == "csrf-failed"
    assert differences(before, state()) == []
    assert last_seen() == started


# --- F-057: the address is required, the policy is optional --------------------------------


@pytest.mark.parametrize("policy", [None, POLICY], ids=["no-policy", "policy"])
@pytest.mark.parametrize("value", NOT_AN_ADDRESS, ids=lambda v: repr(v))
def test_a_session_without_one_valid_address_has_no_capability(
    enrolled: Admin, view_clock: Clock, settings: Settings, policy: str | None, value: str | None
) -> None:
    browser = signed_in(enrolled, view_clock, SessionLevel.AUTHENTICATED)
    settings.AEGIS_ADMIN_SOURCE_CIDRS = policy
    view_clock.advance(minutes=5)
    set_address(browser, value)
    before = state()
    current = browser.get("/api/v1/session")
    assert current.status_code == 401  # revision 5: 401, nothing about the session
    assert parity_errors("/api/v1/session", "get", current) == []
    assert "principal" not in current.json() and "csrf_token" not in current.json()
    start = browser.send("POST", TOTP_PATH)
    assert start.status_code == 403
    assert start.json()["code"] == "source-not-allowed"
    assert parity_errors(TOTP_PATH, "post", start) == []
    assert "secret" not in start.json()
    confirm = browser.send("POST", CONFIRM_PATH, {"totp_code": "123456"})
    assert confirm.status_code == 400
    assert confirm.json()["code"] == "validation-error"
    assert differences(before, state()) == []  # no device, no activity, no event
    assert not TotpDevice.objects.filter(state="pending").exists()
    set_address(browser, INSIDE)  # control: the same session from a valid address
    assert browser.get("/api/v1/session").status_code == 200
    assert browser.send("POST", TOTP_PATH).status_code == 200


# --- evidence: the comparison sees value changes -------------------------------------------


def test_the_denial_check_fails_on_an_increment_without_a_new_row(
    enrolled: Admin, view_clock: Clock
) -> None:
    window = admission.window_start(view_clock())
    seed(
        django_execute,
        window=window,
        address_keys=[admission.address_key(OUTSIDE)],
        account_keys=[admission.account_key(signin.fold(enrolled.username))],
    )
    signed_in(enrolled, view_clock, SessionLevel.AUTHENTICATED)
    for table, statement, changed in (
        (
            "identity_admissioncounter",
            "UPDATE identity_admissioncounter SET attempts = attempts + 1 WHERE kind = 'address'",
            "admission_counters",
        ),
        (
            "identity_admissionbudget",
            "UPDATE identity_admissionbudget SET used = used + 1 WHERE kind = 'account'",
            "admission_budgets",
        ),
        (
            "identity_sessionrecord",
            "UPDATE identity_sessionrecord SET last_seen_at = last_seen_at + interval '1 second'",
            "sessions",
        ),
        (
            "identity_account",
            "UPDATE identity_account SET failed_streak = failed_streak + 1",
            "accounts",
        ),
    ):
        count = f"SELECT count(*) FROM {table}"  # noqa: S608 - fixed table names above
        rows_before = django_execute(count, ())
        before = state()
        django_execute(statement, ())
        assert django_execute(count, ()) == rows_before  # a row count sees nothing
        assert differences(before, state()) == [changed]  # the value check does
