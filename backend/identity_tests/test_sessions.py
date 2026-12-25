# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I2 through the internal API (``apidev.identity_urls``) on PostgreSQL: setup with a
real TOTP device and recovery codes, two-stage sessions with rotation, CSRF, expiry,
sign-out and revocation, recovery codes and TOTP re-enrolment, missing key ring, the in-flight
credential rule, and runtime parity with the revision 6 draft. Synthetic data only.

AC references are the design's section 4 (all O1 statements; I2 verifies them internally).
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import connection

from identity import signin, totp
from identity.enrolment import Origin
from identity.models import (
    Account,
    AdmissionCounter,
    PendingSecondFactor,
    RecoveryCode,
    SecurityEvent,
    SessionRecord,
    TotpDevice,
)
from identity_tests.conftest import Clock
from identity_tests.support import (
    SESSION_COOKIE,
    Admin,
    Browser,
    code_at,
    database_text,
    enrol_admin,
    other_code,
    parity_errors,
    secret_bytes,
    write_marker,
)

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")


def session_store(key: str | None = None) -> Any:
    """A store of the configured engine (the legacy database engine or the F-095 proof)."""
    return import_module(settings.SESSION_ENGINE).SessionStore(key)


def problem_code(response: Any) -> str:
    assert response["Content-Type"] == "application/problem+json"
    return str(response.json()["code"])


def sign_in(browser: Browser, admin: Admin, clock: Clock, **second: str) -> Any:
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200, first.content
    body = second or {"totp_code": code_at(admin.secret, clock())}
    return browser.send("POST", "/api/v1/session/second_factor", body)


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", "/api/v1/session").status_code == 204  # setup session ends
    view_clock.advance(seconds=30)  # the setup code's step is used
    return enrolled


# --- setup (D1 with the real second factor, D4) ------------------------------------------


def test_setup_creates_device_codes_and_a_signed_in_session(view_clock: Clock) -> None:
    browser = Browser()
    browser.csrf()
    admin = enrol_admin(browser, view_clock())
    done = admin.response
    assert parity_errors("/api/v1/setup/complete", "post", done) == []
    assert len(admin.recovery_codes) == 10
    account = Account.objects.get()
    device = TotpDevice.objects.get(account=account)
    assert (device.state, device.confirmed_at) == ("active", view_clock())
    assert device.last_step == totp.step_of(view_clock())  # the setup code cannot be replayed
    assert RecoveryCode.objects.filter(account=account, used_at=None).count() == 10
    cookie = browser.client.cookies[SESSION_COOKIE]
    assert cookie["secure"] and cookie["httponly"] and cookie["samesite"] == "Lax"
    assert cookie["path"] == "/" and not cookie["domain"]
    record = SessionRecord.objects.get()
    assert record.level == "authenticated"
    current = browser.get("/api/v1/session")
    assert current.status_code == 200 and parity_errors("/api/v1/session", "get", current) == []
    assert current.json()["principal"]["id"] == str(account.id)
    state = browser.get("/api/v1/setup")
    assert state.status_code == 404 and problem_code(state) == "setup-unavailable"


def test_setup_token_response_matches_the_draft_and_keeps_internals_server_side(
    view_clock: Clock,
) -> None:
    import secrets as _secrets

    from identity import enrolment
    from identity.enrolment import token_digest

    token = _secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=view_clock)
    browser = Browser()
    started = browser.send("POST", "/api/v1/setup/token", {"token": token})
    assert started.status_code == 200
    assert parity_errors("/api/v1/setup/token", "post", started) == []
    assert set(started.json()) == {"context_expires_at", "totp"}
    shown = started.json()["totp"]["secret"]
    stored = session_store(browser.session_key())["identity.setup"]
    assert set(stored) == {"token_version", "expires_at", "nonce", "sealed_totp"}
    assert shown not in str(stored) and token not in str(stored)


@pytest.mark.parametrize("case", ["wrong-token", "no-context", "after-completion"])
def test_setup_refusals_are_one_generic_409(view_clock: Clock, case: str) -> None:
    browser = Browser()
    if case == "wrong-token":
        response = browser.send("POST", "/api/v1/setup/token", {"token": "x" * 32})
        path = "/api/v1/setup/token"
    elif case == "no-context":
        response = browser.send(
            "POST",
            "/api/v1/setup/complete",
            {"username": "admin", "display_name": "A", "password": "p" * 12, "totp_code": "123456"},
        )
        path = "/api/v1/setup/complete"
    else:
        enrol_admin(Browser(), view_clock())
        response = browser.send("POST", "/api/v1/setup/token", {"token": "x" * 32})
        path = "/api/v1/setup/token"
    assert response.status_code == 409 and problem_code(response) == "setup-unavailable"
    assert parity_errors(path, "post", response) == []


