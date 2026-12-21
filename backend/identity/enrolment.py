# SPDX-License-Identifier: AGPL-3.0-only
"""First-administrator enrolment services of increment I1 (ADR-034 r3 D1, F-044).

One singleton row (``EnrolmentState``) is the single lock and version domain:

- ``issue`` (issue and reissue) locks the row, refuses once ``completed``, otherwise
  increments ``token_version`` and stores the new digest and expiry. The earlier token stops
  working when this commits. Only the SHA-256 digest reaches this code; the host generates
  the token (``aegisctl enrol``, O1) and the container never sees it.
- ``begin_setup`` validates a token with an unlocked read and returns a setup context bound
  to the token version. It consumes nothing.
- ``complete`` locks the row and decides only on what it reads under the lock: ``open``, the
  context's version, the digest and an unexpired token. In the same transaction it creates
  the administrator, runs the second-factor provisioning step and sets ``completed``, clearing
  digest and expiry. Any error after the lock rolls back everything; the token stays valid.

Every refusal is the same ``SetupUnavailableError`` (wrong, expired or superseded token, older
context, completed state, lost race). Outside I1, and therefore not implemented here: the
TOTP device and recovery codes (I2; ``complete`` takes a ``SecondFactorProvisioner``, which
only tests supply in I1), session issuance after completion (I2), admission (I2) and the
host command that generates tokens (O1).

Time comes from an injectable clock so that expiry is tested with a controlled clock.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from identity.models import (
    DIGEST_PATTERN,
    USERNAME_MAX_LENGTH,
    USERNAME_PATTERN,
    Account,
    EnrolmentState,
    SecurityEvent,
)

log = logging.getLogger("aegis.identity")

Clock = Callable[[], datetime]

DEFAULT_TOKEN_TTL = timedelta(hours=24)
MIN_TOKEN_TTL = timedelta(hours=1)
MAX_TOKEN_TTL = timedelta(hours=72)
SETUP_CONTEXT_TTL = timedelta(minutes=15)
PASSWORD_MAX_LENGTH = 256
LOCK_TIMEOUT = "5s"

_DIGEST = re.compile(DIGEST_PATTERN)
_USERNAME = re.compile(USERNAME_PATTERN)


class SetupUnavailableError(Exception):
    """The one generic refusal of setup (D1). Carries no reason on purpose."""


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
    """Server-side setup context (stored in the session from I2). Holds no secret."""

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


def _event(
    clock: Clock, origin: Origin, action: str, outcome: str, target: str = ""
) -> SecurityEvent:
    return SecurityEvent.objects.create(
        occurred_at=clock(),
        actor=origin.actor,
        action=action,
        target=target,
        outcome=outcome,
        client_address=origin.client_address,
        request_id=origin.request_id,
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
    """Issue or reissue the setup token by its digest; the earlier token stops working."""
    if not _DIGEST.fullmatch(digest):
        raise ValueError("the token digest must be 64 lowercase hexadecimal characters")
    if not MIN_TOKEN_TTL <= ttl <= MAX_TOKEN_TTL:
        raise ValueError("the token lifetime must be between 1 and 72 hours")
    with transaction.atomic():
        row = _lock_state()
        if row.state != EnrolmentState.OPEN:
            refused = True
        else:
            refused = False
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
    if refused:
        _event(
            clock,
            origin,
            SecurityEvent.Action.ENROLMENT_ISSUE_REFUSED,
            SecurityEvent.Outcome.REFUSED,
        )
        log.info("identity: enrolment token issue refused (enrolment completed)")
        raise EnrolmentCompletedError
    if row.expires_at is None:  # pragma: no cover - set above; satisfies the type checker
        raise RuntimeError("issued token without expiry")
    log.info("identity: enrolment token issued (version %d)", row.token_version)
    return Issued(row.token_version, row.expires_at)


def _matches(row: EnrolmentState, token: str, now: datetime) -> bool:
    if row.state != EnrolmentState.OPEN or row.token_sha256 is None or row.expires_at is None:
        return False
    return hmac.compare_digest(row.token_sha256, token_digest(token)) and now < row.expires_at


def begin_setup(token: str, *, clock: Clock = timezone.now) -> SetupContext:
    """Validate a token without consuming it; the context is bound to its version."""
    now = clock()
    row = EnrolmentState.objects.get(singleton=True)
    if not _matches(row, token, now):
        raise SetupUnavailableError
    return SetupContext(row.token_version, min(now + SETUP_CONTEXT_TTL, row.expires_at or now))


def normalise_username(raw: str) -> str:
    folded = unicodedata.normalize("NFKC", raw).strip().lower()
    if not 1 <= len(folded) <= USERNAME_MAX_LENGTH or not _USERNAME.fullmatch(folded):
        raise InvalidInputError("username", ["invalid"])
    return folded


def _validate(username: str, display_name: str, password: str) -> tuple[str, str]:
    name = normalise_username(username)
    shown = display_name.strip()
    if not 1 <= len(shown) <= 150 or any(unicodedata.category(c)[0] == "C" for c in shown):
        raise InvalidInputError("display_name", ["invalid"])
    if len(password) > PASSWORD_MAX_LENGTH:
        raise InvalidInputError("password", ["password_too_long"])
    candidate = Account(username=name, display_name=shown)
    try:
        password_validation.validate_password(password, candidate)
    except ValidationError as exc:
        raise InvalidInputError("password", sorted({str(e.code) for e in exc.error_list})) from None
    return name, shown


def complete(
    context: SetupContext,
    token: str,
    *,
    username: str,
    display_name: str,
    password: str,
    second_factor: SecondFactorProvisioner,
    clock: Clock = timezone.now,
    origin: Origin | None = None,
) -> Account:
    """Create the first administrator and close enrolment, all in one transaction."""
    origin = origin or Origin()
    name, shown = _validate(username, display_name, password)  # before any lock
    outcome = "refused"
    try:
        with transaction.atomic():
            row = _lock_state()
            now = clock()
            if (
                row.token_version != context.token_version
                or now >= context.expires_at
                or not _matches(row, token, now)
            ):
                raise SetupUnavailableError
            account = Account(username=name, display_name=shown, created_at=now)
            account.set_password(password)
            account.save(force_insert=True)
            second_factor.provision(account)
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
                f"token-version:{row.token_version}",
            )
        outcome = "completed"
        log.info("identity: enrolment completed (token version %d)", row.token_version)
        return account
    except SetupUnavailableError:
        raise
    except DatabaseError:
        # Lock timeout, a concurrent unique username or any database error after the lock:
        # rolled back, nothing consumed; the caller sees the generic refusal.
        outcome = "failed"
        raise SetupUnavailableError from None
    except Exception:
        outcome = "failed"
        raise
    finally:
        if outcome != "completed":
            failed = outcome == "failed"
            _event(
                clock,
                origin,
                SecurityEvent.Action.ENROLMENT_COMPLETION_FAILED
                if failed
                else SecurityEvent.Action.ENROLMENT_COMPLETION_REFUSED,
                SecurityEvent.Outcome.FAILED if failed else SecurityEvent.Outcome.REFUSED,
            )
            log.info("identity: enrolment completion %s", outcome)
