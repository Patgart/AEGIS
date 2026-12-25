# SPDX-License-Identifier: AGPL-3.0-only
"""First-administrator enrolment services of increment I1 (ADR-034 r3 D1, F-044).

One singleton row (``EnrolmentState``) is the single lock and version domain:

- ``issue`` (issue and reissue) locks the row, refuses once ``completed``, otherwise
  increments ``token_version`` and stores the new digest and expiry. The earlier token stops
  working when this commits. Only the SHA-256 digest reaches this code; the host generates
  the token (``aegisctl enrol``, O1) and the container never sees it.
- ``begin_setup`` is the only step that receives the token (once, in the
  ``verifySetupToken`` request body). It validates it with an unlocked read and returns a
  ``SetupContext`` bound to the token version. The context holds no secret (neither token
  nor digest) and lives only on the server (the session, from I2); it consumes nothing.
- ``complete`` takes that server-held context, never the token again (F-049). It locks the
  row and decides only on what it reads under the lock: ``open``, the context's version
  equal to the current ``token_version`` (each issue increments it, so a reissue invalidates
  every older context), the context unexpired and the token unexpired. In the same
  transaction it creates the administrator, runs the second-factor step, sets ``completed``
  (clearing digest and expiry) and writes the ``enrolment-completed`` event.

Outcomes (F-048). Every refusal raises ``SetupUnavailableError`` without a reason. Any
failure after the lock (database error, lock timeout, a failing second-factor step, a
failing audit write of the success event) rolls the whole transaction back and raises
``SetupFailedError``, a subclass that callers answer exactly like a refusal; nothing is
consumed and the token stays valid. The refusal or failure event is written afterwards, in
its own savepoint, as best effort: if that audit write fails, the original outcome is still
raised unchanged and a bounded diagnostic (event action and exception class only, never a
message, value or secret) is logged.

Outside I1, and therefore not implemented here: the TOTP device and recovery codes (I2;
``complete`` takes a ``SecondFactorProvisioner``, which only tests supply in I1), session
issuance after completion (I2), admission (I2) and the host command that generates tokens
(O1). Time comes from an injectable clock so that expiry is tested with a controlled clock.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from identity.models import DIGEST_PATTERN, Account, EnrolmentState, SecurityEvent

log = logging.getLogger("aegis.identity")

Clock = Callable[[], datetime]

DEFAULT_TOKEN_TTL = timedelta(hours=24)
MIN_TOKEN_TTL = timedelta(hours=1)
MAX_TOKEN_TTL = timedelta(hours=72)
SETUP_CONTEXT_TTL = timedelta(minutes=15)
LOCK_TIMEOUT = "5s"

# Input policy (ADR-034 D2/D3), mirrored by the revision 6 draft's request schemas
# (SetupTokenRequest, CompleteSetupRequest, CreateSessionRequest); a test compares them.
TOKEN_MIN_LENGTH = 16
TOKEN_MAX_LENGTH = 128
USERNAME_INPUT_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"  # folded to lower case
USERNAME_MAX_LENGTH = 64
DISPLAY_NAME_MAX_LENGTH = 150
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 256

_DIGEST = re.compile(DIGEST_PATTERN)
_USERNAME = re.compile(USERNAME_INPUT_PATTERN)


class SetupUnavailableError(Exception):
    """The one generic refusal of setup (D1). Carries no reason on purpose."""


class SetupFailedError(SetupUnavailableError):
    """A failure after the lock: rolled back, nothing consumed. Answered like a refusal."""


class EnrolmentCompletedError(Exception):
    """Issue refused: enrolment is completed and never reopens."""


class InvalidInputError(Exception):
    """Username, display name or password refused by policy (422 at the API, I2)."""

    def __init__(self, field: str, codes: list[str]) -> None:
        super().__init__(field)
        self.field = field
        self.codes = codes


class SecondFactorProvisioner(Protocol):
    """Creates the new administrator's second factor inside the completion transaction.

    The production implementation (TOTP device and recovery codes, D4) arrives with I2. In
    I1 only test doubles implement it; an exception from it rolls the completion back.
    """

    def provision(self, account: Account) -> None: ...


@dataclass(frozen=True)
class Issued:
    token_version: int
    expires_at: datetime


@dataclass(frozen=True)
class SetupContext:
    """Server-held setup context: the verified token version and the context expiry.

    It holds no token and no digest. It must stay on the server (session data, I2) and is
    never sent to the client; the client only learns ``expires_at``.
    """

    token_version: int
    expires_at: datetime


@dataclass(frozen=True)
class Origin:
    """Who asked: ``host`` for the host command, ``anonymous`` for the setup page."""

    actor: str = "anonymous"
    client_address: str | None = None
    request_id: str = ""


HOST = Origin(actor="host")


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def state() -> str:
    """``open`` or ``completed``; an unlocked read for the setup-state operation."""
    return str(EnrolmentState.objects.values_list("state", flat=True).get(singleton=True))


def _event(clock: Clock, origin: Origin, action: str, outcome: str, target: str = "") -> None:
    SecurityEvent.objects.create(
        occurred_at=clock(),
        actor=origin.actor,
        action=action,
        target=target,
        outcome=outcome,
        client_address=origin.client_address,
        request_id=origin.request_id,
    )


def _best_effort_event(clock: Clock, origin: Origin, action: str, outcome: str) -> None:
    """Record a refusal or failure without ever replacing the caller's outcome (F-048)."""
    try:
        with transaction.atomic():  # a savepoint when the caller has a transaction
            _event(clock, origin, action, outcome)
    except Exception as exc:
        # Bounded and sanitised: the action code and the exception class, never its message
        # (which can quote values) or any input.
        log.warning(
            "identity: security event not recorded (action=%s, error=%s)",
            action,
            type(exc).__name__,
        )


