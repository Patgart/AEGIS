# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I1 corrections (COORD-20261221-PO-003).

F-048: an audit-write failure never replaces the original outcome; the success event is
atomic with enrolment; failures are rolled back and reported generically with a bounded,
sanitised diagnostic. F-049: the token is submitted once (``begin_setup``); completion uses
only the server-held context, which carries no secret; the revision 6 draft's request
limits equal the service policy.
"""

from __future__ import annotations

import dataclasses
import inspect
import logging
import secrets
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from django.conf import settings
from django.db import OperationalError, transaction

from identity import enrolment
from identity.enrolment import (
    EnrolmentCompletedError,
    SetupContext,
    SetupFailedError,
    SetupUnavailableError,
    token_digest,
)
from identity.models import Account, EnrolmentState, SecurityEvent
from identity_tests.conftest import Clock

pytestmark = pytest.mark.usefixtures("fresh_state")

DRAFT = (
    Path(__file__).resolve().parents[2]
    / "docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml"
)
CANARY_PASSWORD = "canary-pw-" + secrets.token_hex(8)


class NoSecondFactor:
    """TEST DOUBLE for the I2 second-factor step (does nothing)."""

    def provision(self, account: Account) -> None:
        return None


class FailingSecondFactor:
    """TEST DOUBLE: fails inside the completion transaction, after the account insert."""

    def provision(self, account: Account) -> None:
        raise RuntimeError(f"injected failure quoting {CANARY_PASSWORD}")


@pytest.fixture
def failing_audit(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Make ``SecurityEvent.objects.create`` fail for the given actions (audit sink down).

    The injected database error quotes the canary password, so a diagnostic that logged the
    exception message would be caught by the assertions below.
    """
    real = SecurityEvent.objects.create
    failing: set[str] = set()

    def create(**kwargs: Any) -> SecurityEvent:
        if kwargs.get("action") in failing:
            raise OperationalError(f"audit sink down near '{CANARY_PASSWORD}'")
        return real(**kwargs)

    monkeypatch.setattr(SecurityEvent.objects, "create", create)

    def set_failing(*actions: str) -> None:
        failing.update(actions)

    yield set_failing


def prepared(clock: Clock) -> tuple[str, SetupContext]:
    token = secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=clock)
    return token, enrolment.begin_setup(token, clock=clock)


def finish(context: SetupContext, clock: Clock, **kw: Any) -> Account:
    args: dict[str, Any] = {
        "username": "admin",
        "display_name": "Admin",
        "password": CANARY_PASSWORD,
        "second_factor": NoSecondFactor(),
        "clock": clock,
    }
    args.update(kw)
    return enrolment.complete(context, **args)


def snapshot() -> tuple[str, int, str | None, Any]:
    r = EnrolmentState.objects.get()
    return r.state, r.token_version, r.token_sha256, r.expires_at


