# SPDX-License-Identifier: AGPL-3.0-only
"""Sign-in, second factor, TOTP re-enrolment and the session registry (ADR-034 r3 D4-D6, D9
in-flight rule) for increment I2 (COORD-20261221-PO-004).

Two-stage sign-in:

1. ``password_step``: admission (address, account), then the password is verified without
   any lock held. Unknown and inactive accounts run the hasher against a fixed dummy hash and
   fail exactly like a wrong password. Success creates a password-verified context
   (``PendingSecondFactor``: 5 minutes, 5 code attempts, the account's credential version)
   and its ``sign-in-password-verified`` event in one transaction (F-062): without the event
   there is no context (``IdentityUnavailableError``).
2. ``second_factor_step``: admission on the context first (a code refused there takes no other
   slot), then address and account; admission holds no credential lock. Then ONE transaction
   that locks the account row first (``FOR NO KEY UPDATE``, F-055) and compares its
   ``credential_version`` with the context, and only then the TOTP code (device row locked,
   replay rule) or a recovery code (row locked, consumed once); the caller's
   ``create_session`` inserts the session in the same transaction. So a sign-in that verified
   credentials which changed meanwhile cannot create a session (D9, P-9 R6).

Lock order (F-055): account row, then TOTP device or recovery-code rows, then pending
contexts and sessions. Host recovery (``FOR UPDATE``) and re-enrolment (``FOR SHARE``) take
the account first as well. The account lock of the second factor is taken in a mode that
already covers its own later write (``failed_streak``), so two second-factor steps of one
account queue instead of each waiting for the other's shared lock.

A TOTP code gives an ``authenticated`` session; a recovery code gives a
``restricted-recovery`` session that can only enrol a new TOTP device (D5). Every verification
failure is the same ``InvalidCredentialsError``; ``failed_streak`` counts failures of existing
accounts (same statement for unknown names), is reset by a completed sign-in, raises a
security event at 5 and every 5 thereafter and is never read by admission.

The key ring is needed for every second-factor operation; without it the operation fails
closed with ``IdentityUnavailableError`` (no password-only fallback).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from typing import Any

from django.contrib.auth.hashers import check_password, make_password
from django.db import DatabaseError, connection, transaction
from django.db.models import Q

from identity import admission, keyring, totp
from identity.enrolment import Origin
from identity.models import (
    Account,
    PendingSecondFactor,
    RecoveryCode,
    SecurityEvent,
    SessionLevel,
    SessionRecord,
    TotpDevice,
)

log = logging.getLogger("aegis.identity")

Clock = Callable[[], datetime]

PASSWORD_CONTEXT_TTL = timedelta(minutes=5)
IDLE_TIMEOUT = timedelta(minutes=30)
ABSOLUTE_TIMEOUT = timedelta(hours=12)
LAST_SEEN_RESOLUTION = timedelta(minutes=1)
STREAK_EVENT_EVERY = 5
TOTP_PURPOSE = "totp"


class InvalidCredentialsError(Exception):
    """Every verification failure (401 ``invalid-credentials``); carries no reason."""


class IdentityUnavailableError(Exception):
    """Fail closed: the key ring cannot open secrets (503 ``identity-unavailable``)."""


class CodeRefusedError(Exception):
    """A confirmation code for a new TOTP device did not match (400 at the API)."""


class SessionRevokedError(Exception):
    """The session was revoked, or the account's credentials changed, after the request
    resolved it (for example by a host recovery that committed meanwhile; 401 at the API)."""


#: Test hook (``None`` in production): called inside a re-enrolment transaction right after
#: :func:`_lock_session` succeeded, so that two-connection tests can hold that point.
after_session_lock: Callable[[str], None] | None = None


def _lock_session(record: SessionRecord) -> None:
    """Serialise a re-enrolment write with host recovery (F-054).

    ``FOR SHARE`` on the account row conflicts with recovery's ``FOR UPDATE``: whichever
    commits first wins, and the other sees its result. Under that lock the session row must
    still exist and carry the account's current ``credential_version``; otherwise the
    session was revoked after the request resolved it, and nothing is written.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT credential_version, is_active FROM identity_account WHERE id = %s FOR SHARE",
            [str(record.account.pk)],
        )
        row = cursor.fetchone()
    if row is None or not row[1] or row[0] != record.credential_version:
        raise SessionRevokedError
    current = SessionRecord.objects.filter(
        id=record.id, session_key_sha256=record.session_key_sha256
    ).exists()
    if not current:
        raise SessionRevokedError
    if after_session_lock is not None:
        after_session_lock("totp-enrolment")