def test_wrong_setup_code_is_refused_and_changes_nothing(view_clock: Clock) -> None:
    import secrets as _secrets

    from identity import enrolment
    from identity.enrolment import token_digest

    token = _secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=view_clock)
    browser = Browser()
    started = browser.send("POST", "/api/v1/setup/token", {"token": token})
    secret = secret_bytes(started.json()["totp"]["secret"])
    body = {
        "username": "admin",
        "display_name": "A",
        "password": "synthetic-" + _secrets.token_hex(8),
    }
    wrong_code = other_code(code_at(secret, view_clock()))
    wrong = browser.send("POST", "/api/v1/setup/complete", {**body, "totp_code": wrong_code})
    assert wrong.status_code == 400
    assert wrong.json()["code"] == "validation-error"  # DEC-029: 400, not 422
    assert wrong.json()["errors"][0]["pointer"] == "#/totp_code"
    assert wrong.json()["errors"][0]["code"] == "totp-code-invalid"
    assert parity_errors("/api/v1/setup/complete", "post", wrong) == []
    assert not Account.objects.exists() and enrolment.state() == "open"


def test_password_outside_the_policy_is_400_validation_error(view_clock: Clock) -> None:
    """DEC-029 on DEV-045 (b): the password policy answers 400 validation-error (not 422)."""
    import secrets as _secrets

    from identity import enrolment
    from identity.enrolment import token_digest

    token = _secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=view_clock)
    browser = Browser("192.0.2.12")
    started = browser.send("POST", "/api/v1/setup/token", {"token": token})
    secret = secret_bytes(started.json()["totp"]["secret"])
    body = {
        "username": "admin",
        "display_name": "A",
        "password": "password1234",  # long enough for the body schema; a common password
        "totp_code": code_at(secret, view_clock()),
    }
    refused = browser.send("POST", "/api/v1/setup/complete", body)
    assert refused.status_code == 400
    assert refused.json()["code"] == "validation-error"
    errors = refused.json()["errors"]
    assert errors and {e["pointer"] for e in errors} == {"#/password"}
    assert all(e["code"].startswith("password-") for e in errors), errors
    assert parity_errors("/api/v1/setup/complete", "post", refused) == []
    assert not Account.objects.exists() and enrolment.state() == "open"


# --- two-stage sign-in and rotation (D5) ----------------------------------------------------


def test_two_stage_sign_in_rotates_session_and_csrf(admin: Admin, view_clock: Clock) -> None:
    browser = Browser()
    anonymous_csrf = browser.csrf()
    first = browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    assert first.status_code == 200 and first.json()["next"] == "second_factor"
    assert parity_errors("/api/v1/session", "post", first) == []
    pre_key = browser.session_key()
    assert pre_key and browser.csrf() != anonymous_csrf  # rotated at the password step
    assert browser.get("/api/v1/session").status_code == 401  # password-verified only
    pre_csrf = browser.csrf()
    done = browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, view_clock())}
    )
    assert done.status_code == 200 and done.json()["next"] == "done"
    assert parity_errors("/api/v1/session/second_factor", "post", done) == []
    assert browser.session_key() not in (None, pre_key)
    assert browser.csrf() != pre_csrf  # rotated at the second factor
    assert browser.get("/api/v1/session").status_code == 200
    stale = Browser()
    stale.client.cookies[SESSION_COOKIE] = pre_key or ""
    assert stale.get("/api/v1/session").status_code == 401
    assert Account.objects.get().failed_streak == 0