def _lock_state() -> EnrolmentState:
    with connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
    return EnrolmentState.objects.select_for_update().get(singleton=True)


def issue(
    digest: str,
    ttl: timedelta = DEFAULT_TOKEN_TTL,
    *,
    clock: Clock = timezone.now,
    origin: Origin = HOST,
) -> Issued:
    """Issue or reissue the setup token by its digest; the earlier token stops working.

    The success event is written in the same transaction as the new token.
    """
    if not _DIGEST.fullmatch(digest):
        raise ValueError("the token digest must be 64 lowercase hexadecimal characters")
    if not MIN_TOKEN_TTL <= ttl <= MAX_TOKEN_TTL:
        raise ValueError("the token lifetime must be between 1 and 72 hours")
    issued: Issued | None = None
    with transaction.atomic():
        row = _lock_state()
        if row.state == EnrolmentState.OPEN:
            now = clock()
            row.token_version += 1
            row.token_sha256 = digest
            row.expires_at = now + ttl
            row.save(update_fields=["token_version", "token_sha256", "expires_at"])
            _event(
                clock,
                origin,
                SecurityEvent.Action.ENROLMENT_TOKEN_ISSUED,
                SecurityEvent.Outcome.SUCCESS,
                f"token-version:{row.token_version}",
            )
            issued = Issued(row.token_version, row.expires_at)
    if issued is None:
        _best_effort_event(
            clock,
            origin,
            SecurityEvent.Action.ENROLMENT_ISSUE_REFUSED,
            SecurityEvent.Outcome.REFUSED,
        )
        log.info("identity: enrolment token issue refused (enrolment completed)")
        raise EnrolmentCompletedError
    log.info("identity: enrolment token issued (version %d)", issued.token_version)
    return issued


def begin_setup(token: str, *, clock: Clock = timezone.now) -> SetupContext:
    """Validate the token (its only submission) without consuming it.

    Returns the server-held context bound to the current token version.
    """
    now = clock()
    if not TOKEN_MIN_LENGTH <= len(token) <= TOKEN_MAX_LENGTH:
        raise SetupUnavailableError
    row = EnrolmentState.objects.get(singleton=True)
    if (
        row.state != EnrolmentState.OPEN
        or row.token_sha256 is None
        or row.expires_at is None
        or not hmac.compare_digest(row.token_sha256, token_digest(token))
        or now >= row.expires_at
    ):
        raise SetupUnavailableError
    return SetupContext(row.token_version, min(now + SETUP_CONTEXT_TTL, row.expires_at))


def normalise_username(raw: str) -> str:
    """ASCII letters, digits, ``.``, ``_`` and ``-``, 1 to 64 characters, folded to lower case."""
    if not _USERNAME.fullmatch(raw):
        raise InvalidInputError("username", ["invalid"])
    return raw.lower()


def _validate(username: str, display_name: str, password: str) -> tuple[str, str]:
    name = normalise_username(username)
    shown = display_name.strip()
    if not 1 <= len(shown) <= DISPLAY_NAME_MAX_LENGTH or any(not c.isprintable() for c in shown):
        raise InvalidInputError("display_name", ["invalid"])
    if len(password) > PASSWORD_MAX_LENGTH:
        raise InvalidInputError("password", ["password_too_long"])
    candidate = Account(username=name, display_name=shown)
    try:
        password_validation.validate_password(password, candidate)
    except ValidationError as exc:
        raise InvalidInputError("password", sorted({str(e.code) for e in exc.error_list})) from None
    return name, shown


def _context_is_current(row: EnrolmentState, context: SetupContext, now: datetime) -> bool:
    return (
        row.state == EnrolmentState.OPEN
        and row.token_version == context.token_version
        and row.expires_at is not None
        and now < row.expires_at
        and now < context.expires_at
    )


def complete(
    context: SetupContext,
    *,
    username: str,
    display_name: str,
    password: str,
    second_factor: SecondFactorProvisioner,
    clock: Clock = timezone.now,
    origin: Origin | None = None,
) -> Account:
    """Create the first administrator from the server-held context; one transaction."""
    origin = origin or Origin()
    name, shown = _validate(username, display_name, password)  # before any lock
    try:
        with transaction.atomic():
            row = _lock_state()
            now = clock()
            if not _context_is_current(row, context, now):
                raise SetupUnavailableError
            account = Account(username=name, display_name=shown, created_at=now)
            account.set_password(password)
            account.save(force_insert=True)
            second_factor.provision(account)
            version = row.token_version
            row.state = EnrolmentState.COMPLETED
            row.token_sha256 = None
            row.expires_at = None
            row.completed_at = now
            row.save(update_fields=["state", "token_sha256", "expires_at", "completed_at"])
            _event(
                clock,
                Origin(str(account.id), origin.client_address, origin.request_id),
                SecurityEvent.Action.ENROLMENT_COMPLETED,
                SecurityEvent.Outcome.SUCCESS,
                f"token-version:{version}",
            )
    except SetupUnavailableError:
        _best_effort_event(
            clock,
            origin,
            SecurityEvent.Action.ENROLMENT_COMPLETION_REFUSED,
            SecurityEvent.Outcome.REFUSED,
        )
        log.info("identity: enrolment completion refused")
        raise
    except Exception as exc:
        _best_effort_event(
            clock,
            origin,
            SecurityEvent.Action.ENROLMENT_COMPLETION_FAILED,
            SecurityEvent.Outcome.FAILED,
        )
        log.warning("identity: enrolment completion failed (error=%s)", type(exc).__name__)
        raise SetupFailedError from None
    log.info("identity: enrolment completed (token version %d)", version)
    return account
