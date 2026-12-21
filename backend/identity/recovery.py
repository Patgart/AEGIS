# SPDX-License-Identifier: AGPL-3.0-only
"""Host emergency recovery of increment I3a (ADR-034 r3 D9, COORD-20261221-PO-006).

Recovery completes on the trusted host terminal. No browser route, proxy, client address,
admin source policy or admission is involved: host access is the authority (TB-8).

The service is split so that the terminal command can show secrets before anything is
committed, and so that tests can drive every step without a terminal:

1. ``prepare`` checks the target (an existing active account, or for ``new_admin`` a free
   username while no usable account exists), loads the key ring (a missing or invalid ring
   aborts: recovery never seals with a stand-in) and generates the new TOTP secret and the
   10 new recovery codes in memory. Nothing is written.
2. The operator types the new password twice (echo off), is shown the TOTP secret once and
   types one current code from it; ``verify_code`` checks it (RFC 6238, the step is kept so
   the same code cannot be replayed at sign-in).
3. ``commit`` runs ONE transaction: ``SELECT … FOR UPDATE`` on the account (or the enrolment
   row for a new administrator); refuse if the account changed since ``prepare``; replace the
   password hash, the sealed TOTP device (current key) and the recovery-code digests; clear
   ``needs_reenrolment`` and the failure streak; increment ``credential_version``; delete every
   session (registry and Django rows) and pending second-factor context of the account;
   record ``host-recovery-completed`` with the number of sessions revoked. The revocation
   point is this commit. If the event cannot be written, nothing commits (fail closed).
4. Any other ending (password mismatch or policy, code not verified, missing ring, a changed
   account, database or audit error, interruption) commits nothing; ``abort`` records
   ``host-recovery-aborted`` with the reason class only, as best effort.

Secrets (password, TOTP secret, recovery codes) exist only in memory and on the operator's
terminal; they are never logged, never put in events and never stored in clear.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from identity import keyring, totp
from identity.enrolment import (
    DISPLAY_NAME_MAX_LENGTH,
    HOST,
    PASSWORD_MAX_LENGTH,
    InvalidInputError,
    normalise_username,
)
from identity.models import (
    Account,
    EnrolmentState,
    PendingSecondFactor,
    RecoveryCode,
    SecurityEvent,
    SessionRecord,
    TotpDevice,
)
from identity.signin import TOTP_PURPOSE, revoke

log = logging.getLogger("aegis.identity")

Clock = Callable[[], datetime]


class RecoveryAbortedError(Exception):
    """Recovery stopped before its commit; nothing changed. ``reason`` is a bounded class."""

    REASONS = frozenset(
        {
            "unknown-account",
            "account-inactive",
            "invalid-username",
            "invalid-display-name",
            "username-taken",
            "usable-admin-exists",
            "setup-open",
            "key-ring-unavailable",
            "password-mismatch",
            "password-policy",
            "code-not-verified",
            "account-changed",
            "database-error",
            "interrupted",
            "no-terminal",
        }
    )

    def __init__(self, reason: str) -> None:
        if reason not in self.REASONS:
            reason = "database-error"
        super().__init__(reason)
        self.reason = reason


@dataclass
class Prepared:
    """In-memory state between ``prepare`` and ``commit``. Holds secrets: never log it."""

    username: str
    display_name: str
    new_admin: bool
    account_id: str
    credential_version: int  # as read by prepare (0 for a new administrator)
    ring: keyring.KeyRing = field(repr=False)
    secret: bytes = field(repr=False)
    recovery_codes: list[str] = field(repr=False)
    step: int | None = None
    password: str | None = field(default=None, repr=False)

    @property
    def secret_text(self) -> str:
        return totp.secret_text(self.secret)

    @property
    def uri(self) -> str:
        return totp.provisioning_uri(self.secret, self.username)


@dataclass(frozen=True)
class Result:
    account_id: str
    username: str
    sessions_revoked: int
    created: bool


def usable_account_exists() -> bool:
    """An active account that can sign in: an active TOTP device and no re-enrolment mark."""
    return Account.objects.filter(
        is_active=True, needs_reenrolment=False, totp_devices__state="active"
    ).exists()


def _load_ring() -> keyring.KeyRing:
    try:
        return keyring.load()
    except keyring.KeyRingUnavailableError as exc:
        log.error("identity: host recovery: key ring unavailable (%s)", exc)
        raise RecoveryAbortedError("key-ring-unavailable") from None


def prepare(username: str, *, new_admin: bool = False, display_name: str | None = None) -> Prepared:
    """Check the target and generate the new second factor in memory; writes nothing."""
    try:
        name = normalise_username(username)
    except InvalidInputError:
        raise RecoveryAbortedError("invalid-username") from None
    if new_admin:
        shown = (display_name or name).strip()
        if not 1 <= len(shown) <= DISPLAY_NAME_MAX_LENGTH or any(
            not c.isprintable() for c in shown
        ):
            raise RecoveryAbortedError("invalid-display-name")
        if EnrolmentState.objects.filter(state=EnrolmentState.COMPLETED).count() == 0:
            raise RecoveryAbortedError("setup-open")  # the first administrator uses setup (D1)
        if usable_account_exists():
            raise RecoveryAbortedError("usable-admin-exists")
        if Account.objects.filter(username=name).exists():
            raise RecoveryAbortedError("username-taken")
        account = Account(username=name, display_name=shown)
        account_id, version = str(account.id), 0
    else:
        found = Account.objects.filter(username=name).first()
        if found is None:
            raise RecoveryAbortedError("unknown-account")
        if not found.is_active:
            raise RecoveryAbortedError("account-inactive")
        shown = found.display_name
        account_id, version = str(found.id), found.credential_version
    ring = _load_ring()
    return Prepared(
        username=name,
        display_name=shown,
        new_admin=new_admin,
        account_id=account_id,
        credential_version=version,
        ring=ring,
        secret=totp.new_secret(),
        recovery_codes=totp.new_recovery_codes(),
    )


def set_password(prepared: Prepared, first: str, second: str) -> None:
    """Check the two typed passwords and the policy (D3); keeps the password in memory."""
    if first != second:
        raise RecoveryAbortedError("password-mismatch")
    if len(first) > PASSWORD_MAX_LENGTH:
        raise RecoveryAbortedError("password-policy")
    candidate = Account(username=prepared.username, display_name=prepared.display_name)
    try:
        password_validation.validate_password(first, candidate)
    except ValidationError:
        raise RecoveryAbortedError("password-policy") from None
    prepared.password = first


def verify_code(prepared: Prepared, code: str, *, clock: Clock = timezone.now) -> bool:
    """One current code from the new secret (±1 step). Keeps the matched step."""
    step = totp.matching_step(prepared.secret, code.strip(), clock(), None)
    if step is None:
        return False
    prepared.step = step
    return True


def commit(prepared: Prepared, *, clock: Clock = timezone.now) -> Result:
    """Replace the credentials and revoke every session of the account; one transaction."""
    if prepared.password is None:
        raise RecoveryAbortedError("password-policy")
    if prepared.step is None:
        raise RecoveryAbortedError("code-not-verified")
    try:
        with transaction.atomic():
            now = clock()
            if prepared.new_admin:
                account = _lock_new_admin(prepared, now)
            else:
                account = _lock_existing(prepared)
            account.set_password(prepared.password)
            account.needs_reenrolment = False
            account.failed_streak = 0
            account.credential_version = account.credential_version + 1
            account.save(force_insert=prepared.new_admin)
            TotpDevice.objects.filter(account=account).delete()
            key_id, sealed = keyring.seal(
                prepared.ring, TOTP_PURPOSE, str(account.id), prepared.secret
            )
            TotpDevice.objects.create(
                account=account,
                state="active",
                key_id=key_id,
                sealed_secret=sealed,
                last_step=prepared.step,
                created_at=now,
                confirmed_at=now,
            )
            RecoveryCode.objects.filter(account=account).delete()
            for shown in prepared.recovery_codes:
                code = totp.normalise_recovery_code(shown)
                assert code is not None  # noqa: S101 - generated codes are always well formed
                RecoveryCode.objects.create(
                    account=account,
                    key_id=prepared.ring.active_id,
                    digest=keyring.recovery_digest(
                        prepared.ring, prepared.ring.active_id, str(account.id), code
                    ),
                    created_at=now,
                )
            sessions = list(SessionRecord.objects.filter(account=account))
            revoked = revoke(sessions)
            PendingSecondFactor.objects.filter(account=account).delete()
            SecurityEvent.objects.create(
                occurred_at=now,
                actor=HOST.actor,
                action=SecurityEvent.Action.HOST_RECOVERY_COMPLETED,
                target=f"{account.id}:sessions={revoked}",
                outcome=SecurityEvent.Outcome.SUCCESS,
            )
    except RecoveryAbortedError:
        raise
    except keyring.KeyRingUnavailableError as exc:
        log.error("identity: host recovery: key ring unavailable at commit (%s)", exc)
        raise RecoveryAbortedError("key-ring-unavailable") from None
    except Exception as exc:
        log.warning("identity: host recovery not committed (error=%s)", type(exc).__name__)
        raise RecoveryAbortedError("database-error") from None
    log.info("identity: host recovery completed (sessions revoked: %d)", revoked)
    return Result(str(account.id), account.username, revoked, prepared.new_admin)


def _lock_existing(prepared: Prepared) -> Account:
    account = Account.objects.select_for_update().filter(id=prepared.account_id).first()
    if account is None or account.credential_version != prepared.credential_version:
        raise RecoveryAbortedError("account-changed")
    if not account.is_active:
        raise RecoveryAbortedError("account-inactive")
    return account


def _lock_new_admin(prepared: Prepared, now: datetime) -> Account:
    # The enrolment row serialises account creation (D1); recheck everything under it.
    row = EnrolmentState.objects.select_for_update().filter(singleton=True).first()
    if row is None or row.state != EnrolmentState.COMPLETED:
        raise RecoveryAbortedError("setup-open")
    if usable_account_exists():
        raise RecoveryAbortedError("usable-admin-exists")
    if Account.objects.filter(username=prepared.username).exists():
        raise RecoveryAbortedError("username-taken")
    account = Account(
        id=prepared.account_id,
        username=prepared.username,
        display_name=prepared.display_name,
        created_at=now,
        credential_version=0,  # incremented to 1 by commit
    )
    return account


def abort(reason: str, *, clock: Clock = timezone.now) -> None:
    """Record ``host-recovery-aborted`` with the reason class only (best effort)."""
    reason = reason if reason in RecoveryAbortedError.REASONS else "database-error"
    try:
        with transaction.atomic():
            SecurityEvent.objects.create(
                occurred_at=clock(),
                actor=HOST.actor,
                action=SecurityEvent.Action.HOST_RECOVERY_ABORTED,
                target=reason,
                outcome=SecurityEvent.Outcome.REFUSED,
            )
    except Exception as exc:
        log.warning(
            "identity: security event not recorded (action=host-recovery-aborted, error=%s)",
            type(exc).__name__,
        )
    log.info("identity: host recovery aborted (%s)", reason)