def test_every_verification_failure_has_the_same_answer(admin: Admin, view_clock: Clock) -> None:
    answers = []
    unknown = Browser("192.0.2.21").send(
        "POST", "/api/v1/session", {"username": "nobody", "password": admin.password}
    )
    wrong = Browser("192.0.2.22").send(
        "POST", "/api/v1/session", {"username": admin.username, "password": "wrong-password-1"}
    )
    browser = Browser("192.0.2.23")
    browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    current = code_at(admin.secret, view_clock())
    bad_code = browser.send(
        "POST",
        "/api/v1/session/second_factor",
        {"totp_code": other_code(current)},
    )
    bad_recovery = browser.send(
        "POST", "/api/v1/session/second_factor", {"recovery_code": "AAAA-AAAA-AAAA-AAAA"}
    )
    no_context = Browser("192.0.2.24").send(
        "POST", "/api/v1/session/second_factor", {"totp_code": current}
    )
    for response in (unknown, wrong, bad_code, bad_recovery, no_context):
        assert response.status_code == 401
        assert response["WWW-Authenticate"] == 'AEGIS-Session realm="aegis"'
        body = response.json()
        answers.append({k: v for k, v in body.items() if k != "request_id"})
    assert all(a == answers[0] for a in answers)
    assert answers[0] == {
        "type": "urn:aegis:problem:invalid-credentials",
        "title": "Sign-in failed",
        "status": 401,
        "code": "invalid-credentials",
    }
    assert parity_errors("/api/v1/session", "post", unknown) == []


def test_totp_replay_and_concurrent_same_code(admin: Admin, view_clock: Clock) -> None:
    code = code_at(admin.secret, view_clock())
    assert sign_in(Browser("192.0.2.31"), admin, view_clock, totp_code=code).status_code == 200
    replay = sign_in(Browser("192.0.2.32"), admin, view_clock, totp_code=code)
    assert replay.status_code == 401
    # CC-6: two contexts submit the same next code at the same time: at most one is accepted.
    view_clock.advance(seconds=30)
    contexts: list[str] = []
    for _ in range(2):
        contexts.append(
            str(
                signin.password_step(
                    admin.username,
                    admin.password,
                    address="192.0.2.33",
                    clock=view_clock,
                    origin=Origin(),
                ).id
            )
        )
    code = code_at(admin.secret, view_clock())
    barrier = threading.Barrier(len(contexts))
    outcomes: list[str] = []

    def submit(context_id: str) -> None:
        barrier.wait()
        try:
            signin.second_factor_step(
                context_id,
                totp_code=code,
                recovery_code=None,
                address="192.0.2.33",
                clock=view_clock,
                origin=Origin(),
                create_session=lambda verified: None,
            )
            outcomes.append("accepted")
        except signin.InvalidCredentialsError:
            outcomes.append("refused")
        finally:
            connection.close()

    threads = [threading.Thread(target=submit, args=(c,)) for c in contexts]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["accepted", "refused"]


def test_password_verified_context_expires_and_allows_five_codes(
    admin: Admin, view_clock: Clock
) -> None:
    browser = Browser("192.0.2.41")
    browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    view_clock.advance(minutes=5)
    late = browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, view_clock())}
    )
    assert late.status_code == 401
    view_clock.advance(minutes=15)  # new admission window for the account
    browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    good = code_at(admin.secret, view_clock())
    bad = other_code(good)
    for _ in range(5):
        response = browser.send("POST", "/api/v1/session/second_factor", {"totp_code": bad})
        assert response.status_code == 401
    assert not PendingSecondFactor.objects.exists()  # discarded after the fifth
    sixth = browser.send("POST", "/api/v1/session/second_factor", {"totp_code": good})
    assert sixth.status_code == 401
    account_row = AdmissionCounter.objects.filter(kind="account").latest("window_start")
    assert account_row.attempts == 1 + 5  # the sixth code took no account slot


# --- expiry and revocation (D5, D9) ---------------------------------------------------------


def test_idle_expiry_deletes_the_session(admin: Admin, view_clock: Clock) -> None:
    browser = Browser("192.0.2.51")
    assert sign_in(browser, admin, view_clock).status_code == 200
    key = browser.session_key()
    view_clock.advance(minutes=29)
    assert browser.get("/api/v1/session").status_code == 200
    view_clock.advance(minutes=30)
    expired = browser.get("/api/v1/session")
    assert expired.status_code == 401 and problem_code(expired) == "unauthenticated"
    assert not SessionRecord.objects.exists()
    assert not session_store().exists(key or "")
    assert SecurityEvent.objects.filter(action="session-expired").count() == 1