def logged(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(r.getMessage() for r in caplog.records)


# ---- F-049: one token submission, server-held context ---------------------------------


def test_completion_takes_no_token_and_the_context_holds_no_secret(clock: Clock) -> None:
    assert "token" not in inspect.signature(enrolment.complete).parameters
    assert [f.name for f in dataclasses.fields(SetupContext)] == ["token_version", "expires_at"]
    token, context = prepared(clock)
    assert token not in repr(context) and token_digest(token) not in repr(context)
    assert finish(context, clock).username == "admin"  # no second submission of the token


def test_the_context_is_checked_atomically_against_version_and_expiry(clock: Clock) -> None:
    _, context = prepared(clock)
    # Reissue invalidates the context (version), whatever the client still holds.
    enrolment.issue(token_digest(secrets.token_urlsafe(32)), clock=clock)
    with pytest.raises(SetupUnavailableError) as info:
        finish(context, clock)
    assert type(info.value) is SetupUnavailableError
    # A context of the current version still needs an unexpired context and token.
    fresh_token = secrets.token_urlsafe(32)
    enrolment.issue(token_digest(fresh_token), enrolment.MIN_TOKEN_TTL, clock=clock)
    current = enrolment.begin_setup(fresh_token, clock=clock)
    clock.advance(minutes=15)
    with pytest.raises(SetupUnavailableError):
        finish(current, clock)
    assert Account.objects.count() == 0


@cache
def draft_schemas() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(DRAFT.read_text())
    schemas: dict[str, Any] = loaded["components"]["schemas"]
    return schemas


def test_revision_6_draft_limits_equal_the_service_policy() -> None:
    s = draft_schemas()
    token = s["SetupTokenRequest"]["properties"]["token"]
    assert (token["minLength"], token["maxLength"]) == (
        enrolment.TOKEN_MIN_LENGTH,
        enrolment.TOKEN_MAX_LENGTH,
    )
    complete_body = s["CompleteSetupRequest"]["properties"]
    assert "token" not in complete_body  # one submission only (verifySetupToken)
    assert complete_body["username"]["pattern"] == enrolment.USERNAME_INPUT_PATTERN
    assert (
        complete_body["display_name"]["minLength"],
        complete_body["display_name"]["maxLength"],
    ) == (
        1,
        enrolment.DISPLAY_NAME_MAX_LENGTH,
    )
    assert (complete_body["password"]["minLength"], complete_body["password"]["maxLength"]) == (
        enrolment.PASSWORD_MIN_LENGTH,
        enrolment.PASSWORD_MAX_LENGTH,
    )
    sign_in = s["CreateSessionRequest"]["properties"]
    assert sign_in["username"]["maxLength"] == enrolment.USERNAME_MAX_LENGTH
    assert sign_in["password"]["maxLength"] == enrolment.PASSWORD_MAX_LENGTH
    validators: list[dict[str, Any]] = settings.AUTH_PASSWORD_VALIDATORS
    minimum = next(
        v["OPTIONS"]["min_length"]
        for v in validators
        if v["NAME"].endswith("MinimumLengthValidator")
    )
    assert minimum == enrolment.PASSWORD_MIN_LENGTH


# ---- F-048: outcomes survive an audit-sink failure ------------------------------------


def test_refusal_stays_a_refusal_when_its_event_cannot_be_written(
    clock: Clock, failing_audit: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    token, context = prepared(clock)
    enrolment.issue(token_digest(secrets.token_urlsafe(32)), clock=clock)  # supersede
    before = snapshot()
    failing_audit("enrolment-completion-refused")
    with pytest.raises(SetupUnavailableError) as info:
        finish(context, clock)
    assert type(info.value) is SetupUnavailableError
    assert info.value.__cause__ is None and str(info.value) == ""
    assert snapshot() == before and Account.objects.count() == 0
    text = logged(caplog)
    assert (
        "security event not recorded (action=enrolment-completion-refused, error=OperationalError)"
        in text
    )
    assert CANARY_PASSWORD not in text and token not in text


def test_failure_stays_a_generic_failure_when_its_event_cannot_be_written(
    clock: Clock, failing_audit: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    token, context = prepared(clock)
    before = snapshot()
    failing_audit("enrolment-completion-failed")
    with pytest.raises(SetupFailedError) as info:
        finish(context, clock, second_factor=FailingSecondFactor())
    assert info.value.__cause__ is None and info.value.__suppress_context__
    assert snapshot() == before and Account.objects.count() == 0
    text = logged(caplog)
    assert "enrolment completion failed (error=RuntimeError)" in text
    assert "action=enrolment-completion-failed, error=OperationalError" in text
    assert CANARY_PASSWORD not in text and token not in text
    assert finish(context, clock).username == "admin"  # nothing was consumed


def test_success_event_is_atomic_with_enrolment(
    clock: Clock, failing_audit: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    _, context = prepared(clock)
    before = snapshot()
    failing_audit("enrolment-completed")
    with pytest.raises(SetupFailedError):
        finish(context, clock)
    assert snapshot() == before and Account.objects.count() == 0
    events = list(SecurityEvent.objects.values_list("action", flat=True).order_by("id"))
    assert events == ["enrolment-token-issued", "enrolment-completion-failed"]
    assert "enrolment completion failed (error=OperationalError)" in logged(caplog)
    assert CANARY_PASSWORD not in logged(caplog)


def test_issue_refusal_stays_a_refusal_when_its_event_cannot_be_written(
    clock: Clock, failing_audit: Callable[..., None]
) -> None:
    _, context = prepared(clock)
    finish(context, clock)
    failing_audit("enrolment-issue-refused")
    with pytest.raises(EnrolmentCompletedError):
        enrolment.issue(token_digest(secrets.token_urlsafe(32)), clock=clock)
    assert snapshot()[0] == "completed"


def test_issue_success_event_is_atomic_with_the_token(
    clock: Clock, failing_audit: Callable[..., None]
) -> None:
    before = snapshot()
    failing_audit("enrolment-token-issued")
    with pytest.raises(OperationalError):
        enrolment.issue(token_digest(secrets.token_urlsafe(32)), clock=clock)
    assert snapshot() == before


def test_outcomes_hold_inside_a_caller_transaction(clock: Clock) -> None:
    """Savepoints: a failed completion inside an outer transaction leaves it usable."""
    _, context = prepared(clock)
    with transaction.atomic():
        with pytest.raises(SetupFailedError):
            finish(context, clock, second_factor=FailingSecondFactor())
        assert SecurityEvent.objects.filter(action="enrolment-completion-failed").count() == 1
    assert finish(context, clock).username == "admin"