@dataclass(frozen=True)
class Verified:
    account: Account
    level: str


def key_digest(session_key: str) -> str:
    return hashlib.sha256(session_key.encode("ascii")).hexdigest()


def fold(username: str) -> str:
    return username.lower()


@cache
def _dummy_hash() -> str:
    # Hashed once per process with the configured hasher, so that an unknown account costs
    # the same work as a known one; the value is not a password anyone can type.
    return make_password(None)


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


def _best_effort_event(
    clock: Clock, origin: Origin, action: str, outcome: str, target: str = ""
) -> None:
    try:
        with transaction.atomic():
            _event(clock, origin, action, outcome, target)
    except Exception as exc:
        log.warning(
            "identity: security event not recorded (action=%s, error=%s)",
            action,
            type(exc).__name__,
        )


def _ring() -> keyring.KeyRing:
    try:
        return keyring.load()
    except keyring.KeyRingUnavailableError as exc:
        log.error("identity: key ring unavailable (%s)", exc)
        raise IdentityUnavailableError from None


def _record_failure(folded: str, clock: Clock, origin: Origin) -> None:
    """Count a failed verification. The same statement runs for unknown names."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE identity_account SET failed_streak = failed_streak + 1 "
            "WHERE username = %s RETURNING id, failed_streak",
            [folded],
        )
        row = cursor.fetchone()
    target = f"account:{row[0]}" if row else ""
    _best_effort_event(
        clock, origin, SecurityEvent.Action.SIGN_IN_FAILED, SecurityEvent.Outcome.FAILED, target
    )
    if row and row[1] % STREAK_EVENT_EVERY == 0:
        _best_effort_event(
            clock,
            origin,
            SecurityEvent.Action.SIGN_IN_FAILURE_STREAK,
            SecurityEvent.Outcome.FAILED,
            f"streak:{row[1]}",
        )


def password_step(
    username: str, password: str, *, address: str, clock: Clock, origin: Origin
) -> PendingSecondFactor:
    """First stage. Raises ``TooManyAttemptsError`` or ``InvalidCredentialsError``."""
    folded = fold(username)
    now = clock()
    admission.admit(address, folded, now)
    account = Account.objects.filter(username=folded, is_active=True).first()
    if account is None:
        check_password(password, _dummy_hash())
        _record_failure(folded, clock, origin)
        raise InvalidCredentialsError
    if not account.check_password(password):
        _record_failure(folded, clock, origin)
        raise InvalidCredentialsError
    purge_expired_contexts(now)
    # F-062: the context exists only together with its success event. If the event cannot
    # be written, neither is kept and the sign-in fails closed (503 identity-unavailable);
    # the diagnostic names the error class only, never the exception text.
    try:
        with transaction.atomic():
            pending = PendingSecondFactor.objects.create(
                account=account,
                credential_version=account.credential_version,
                created_at=now,
                expires_at=now + PASSWORD_CONTEXT_TTL,
            )
            _event(
                clock,
                Origin(str(account.id), origin.client_address, origin.request_id),
                SecurityEvent.Action.SIGN_IN_PASSWORD_VERIFIED,
                SecurityEvent.Outcome.SUCCESS,
            )
    except DatabaseError as exc:
        log.error(
            "identity: security event not recorded (action=sign-in-password-verified, "
            "error=%s); sign-in refused",
            type(exc).__name__,
        )
        raise IdentityUnavailableError from None
    return pending


def _verify_totp(ring: keyring.KeyRing, account: Account, code: str, now: datetime) -> bool:
    device = TotpDevice.objects.select_for_update().filter(account=account, state="active").first()
    if device is None:
        return False
    try:
        secret = keyring.open_sealed(ring, TOTP_PURPOSE, str(account.id), device.sealed_secret)
    except keyring.KeyRingUnavailableError as exc:
        log.error("identity: TOTP secret does not open (%s)", exc)
        raise IdentityUnavailableError from None
    step = totp.matching_step(secret, code, now, device.last_step)
    if step is None:
        return False
    device.last_step = step
    device.save(update_fields=["last_step"])
    return True


def recovery_digests(ring: keyring.KeyRing, account: Account, code: str) -> dict[str, str]:
    key_ids = set(
        RecoveryCode.objects.filter(account=account, used_at=None).values_list("key_id", flat=True)
    )
    try:
        return {kid: keyring.recovery_digest(ring, kid, str(account.id), code) for kid in key_ids}
    except keyring.KeyRingUnavailableError as exc:
        log.error("identity: recovery codes cannot be checked (%s)", exc)
        raise IdentityUnavailableError from None


def _redeem_recovery(ring: keyring.KeyRing, account: Account, raw: str, now: datetime) -> bool:
    code = totp.normalise_recovery_code(raw)
    if code is None:
        return False
    digests = recovery_digests(ring, account, code)
    for key_id, digest in digests.items():
        row = (
            RecoveryCode.objects.select_for_update()
            .filter(account=account, key_id=key_id, digest=digest, used_at=None)
            .first()
        )
        if row is not None:
            row.used_at = now
            row.save(update_fields=["used_at"])
            return True
    return False


def _credentials_unchanged(account_id: str, version: int) -> bool:
    """Lock the account row first (F-055) and compare its credential version with the
    context. ``FOR NO KEY UPDATE`` conflicts with recovery's ``FOR UPDATE``, re-enrolment's
    ``FOR SHARE`` and another second-factor step, and covers the ``failed_streak`` write."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT credential_version, is_active FROM identity_account WHERE id = %s "
            "FOR NO KEY UPDATE",
            [account_id],
        )
        row = cursor.fetchone()
    return row is not None and row[0] == version and row[1]