def test_absolute_expiry_after_twelve_hours_of_activity(admin: Admin, view_clock: Clock) -> None:
    browser = Browser("192.0.2.52")
    assert sign_in(browser, admin, view_clock).status_code == 200
    started = SessionRecord.objects.get().created_at
    while view_clock() < started + timedelta(hours=12) - timedelta(minutes=20):
        view_clock.advance(minutes=20)
        assert browser.get("/api/v1/session").status_code == 200
    view_clock.now = started + timedelta(hours=12)
    assert browser.get("/api/v1/session").status_code == 401
    assert not SessionRecord.objects.exists()


def test_last_seen_is_written_at_most_once_a_minute(admin: Admin, view_clock: Clock) -> None:
    browser = Browser("192.0.2.53")
    sign_in(browser, admin, view_clock)
    first = SessionRecord.objects.get().last_seen_at
    view_clock.advance(seconds=30)
    browser.get("/api/v1/session")
    assert SessionRecord.objects.get().last_seen_at == first
    view_clock.advance(seconds=31)
    browser.get("/api/v1/session")
    assert SessionRecord.objects.get().last_seen_at == view_clock()


def test_sign_out_revokes_registry_and_session_row(admin: Admin, view_clock: Clock) -> None:
    browser = Browser("192.0.2.54")
    sign_in(browser, admin, view_clock)
    key = browser.session_key()
    copy = Browser("192.0.2.55")
    copy.client.cookies[SESSION_COOKIE] = key or ""
    assert copy.get("/api/v1/session").status_code == 200
    unprotected = browser.send("DELETE", "/api/v1/session", csrf=False)
    assert unprotected.status_code == 403 and problem_code(unprotected) == "csrf-failed"
    out = browser.send("DELETE", "/api/v1/session")
    assert out.status_code == 204 and parity_errors("/api/v1/session", "delete", out) == []
    assert not SessionRecord.objects.exists() and not session_store().exists(key or "")
    assert copy.get("/api/v1/session").status_code == 401
    again = Browser("192.0.2.56").send("DELETE", "/api/v1/session")
    assert again.status_code == 204  # idempotent without a session


def test_changed_credentials_refuse_in_flight_sign_in_and_live_sessions(
    admin: Admin, view_clock: Clock
) -> None:
    live = Browser("192.0.2.57")
    sign_in(live, admin, view_clock)
    view_clock.advance(seconds=30)
    browser = Browser("192.0.2.58")
    browser.send(
        "POST", "/api/v1/session", {"username": admin.username, "password": admin.password}
    )
    # Stand-in for the I3 host recovery commit: the revocation point changes.
    Account.objects.update(credential_version=2)
    response = browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": code_at(admin.secret, view_clock())}
    )
    assert response.status_code == 401
    assert SessionRecord.objects.count() == 1  # only the earlier session, and it is stale:
    assert live.get("/api/v1/session").status_code == 401
    assert not SessionRecord.objects.exists()
    device = TotpDevice.objects.get()
    assert device.last_step != totp.step_of(view_clock())  # the refused step was rolled back


# --- recovery codes and TOTP re-enrolment (D4, D5) -----------------------------------------


