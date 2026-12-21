# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-029 D5/D8 activity definition (COORD-20261221-PO-012), made explicit before O1.

A request by an authorised caller (valid session of a permitted level, CSRF, body and client
address admitted, ADR-034 D7/D8) is session activity even when the operation then refuses it:
a later admission refusal (429) or a wrong TOTP code (400) extends the idle timeout like a
successful request (``signin.record_activity``). Activity never moves the absolute expiry
(12 hours from sign-in, D5). Requests refused at the boundary are not activity (F-056,
``test_source_corrections.py``). PostgreSQL with a controlled clock; synthetic data only.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from identity.models import SessionLevel, SessionRecord
from identity.signin import ABSOLUTE_TIMEOUT
from identity_tests.conftest import Clock
from identity_tests.support import Admin, Browser, code_at, enrol_admin
from identity_tests.test_source_corrections import CONFIRM_PATH, TOTP_PATH, signed_in

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")


@pytest.fixture
def enrolled(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    admin = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204
    view_clock.advance(seconds=30)
    return admin


def record() -> SessionRecord:
    return SessionRecord.objects.get()


def wrong(admin: Admin, clock: Clock) -> dict[str, str]:
    """A code that is certainly not valid for the pending device (it is new, so any code
    from the old secret shifted out of range does not match)."""
    return {"totp_code": f"{(int(code_at(admin.secret, clock())) + 500_000) % 10**6:06d}"}


def still_valid(browser: Browser, level: str) -> int:
    if level == SessionLevel.AUTHENTICATED:
        return int(browser.get("/api/v1/session").status_code)
    return int(browser.send("POST", TOTP_PATH).status_code)


@pytest.mark.parametrize("level", ["authenticated", "restricted-recovery"])
def test_wrong_code_by_an_authorised_caller_is_activity(
    enrolled: Admin, view_clock: Clock, level: str
) -> None:
    browser = signed_in(enrolled, view_clock, level)
    assert browser.send("POST", TOTP_PATH).status_code == 200  # a pending device to confirm
    absolute = record().absolute_expiry
    view_clock.advance(minutes=29)
    refused = browser.send("POST", CONFIRM_PATH, wrong(enrolled, view_clock))
    assert refused.status_code == 400
    assert refused.json()["code"] == "validation-error"
    assert record().last_seen_at == view_clock()  # the refused confirmation was activity
    assert record().absolute_expiry == absolute
    view_clock.advance(seconds=90)  # past the idle limit counted from the earlier activity
    assert still_valid(browser, level) == 200


def test_admission_refusal_of_an_authorised_caller_is_activity(
    enrolled: Admin, view_clock: Clock
) -> None:
    """The account budget (10 per window, D6) is spent by wrong confirmations; a later 429 in
    the same window still extends the idle timeout and leaves the absolute expiry alone."""
    browser = signed_in(enrolled, view_clock, SessionLevel.AUTHENTICATED)
    assert browser.send("POST", TOTP_PATH).status_code == 200
    absolute = record().absolute_expiry
    statuses = []
    for _ in range(15):
        statuses.append(browser.send("POST", CONFIRM_PATH, wrong(enrolled, view_clock)).status_code)
        if statuses[-1] == 429:
            break
    assert statuses[-1] == 429 and set(statuses[:-1]) == {400}
    view_clock.advance(minutes=9)  # same aligned 15-minute window: still refused
    throttled = browser.send("POST", CONFIRM_PATH, wrong(enrolled, view_clock))
    assert throttled.status_code == 429
    assert record().last_seen_at == view_clock()
    assert record().absolute_expiry == absolute
    view_clock.advance(minutes=29, seconds=30)  # 38.5 min after the burst, 29.5 after the 429
    assert browser.get("/api/v1/session").status_code == 200


def test_activity_never_moves_the_absolute_expiry(enrolled: Admin, view_clock: Clock) -> None:
    browser = signed_in(enrolled, view_clock, SessionLevel.AUTHENTICATED)
    signed_at = view_clock()
    absolute = record().absolute_expiry
    assert absolute == signed_at + ABSOLUTE_TIMEOUT
    while view_clock() + timedelta(minutes=25) < absolute:
        view_clock.advance(minutes=25)
        assert browser.get("/api/v1/session").status_code == 200
        assert record().absolute_expiry == absolute
    view_clock.advance(minutes=25)  # active all along, but past the absolute expiry
    assert view_clock() >= absolute
    assert browser.get("/api/v1/session").status_code == 401
    assert not SessionRecord.objects.exists()