def _discard_if_spent(context_id: str, now: datetime) -> None:
    """A context with 5 attempts or past its expiry can never be used again (D6 key 1)."""
    PendingSecondFactor.objects.filter(
        Q(attempts__gte=PendingSecondFactor.MAX_ATTEMPTS) | Q(expires_at__lte=now), id=context_id
    ).delete()


def second_factor_step(
    context_id: str,
    *,
    totp_code: str | None,
    recovery_code: str | None,
    address: str,
    clock: Clock,
    origin: Origin,
    create_session: Callable[[Verified], Any],
) -> Verified:
    """Second stage. Raises ``TooManyAttemptsError``, ``InvalidCredentialsError`` or
    ``IdentityUnavailableError``; on success ``create_session`` ran in the same transaction."""
    now = clock()
    if not admission.admit_context(context_id, now):
        _discard_if_spent(context_id, now)
        raise InvalidCredentialsError
    pending = PendingSecondFactor.objects.select_related("account").filter(id=context_id).first()
    if pending is None:
        raise InvalidCredentialsError
    account = pending.account
    admission.admit(address, account.username, now)
    ring = _ring()
    verified: Verified | None = None
    with transaction.atomic():
        # Account first, then the factor rows (F-055); a changed account consumes nothing.
        current = _credentials_unchanged(str(account.id), pending.credential_version)
        if totp_code is not None:
            ok = current and _verify_totp(ring, account, totp_code, now)
            level = SessionLevel.AUTHENTICATED
        else:
            ok = current and _redeem_recovery(ring, account, recovery_code or "", now)
            level = SessionLevel.RESTRICTED_RECOVERY
        if ok:
            deleted, _ = PendingSecondFactor.objects.filter(id=pending.id).delete()
            if deleted:
                Account.objects.filter(id=account.id).update(failed_streak=0)
                verified = Verified(account, level.value)
                create_session(verified)
                actor = Origin(str(account.id), origin.client_address, origin.request_id)
                if level == SessionLevel.RESTRICTED_RECOVERY:
                    _event(
                        clock,
                        actor,
                        SecurityEvent.Action.RECOVERY_CODE_USED,
                        SecurityEvent.Outcome.SUCCESS,
                    )
                _event(
                    clock,
                    actor,
                    SecurityEvent.Action.SIGN_IN_COMPLETED,
                    SecurityEvent.Outcome.SUCCESS,
                    f"level:{level.value}",
                )
        if verified is None:
            transaction.set_rollback(True)  # no consumed step or code without a session
    if verified is None:
        _record_failure(account.username, clock, origin)
        _discard_if_spent(context_id, now)
        raise InvalidCredentialsError
    return verified