def test_recovery_code_restricts_then_reenrolment_replaces_everything(
    admin: Admin, view_clock: Clock
) -> None:
    other = Browser("192.0.2.61")
    sign_in(other, admin, view_clock)
    view_clock.advance(seconds=30)
    browser = Browser("192.0.2.62")
    used = admin.recovery_codes[0]
    restricted = sign_in(browser, admin, view_clock, recovery_code=used.lower())
    assert restricted.status_code == 200 and restricted.json() == {"next": "enrol_totp"}
    assert parity_errors("/api/v1/session/second_factor", "post", restricted) == []
    assert browser.get("/api/v1/session").status_code == 401  # restricted to re-enrolment
    view_clock.advance(minutes=15)
    reuse = sign_in(Browser("192.0.2.63"), admin, view_clock, recovery_code=used)
    assert reuse.status_code == 401  # consumed once
    start = browser.send("POST", "/api/v1/session/totp")
    assert start.status_code == 200 and parity_errors("/api/v1/session/totp", "post", start) == []
    from identity_tests.support import secret_bytes

    new_secret = secret_bytes(start.json()["secret"])
    wrong = browser.send(
        "POST", "/api/v1/session/totp/confirm", {"totp_code": code_at(admin.secret, view_clock())}
    )
    assert wrong.status_code == 400  # a code of the old device does not confirm the new one
    assert wrong.json()["code"] == "validation-error"
    assert [(e["pointer"], e["code"]) for e in wrong.json()["errors"]] == [
        ("#/totp_code", "totp-code-invalid")
    ]
    assert parity_errors("/api/v1/session/totp/confirm", "post", wrong) == []
    key_before = browser.session_key()
    confirmed = browser.send(
        "POST", "/api/v1/session/totp/confirm", {"totp_code": code_at(new_secret, view_clock())}
    )
    assert confirmed.status_code == 200, confirmed.content
    assert parity_errors("/api/v1/session/totp/confirm", "post", confirmed) == []
    new_codes = confirmed.json()["recovery_codes"]
    assert len(new_codes) == 10 and not set(new_codes) & set(admin.recovery_codes)
    assert browser.session_key() != key_before
    assert browser.get("/api/v1/session").status_code == 200  # restriction lifted
    assert other.get("/api/v1/session").status_code == 401  # other sessions revoked
    view_clock.advance(minutes=15)
    old_device = sign_in(
        Browser("192.0.2.64"), admin, view_clock, totp_code=code_at(admin.secret, view_clock())
    )
    assert old_device.status_code == 401
    old_code = sign_in(
        Browser("192.0.2.65"), admin, view_clock, recovery_code=admin.recovery_codes[1]
    )
    assert old_code.status_code == 401
    new_device = sign_in(
        Browser("192.0.2.66"), admin, view_clock, totp_code=code_at(new_secret, view_clock())
    )
    assert new_device.status_code == 200 and new_device.json()["next"] == "done"
    actions = set(SecurityEvent.objects.values_list("action", flat=True))
    assert {"recovery-code-used", "totp-enrolled", "session-revoked"} <= actions


def test_totp_enrolment_needs_a_session_before_csrf(view_clock: Clock) -> None:
    browser = Browser()
    for path in ("/api/v1/session/totp", "/api/v1/session/totp/confirm"):
        response = browser.send("POST", path, csrf=False, origin=None)
        assert response.status_code == 401 and problem_code(response) == "unauthenticated"


# --- CSRF and request bodies (ADR-014) ------------------------------------------------------


@pytest.mark.parametrize("case", ["no-header", "cross-origin", "no-cookie", "cross-site-fetch"])
def test_pre_authentication_steps_need_the_csrf_conditions(admin: Admin, case: str) -> None:
    browser = Browser("192.0.2.71")
    before = AdmissionCounter.objects.count()
    body = {"username": admin.username, "password": admin.password}
    if case == "no-header":
        response = browser.send("POST", "/api/v1/session", body, csrf=False)
    elif case == "cross-origin":
        response = browser.send("POST", "/api/v1/session", body, origin="https://evil.example")
    elif case == "no-cookie":  # login CSRF: a token without the matching cookie
        token = browser.csrf()
        browser.client.cookies.pop("csrftoken")
        response = browser.client.generic(
            "POST",
            "/api/v1/session",
            b'{"username": "admin", "password": "x"}',
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_ORIGIN="https://aegis.example.test",
        )
    else:
        browser.csrf()
        response = browser.client.generic(
            "POST",
            "/api/v1/session",
            b"{}",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=browser.csrf(),
            HTTP_ORIGIN="https://aegis.example.test",
            HTTP_SEC_FETCH_SITE="cross-site",
        )
    assert response.status_code == 403 and problem_code(response) == "csrf-failed"
    assert AdmissionCounter.objects.count() == before  # refused before admission


def test_bodies_are_closed_and_json_only(admin: Admin) -> None:
    browser = Browser("192.0.2.72")
    before = AdmissionCounter.objects.count()
    form = browser.send(
        "POST",
        "/api/v1/session",
        raw=b"username=admin&password=x",
        content_type="application/x-www-form-urlencoded",
    )
    assert form.status_code == 415
    extra = browser.send("POST", "/api/v1/session", {"username": "a", "password": "b", "x": 1})
    assert extra.status_code == 400
    assert extra.json()["errors"] == [
        {"pointer": "#/x", "code": "unknown-field", "detail": "This field is not allowed."}
    ]
    both = browser.send(
        "POST", "/api/v1/session/second_factor", {"totp_code": "123456", "recovery_code": "A" * 16}
    )
    assert both.status_code == 400
    assert AdmissionCounter.objects.count() == before


