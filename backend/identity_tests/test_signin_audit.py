# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 F-062 (COORD-20261222-PO-006): the password-verified context and its success event
are one transaction, and the sign-in events are asserted row by row (WP-006 gap G2).

Through the internal views with a controlled clock: for ``sign-in-password-verified``,
``sign-in-completed``, ``sign-in-failed`` and ``session-signed-out``, every stored field is
compared with its expected value: actor, action, target, time, outcome, client address and
request id (the response's ``X-Request-ID``). An audit-sink failure at the success event
leaves no context, answers 503 ``identity-unavailable`` without a session or context cookie
value, and neither the response nor the log carries the password or the injected text.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.db import OperationalError

from aegis.api.request_id import HEADER
from identity.models import Account, PendingSecondFactor, SecurityEvent, SessionRecord
from identity_tests.conftest import Clock
from identity_tests.support import Admin, Browser, code_at, enrol_admin

pytestmark = pytest.mark.usefixtures("fresh_state", "key_ring")

ME = "/api/v1/session"
SECOND = "/api/v1/session/second_factor"
ADDRESS = "192.0.2.77"
CANARY = "canary-audit-" + secrets.token_hex(8)
FIELDS = ("actor", "action", "target", "occurred_at", "outcome", "client_address", "request_id")


@pytest.fixture
def admin(view_clock: Clock) -> Admin:
    browser = Browser("192.0.2.1")
    enrolled = enrol_admin(browser, view_clock())
    assert browser.send("DELETE", ME).status_code == 204
    view_clock.advance(seconds=30)
    return enrolled


@pytest.fixture
def failing_audit(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    """``SecurityEvent.objects.create`` fails for the chosen action; the error text quotes
    a canary so that any diagnostic echoing it is caught."""
    real = SecurityEvent.objects.create
    failing: set[str] = set()

    def create(**kwargs: Any) -> SecurityEvent:
        if kwargs.get("action") in failing:
            raise OperationalError(f"audit sink down near '{CANARY}'")
        return real(**kwargs)

    monkeypatch.setattr(SecurityEvent.objects, "create", create)
    yield failing.add


def new_events(since: int) -> list[dict[str, Any]]:
    return list(SecurityEvent.objects.filter(id__gt=since).order_by("id").values(*FIELDS))


def last_id() -> int:
    newest = SecurityEvent.objects.order_by("-id").values_list("id", flat=True).first()
    return int(newest or 0)


def row(account: str, action: str, target: str, at: Any, outcome: str, rid: str) -> dict[str, Any]:
    return {
        "actor": account,
        "action": action,
        "target": target,
        "occurred_at": at,
        "outcome": outcome,
        "client_address": ADDRESS,
        "request_id": rid,
    }


# --- G2: row assertions --------------------------------------------------------------------


def test_successful_sign_in_and_sign_out_rows(admin: Admin, view_clock: Clock) -> None:
    account = str(Account.objects.get(username=admin.username).id)
    browser = Browser(ADDRESS)
    start = last_id()
    first_at = view_clock()
    first = browser.send("POST", ME, {"username": admin.username, "password": admin.password})
    assert first.status_code == 200
    view_clock.advance(seconds=31)
    second_at = view_clock()
    second = browser.send("POST", SECOND, {"totp_code": code_at(admin.secret, second_at)})
    assert second.status_code == 200
    view_clock.advance(seconds=31)
    out_at = view_clock()
    out = browser.send("DELETE", ME)
    assert out.status_code == 204
    assert new_events(start) == [
        row(account, "sign-in-password-verified", "", first_at, "success", first[HEADER]),
        row(
            account,
            "sign-in-completed",
            "level:authenticated",
            second_at,
            "success",
            second[HEADER],
        ),
        row(account, "session-signed-out", "", out_at, "success", out[HEADER]),
    ]
    assert all(len(r) == 32 for r in (first[HEADER], second[HEADER], out[HEADER]))


def test_failed_sign_in_rows(admin: Admin, view_clock: Clock) -> None:
    """Wrong password, unknown user and wrong code: actor ``anonymous``, outcome ``failed``;
    the target names the account id only when it exists (no username, no password)."""
    account = str(Account.objects.get(username=admin.username).id)
    browser = Browser(ADDRESS)
    start = last_id()
    at = view_clock()
    wrong = browser.send("POST", ME, {"username": admin.username, "password": CANARY})
    unknown = browser.send("POST", ME, {"username": "nobody-here", "password": CANARY})
    assert (wrong.status_code, unknown.status_code) == (401, 401)
    ok = browser.send("POST", ME, {"username": admin.username, "password": admin.password})
    assert ok.status_code == 200
    bad_code = f"{(int(code_at(admin.secret, at)) + 500_000) % 10**6:06d}"
    refused = browser.send("POST", SECOND, {"totp_code": bad_code})
    assert refused.status_code == 401
    failed = ("anonymous", "sign-in-failed")
    assert new_events(start) == [
        {**row(*failed, f"account:{account}", at, "failed", wrong[HEADER])},
        {**row(*failed, "", at, "failed", unknown[HEADER])},
        row(account, "sign-in-password-verified", "", at, "success", ok[HEADER]),
        {**row(*failed, f"account:{account}", at, "failed", refused[HEADER])},
    ]
    stored = repr(list(SecurityEvent.objects.values_list(*FIELDS)))
    assert CANARY not in stored and admin.password not in stored and "nobody" not in stored


# --- F-062: context and success event are atomic ---------------------------------------------


def test_audit_failure_leaves_no_context_and_fails_closed(
    admin: Admin,
    view_clock: Clock,
    failing_audit: Callable[[str], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    failing_audit("sign-in-password-verified")
    browser = Browser(ADDRESS)
    start = last_id()
    contexts = PendingSecondFactor.objects.count()
    with caplog.at_level(logging.DEBUG):
        response = browser.send(
            "POST", ME, {"username": admin.username, "password": admin.password}
        )
    assert PendingSecondFactor.objects.count() == contexts == 0, "orphan context"
    assert response.status_code == 503
    body = response.json()
    assert (body["code"], body["status"]) == ("identity-unavailable", 503)
    assert new_events(start) == []
    assert not SessionRecord.objects.exists()
    # The context id never reaches the browser: the next step has nothing to continue.
    follow = browser.send("POST", SECOND, {"totp_code": code_at(admin.secret, view_clock())})
    assert follow.status_code == 401
    text = response.content.decode() + "\n".join(r.getMessage() for r in caplog.records)
    assert CANARY not in text and admin.password not in text
    assert any(
        "action=sign-in-password-verified, error=OperationalError" in r.getMessage()
        for r in caplog.records
    )


def test_sign_in_works_again_once_the_audit_sink_is_back(
    admin: Admin, view_clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = SecurityEvent.objects.create

    def down(**kwargs: Any) -> SecurityEvent:
        raise OperationalError("synthetic: audit sink down")

    browser = Browser(ADDRESS)
    with monkeypatch.context() as patch:
        patch.setattr(SecurityEvent.objects, "create", down)
        assert (
            browser.send("POST", ME, {"username": admin.username, "password": admin.password})
        ).status_code == 503
    assert SecurityEvent.objects.create == real
    view_clock.advance(seconds=31)
    first = browser.send("POST", ME, {"username": admin.username, "password": admin.password})
    assert first.status_code == 200
    second = browser.send("POST", SECOND, {"totp_code": code_at(admin.secret, view_clock())})
    assert second.status_code == 200
    assert PendingSecondFactor.objects.count() == 0
    assert SecurityEvent.objects.filter(action="sign-in-password-verified").count() == 1