# --- session registry (D5) --------------------------------------------------------------


def register_session(
    account: Account,
    session_key: str,
    level: str,
    *,
    now: datetime,
    address: str | None,
    agent: str,
) -> SessionRecord:
    return SessionRecord.objects.create(
        account=account,
        session_key_sha256=key_digest(session_key),
        level=level,
        credential_version=account.credential_version,
        created_at=now,
        last_seen_at=now,
        absolute_expiry=now + ABSOLUTE_TIMEOUT,
        client_address=address,
        user_agent_class=agent,
    )


def expires_at(record: SessionRecord) -> datetime:
    return min(record.last_seen_at + IDLE_TIMEOUT, record.absolute_expiry)


def _delete_django_sessions(digests: list[str]) -> None:
    if digests:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM django_session WHERE "
                "encode(sha256(convert_to(session_key, 'UTF8')), 'hex') = ANY(%s)",
                [digests],
            )


def revoke(records: list[SessionRecord]) -> int:
    """Delete registry rows and their Django session rows in one transaction (D9)."""
    digests = [r.session_key_sha256 for r in records]
    with transaction.atomic():
        SessionRecord.objects.filter(session_key_sha256__in=digests).delete()
        _delete_django_sessions(digests)
    return len(digests)


def resolve(session_key: str | None, account_id: str | None, now: datetime) -> SessionRecord | None:
    """The live registry row of a session, or None. Expired or stale rows are revoked.

    Validation only: resolving a session does not record activity (F-056). A request that
    is then refused (source policy, missing client address, wrong session level, CSRF) must
    not extend the idle timeout; the view calls :func:`record_activity` once the request is
    permitted.
    """
    if not session_key or not account_id:
        return None
    record = (
        SessionRecord.objects.select_related("account")
        .filter(session_key_sha256=key_digest(session_key))
        .first()
    )
    if record is None or str(record.account.pk) != account_id:
        return None
    account = record.account
    if (
        now >= record.absolute_expiry
        or now >= record.last_seen_at + IDLE_TIMEOUT
        or record.credential_version != account.credential_version
        or not account.is_active
    ):
        revoke([record])
        _best_effort_event(
            lambda: now,
            Origin(str(account.id)),
            SecurityEvent.Action.SESSION_EXPIRED,
            SecurityEvent.Outcome.SUCCESS,
        )
        return None
    return record


def record_activity(record: SessionRecord, now: datetime) -> None:
    """Permitted use of a resolved session: extend its idle timeout (at most once a minute).

    Called only after authentication, CSRF and the client-address boundary have admitted the
    request (F-056); never for a request refused there.

    Activity definition (DEC-029 D5/D8, COORD-20261221-PO-012): once an authorised caller's
    request is admitted, it is activity even if the operation then refuses it, for example a
    later admission refusal (429) or a wrong TOTP code (400). Only ``last_seen_at`` moves;
    the absolute expiry (``ABSOLUTE_TIMEOUT`` from sign-in) never does.
    Tests: ``identity_tests/test_activity_definition.py``.
    """
    if now - record.last_seen_at >= LAST_SEEN_RESOLUTION:
        SessionRecord.objects.filter(id=record.id, last_seen_at__lt=now).update(last_seen_at=now)
        record.last_seen_at = now


# --- TOTP re-enrolment (D4) ---------------------------------------------------------------


@dataclass(frozen=True)
class NewTotp:
    secret: str
    uri: str