# --- key ring missing: fail closed, no fallback (D9) ----------------------------------------


def test_missing_key_ring_fails_closed(admin: Admin, view_clock: Clock, key_ring: Path) -> None:
    for path in key_ring.iterdir():
        path.unlink()
    browser = Browser("192.0.2.81")
    response = sign_in(browser, admin, view_clock)
    assert response.status_code == 503 and problem_code(response) == "identity-unavailable"
    assert parity_errors("/api/v1/session/second_factor", "post", response) == []
    assert not SessionRecord.objects.exists()  # no password-only session
    assert browser.get("/api/v1/session").status_code == 401


@pytest.mark.parametrize("second", ["totp", "recovery"])
def test_non_ascii_active_marker_fails_closed_without_consuming_a_code(
    admin: Admin,
    view_clock: Clock,
    key_ring: Path,
    second: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """F-051 over HTTP: a corrupt marker is 503 identity-unavailable, like a missing ring."""
    caplog.set_level(logging.DEBUG)
    device = TotpDevice.objects.get(state="active")
    step_before = device.last_step
    marker_bytes = b"\xc3\xa9" + b"\xff" * 14
    write_marker(key_ring, marker_bytes)
    body = (
        {"totp_code": code_at(admin.secret, view_clock())}
        if second == "totp"
        else {"recovery_code": admin.recovery_codes[0]}
    )
    browser = Browser("192.0.2.82")
    response = sign_in(browser, admin, view_clock, **body)
    assert response.status_code == 503 and problem_code(response) == "identity-unavailable"
    assert parity_errors("/api/v1/session/second_factor", "post", response) == []
    assert "ASCII" not in response.content.decode() and "\\x" not in response.content.decode()
    assert not SessionRecord.objects.exists()  # no authenticated session, no fallback
    assert browser.get("/api/v1/session").status_code == 401
    device.refresh_from_db()
    assert device.last_step == step_before  # the TOTP step is not consumed
    assert RecoveryCode.objects.filter(used_at__isnull=False).count() == 0  # nor a code
    logs = "\n".join(r.getMessage() for r in caplog.records)
    stored = database_text()
    for leak in (marker_bytes.hex(), repr(marker_bytes), "\u00e9", "\ufffd"):
        assert leak not in logs and leak not in stored
    # Repaired marker: the same code now signs in (it was never spent).
    (active_id,) = [p.stem for p in key_ring.glob("*.key")]
    write_marker(key_ring, active_id.encode())
    retry = sign_in(Browser("192.0.2.83"), admin, view_clock, **body)
    assert retry.status_code == 200, retry.content


def test_setup_needs_the_key_ring(view_clock: Clock, settings: Any) -> None:
    import secrets as _secrets

    from identity import enrolment
    from identity.enrolment import token_digest

    settings.AEGIS_IDENTITY_KEYRING_DIR = None
    token = _secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=view_clock)
    response = Browser().send("POST", "/api/v1/setup/token", {"token": token})
    assert response.status_code == 503 and problem_code(response) == "identity-unavailable"


# --- secrets stay out of logs, events and the database (AC-44/AC-50 for I2 paths) -----------


def test_i2_secrets_appear_nowhere(view_clock: Clock, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    browser = Browser("192.0.2.91")
    admin = enrol_admin(browser, view_clock())
    view_clock.advance(seconds=30)
    sign_in(Browser("192.0.2.92"), admin, view_clock)
    sign_in(Browser("192.0.2.93"), admin, view_clock, recovery_code=admin.recovery_codes[0])
    sign_in(Browser("192.0.2.94"), admin, view_clock, totp_code="000000")
    shown_secret = totp.secret_text(admin.secret)
    canaries = [admin.password, shown_secret, *[c.replace("-", "") for c in admin.recovery_codes]]
    canaries += admin.recovery_codes
    logs = "\n".join(r.getMessage() for r in caplog.records)
    stored = database_text()
    store = session_store()
    sessions = "\n".join(str(store.decode(s.session_data)) for s in store.model.objects.all())
    events = "\n".join(str(e) + e.target for e in SecurityEvent.objects.all())
    for canary in canaries:
        assert canary not in logs and canary not in stored and canary not in sessions
        assert canary not in events
    assert admin.secret.hex() not in stored