def start_totp_enrolment(record: SessionRecord, *, now: datetime) -> NewTotp:
    """A new pending device; the current device stays valid until confirmation.

    The write happens only while the session is still current (``_lock_session``), so a
    request that resolved its session before a host recovery cannot leave a pending device
    behind after the recovery committed (F-054).
    """
    account = record.account
    ring = _ring()
    secret = totp.new_secret()
    key_id, sealed = keyring.seal(ring, TOTP_PURPOSE, str(account.id), secret)
    with transaction.atomic():
        _lock_session(record)
        TotpDevice.objects.filter(account=account, state="pending").delete()
        TotpDevice.objects.create(
            account=account, state="pending", key_id=key_id, sealed_secret=sealed, created_at=now
        )
    return NewTotp(totp.secret_text(secret), totp.provisioning_uri(secret, account.username))


def provision_recovery_codes(ring: keyring.KeyRing, account: Account, now: datetime) -> list[str]:
    """Replace the account's recovery codes; returns the new codes for one display."""
    RecoveryCode.objects.filter(account=account).delete()
    codes = totp.new_recovery_codes()
    for shown in codes:
        code = totp.normalise_recovery_code(shown)
        assert code is not None  # noqa: S101 - generated codes are always well formed
        RecoveryCode.objects.create(
            account=account,
            key_id=ring.active_id,
            digest=keyring.recovery_digest(ring, ring.active_id, str(account.id), code),
            created_at=now,
        )
    return codes


def confirm_totp_enrolment(
    record: SessionRecord,
    code: str,
    *,
    address: str,
    clock: Clock,
    origin: Origin,
    rotate_session: Callable[[], str],
) -> list[str]:
    """Replace the device after one valid code from the new secret, replace the recovery
    codes, lift a re-enrolment restriction, revoke the account's other sessions and pending
    contexts, and rotate this session's key; one transaction."""
    account = record.account
    now = clock()
    admission.admit(address, account.username, now)
    ring = _ring()
    with transaction.atomic():
        _lock_session(record)
        device = (
            TotpDevice.objects.select_for_update().filter(account=account, state="pending").first()
        )
        if device is None:
            raise CodeRefusedError
        try:
            secret = keyring.open_sealed(ring, TOTP_PURPOSE, str(account.id), device.sealed_secret)
        except keyring.KeyRingUnavailableError as exc:
            log.error("identity: pending TOTP secret does not open (%s)", exc)
            raise IdentityUnavailableError from None
        step = totp.matching_step(secret, code, now, None)
        if step is None:
            raise CodeRefusedError
        TotpDevice.objects.filter(account=account, state="active").delete()
        device.state = "active"
        device.last_step = step
        device.confirmed_at = now
        device.save(update_fields=["state", "last_step", "confirmed_at"])
        codes = provision_recovery_codes(ring, account, now)
        others = list(SessionRecord.objects.filter(account=account).exclude(id=record.id))
        revoke(others)
        PendingSecondFactor.objects.filter(account=account).delete()
        new_key = rotate_session()
        SessionRecord.objects.filter(id=record.id).update(
            session_key_sha256=key_digest(new_key), level=SessionLevel.AUTHENTICATED
        )
        actor = Origin(str(account.id), origin.client_address, origin.request_id)
        _event(clock, actor, SecurityEvent.Action.TOTP_ENROLLED, SecurityEvent.Outcome.SUCCESS)
        if others:
            _event(
                clock,
                actor,
                SecurityEvent.Action.SESSION_REVOKED,
                SecurityEvent.Outcome.SUCCESS,
                f"sessions:{len(others)}",
            )
    return codes


def sign_out(record: SessionRecord | None, *, clock: Clock, origin: Origin) -> None:
    if record is None:
        return
    revoke([record])
    _best_effort_event(
        clock,
        Origin(str(record.account.pk), origin.client_address, origin.request_id),
        SecurityEvent.Action.SESSION_SIGNED_OUT,
        SecurityEvent.Outcome.SUCCESS,
    )


def purge_expired_contexts(now: datetime) -> None:
    """Bounded clean-up of expired password-verified contexts (until WP-008 schedules it)."""
    expired = PendingSecondFactor.objects.filter(expires_at__lte=now).values_list("id", flat=True)
    PendingSecondFactor.objects.filter(id__in=list(expired[:1000])).delete()
