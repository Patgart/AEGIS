# SPDX-License-Identifier: AGPL-3.0-only
"""Identity models of increments I1 and I2 (ADR-034 r3 D1, D2, D4, D5, D6, D10).

- ``Account``: the custom user model, fixed from the first identity migration (D2, F-047).
  No ``PermissionsMixin``: authorisation is WP-005's, so ``identity.0001`` has no dependency
  on auth's group and permission tables. The columns that later increments need on the
  account (``credential_version``, ``failed_streak``, ``needs_reenrolment``) are created now so
  that the first release ships one account table; I1 only sets their defaults.
- ``EnrolmentState``: the singleton, versioned enrolment row that issue, reissue and
  completion lock (D1, F-044). The initial migration creates it as ``open`` with no token.
- ``SecurityEvent``: the interim, bounded event record (D10). It never holds passwords,
  tokens, token digests, codes, secrets or user-agent strings.

I2 (COORD-20261221-PO-004, migration ``0002``):

- ``TotpDevice``: the account's TOTP secret, only sealed (K1, AES-256-GCM, ``identity.keyring``),
  with the last accepted step (replay rule, D4). At most one active and one pending device.
- ``RecoveryCode``: keyed digests (HMAC-SHA-256 under an HKDF subkey of the key ring), each
  consumed at most once (D4).
- ``PendingSecondFactor``: the password-verified context (5 minutes, 5 code attempts, D5/D6).
- ``SessionRecord``: the session registry (D5): SHA-256 of the session key, level, idle and
  absolute expiry, credential version.
- ``AdmissionCounter`` and ``AdmissionBudget``: the hard admission window (D6 r3).
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower

USERNAME_MAX_LENGTH = 150
USERNAME_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"
DIGEST_PATTERN = r"^[0-9a-f]{64}$"


class AccountManager(BaseUserManager["Account"]):
    """Creates accounts only through the enrolment service (and, from I3, host recovery)."""

    def get_by_natural_key(self, username: str | None) -> Account:
        return self.get(username=(username or "").lower())


class Account(AbstractBaseUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Stored folded; the service accepts only USERNAME_PATTERN after folding, and a database
    # constraint keeps the folded form. Django requires USERNAME_FIELD to be unique.
    username = models.CharField(max_length=USERNAME_MAX_LENGTH, unique=True)
    display_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField()
    # Later increments: revocation point of host recovery (I3), the failure streak that is
    # never read by admission (I2, D6), re-enrolment after a key ring reset (I3, D9).
    credential_version = models.BigIntegerField(default=1)
    failed_streak = models.IntegerField(default=0)
    needs_reenrolment = models.BooleanField(default=False)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["display_name"]

    objects: ClassVar[AccountManager] = AccountManager()

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(username=Lower("username")),
                name="identity_account_username_folded",
            ),
            models.CheckConstraint(
                condition=models.Q(username__regex=USERNAME_PATTERN),
                name="identity_account_username_charset",
            ),
            models.CheckConstraint(
                condition=models.Q(credential_version__gte=1),
                name="identity_account_credential_version_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(failed_streak__gte=0),
                name="identity_account_failed_streak_nonnegative",
            ),
        ]

    def __str__(self) -> str:
        return self.username


class EnrolmentState(models.Model):
    """The single enrolment row (D1). Only the service module changes it, under a row lock."""

    OPEN = "open"
    COMPLETED = "completed"

    singleton = models.BooleanField(primary_key=True, default=True)
    state = models.TextField(default=OPEN)
    token_version = models.BigIntegerField(default=0)
    # NULL means "no token" and is what the completion constraint checks (not an empty string).
    token_sha256 = models.CharField(max_length=64, null=True)  # noqa: DJ001
    expires_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(singleton=True), name="identity_enrolment_singleton"
            ),
            models.CheckConstraint(
                condition=models.Q(state__in=["open", "completed"]),
                name="identity_enrolment_state",
            ),
            models.CheckConstraint(
                condition=models.Q(token_version__gte=0), name="identity_enrolment_version"
            ),
            # Digest and expiry exist together or not at all.
            models.CheckConstraint(
                condition=models.Q(token_sha256__isnull=True, expires_at__isnull=True)
                | models.Q(token_sha256__regex=DIGEST_PATTERN, expires_at__isnull=False),
                name="identity_enrolment_token_pair",
            ),
            # T-04: no token once completed; completion time only when completed.
            models.CheckConstraint(
                condition=models.Q(state="open", completed_at__isnull=True)
                | models.Q(
                    state="completed",
                    token_sha256__isnull=True,
                    expires_at__isnull=True,
                    completed_at__isnull=False,
                ),
                name="identity_enrolment_completed_has_no_token",
            ),
        ]

    def __str__(self) -> str:
        return f"enrolment {self.state} (token version {self.token_version})"


class EventAction(models.TextChoices):
    ENROLMENT_TOKEN_ISSUED = "enrolment-token-issued"  # noqa: S105 - event code, not a secret
    ENROLMENT_ISSUE_REFUSED = "enrolment-issue-refused"
    ENROLMENT_COMPLETED = "enrolment-completed"
    ENROLMENT_COMPLETION_REFUSED = "enrolment-completion-refused"
    ENROLMENT_COMPLETION_FAILED = "enrolment-completion-failed"
    # I2 (D5, D6, D4). Admission refusals are not recorded per request: their number is not
    # bounded by admission, so the table could grow without limit (see the I2 evidence).
    SIGN_IN_PASSWORD_VERIFIED = "sign-in-password-verified"  # noqa: S105 - event code
    SIGN_IN_COMPLETED = "sign-in-completed"
    SIGN_IN_FAILED = "sign-in-failed"
    SIGN_IN_FAILURE_STREAK = "sign-in-failure-streak"
    RECOVERY_CODE_USED = "recovery-code-used"
    TOTP_ENROLLED = "totp-enrolled"
    SESSION_SIGNED_OUT = "session-signed-out"
    SESSION_EXPIRED = "session-expired"
    SESSION_REVOKED = "session-revoked"
    IDENTITY_UNAVAILABLE = "identity-unavailable"
    # I3a (D9): host emergency recovery on the trusted terminal.
    HOST_RECOVERY_COMPLETED = "host-recovery-completed"
    HOST_RECOVERY_ABORTED = "host-recovery-aborted"
    # I3c (D9, DEC-029): host-only key ring reset. "Completed" = database commit only.
    KEYRING_RESET_COMPLETED = "keyring-reset-completed"
    KEYRING_RESET_ABORTED = "keyring-reset-aborted"
    # WP-006 (DEC-096): the one audit action list. A refusal is the same action with outcome
    # "refused". Opposite changes keep separate actions. Names of WP-005 and WP-007 are listed here.
    ROLE_CREATED = "role-created"
    ROLE_CHANGED = "role-changed"
    BINDING_ADDED = "binding-added"
    BINDING_REMOVED = "binding-removed"
    GROUP_MEMBERSHIP_CHANGED = "group-membership-changed"
    SERVICE_ACCOUNT_CREATED = "service-account-created"
    SERVICE_ACCOUNT_DEACTIVATED = "service-account-deactivated"
    TOKEN_ISSUED = "token-issued"  # noqa: S105 - event code, not a secret
    TOKEN_REVOKED = "token-revoked"  # noqa: S105 - event code, not a secret
    ADMINISTRATOR_REPAIRED = "administrator-repaired"
    ACCESS_REFUSED = "access-refused"
    DESTINATION_ADDED = "destination-added"
    DESTINATION_CHANGED = "destination-changed"
    DESTINATION_REMOVED = "destination-removed"
    DESTINATION_INTERNAL_AUTHORISED = "destination-internal-authorised"
    CREDENTIAL_BOUND = "credential-bound"
    CREDENTIAL_REVOKED = "credential-revoked"
    CREDENTIAL_JOB_SUMMARY = "credential-job-summary"
    JOB_CANCELLED = "job-cancelled"
    SCHEDULE_CHANGED = "schedule-changed"
    KEY_ROTATED = "key-rotated"
    AUDIT_RETENTION_APPLIED = "audit-retention-applied"
    AUDIT_EXPORTED = "audit-exported"
    IDENTITY_AVAILABILITY_CHANGED = "identity-availability-changed"
    DOMAIN_GROUP_CREATED = "domain-group-created"
    REPAIR_DISPOSITION_RECORDED = "repair-disposition-recorded"  # DEC-098, host only
    CREDENTIAL_VALUE_SET = "credential-value-set"  # DEC-098, write-only value; never the value


class EventOutcome(models.TextChoices):
    SUCCESS = "success"
    REFUSED = "refused"
    FAILED = "failed"


EVENT_ACTIONS = tuple(a.value for a in EventAction)
EVENT_OUTCOMES = tuple(o.value for o in EventOutcome)


class SecurityEvent(models.Model):
    """Interim bounded security events (D10); WP-006 owns the durable audit store."""

    Action = EventAction
    Outcome = EventOutcome

    occurred_at = models.DateTimeField()
    actor = models.CharField(max_length=64)  # account UUID, "host" or "anonymous"
    action = models.CharField(max_length=64, choices=Action.choices)
    target = models.CharField(max_length=64, blank=True, default="")
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    client_address = models.GenericIPAddressField(null=True)
    request_id = models.CharField(max_length=64, blank=True, default="")
    # WP-006 (DEC-096): optional JSON object, at most 2 KiB, no secrets or free text (size and type
    # are checked by the database in identity.0006; per-action keys are an open item).
    detail = models.JSONField(null=True, blank=True)
    # Kind of the actor, derived by the database (identity.0006); a writer cannot choose it.
    actor_kind = models.CharField(max_length=16, null=True, blank=True)  # noqa: DJ001 - NULL only for rows written before identity.0006

    class Meta:
        indexes: ClassVar[list[Any]] = [
            models.Index(fields=["occurred_at"], name="identity_event_time")
        ]
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(action__in=EVENT_ACTIONS),
                name="identity_event_action_bounded",
            ),
            models.CheckConstraint(
                condition=models.Q(outcome__in=EVENT_OUTCOMES),
                name="identity_event_outcome_bounded",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.occurred_at.isoformat()} {self.action} {self.outcome}"


# --- I2 ---------------------------------------------------------------------------------

KEY_ID_PATTERN = r"^[0-9a-f]{16}$"


class TotpDevice(models.Model):
    """A TOTP secret, sealed with the key ring (never stored in clear, D4/K1)."""

    ACTIVE = "active"
    PENDING = "pending"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="totp_devices")
    state = models.CharField(max_length=16)
    key_id = models.CharField(max_length=16)
    sealed_secret = models.TextField()
    # The last accepted 30 s step: any step at or below it is refused (replay rule, D4).
    last_step = models.BigIntegerField(null=True)
    created_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(state__in=["active", "pending"]),
                name="identity_totp_state",
            ),
            models.CheckConstraint(
                condition=models.Q(key_id__regex=KEY_ID_PATTERN), name="identity_totp_key_id"
            ),
            models.UniqueConstraint(
                fields=["account"],
                condition=models.Q(state="active"),
                name="identity_totp_one_active",
            ),
            models.UniqueConstraint(
                fields=["account"],
                condition=models.Q(state="pending"),
                name="identity_totp_one_pending",
            ),
        ]

    def __str__(self) -> str:
        return f"totp {self.state} ({self.key_id})"


class RecoveryCode(models.Model):
    """A recovery code as a keyed digest; ``used_at`` set once, under a row lock (D4)."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="recovery_codes")
    key_id = models.CharField(max_length=16)
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.UniqueConstraint(fields=["account", "digest"], name="identity_recovery_unique"),
            models.CheckConstraint(
                condition=models.Q(digest__regex=DIGEST_PATTERN), name="identity_recovery_digest"
            ),
            models.CheckConstraint(
                condition=models.Q(key_id__regex=KEY_ID_PATTERN), name="identity_recovery_key_id"
            ),
        ]

    def __str__(self) -> str:
        return f"recovery code ({'used' if self.used_at else 'unused'})"


class PendingSecondFactor(models.Model):
    """The password-verified context: 5 minutes, at most 5 code attempts (D5, D6 key 1)."""

    MAX_ATTEMPTS = 5

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    attempts = models.IntegerField(default=0)
    credential_version = models.BigIntegerField()
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(attempts__gte=0, attempts__lte=5),
                name="identity_pending_attempts_bounded",
            ),
        ]

    def __str__(self) -> str:
        return f"pending second factor ({self.attempts} attempts)"


class SessionLevel(models.TextChoices):
    AUTHENTICATED = "authenticated"
    RESTRICTED_RECOVERY = "restricted-recovery"


class SessionRecord(models.Model):
    """Registry of signed-in sessions (D5). Holds the SHA-256 of the session key only."""

    Level = SessionLevel

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="sessions")
    session_key_sha256 = models.CharField(max_length=64, unique=True)
    level = models.CharField(max_length=32, choices=Level.choices)
    credential_version = models.BigIntegerField()
    created_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    absolute_expiry = models.DateTimeField()
    client_address = models.GenericIPAddressField(null=True)
    user_agent_class = models.CharField(max_length=16, blank=True, default="")

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(level__in=[lv.value for lv in SessionLevel]),
                name="identity_session_level",
            ),
            models.CheckConstraint(
                condition=models.Q(session_key_sha256__regex=DIGEST_PATTERN),
                name="identity_session_key_digest",
            ),
        ]

    def __str__(self) -> str:
        return f"session {self.level}"


class DigestSession(models.Model):
    """Server-side session data keyed by the SHA-256 of the session key (ADR-034 D5, DEC-075).

    The session key is the bearer secret in ``__Host-aegis_session``; it is never stored. The
    row key is the same digest as ``SessionRecord.session_key_sha256`` (``signin.key_digest``).
    Used by ``identity.sessionstore`` only; isolated identity, never in the product.
    """

    key_sha256 = models.CharField(max_length=64, primary_key=True)
    session_data = models.TextField()
    expire_date = models.DateTimeField(db_index=True)

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.CheckConstraint(
                condition=models.Q(key_sha256__regex=DIGEST_PATTERN),
                name="identity_digestsession_key_digest",
            ),
        ]

    def __str__(self) -> str:
        return "digest session"


ADMISSION_KINDS = ("account", "address")


class AdmissionCounter(models.Model):
    """Attempts per key and aligned 15-minute window (D6 r3). Only conditional increments
    change ``attempts``; nothing resets a row of the current or previous window."""

    kind = models.CharField(max_length=16)
    key_digest = models.CharField(max_length=64)
    window_start = models.DateTimeField()
    attempts = models.IntegerField()

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.UniqueConstraint(
                fields=["kind", "key_digest", "window_start"], name="identity_admission_key"
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=ADMISSION_KINDS), name="identity_admission_kind"
            ),
            models.CheckConstraint(
                condition=models.Q(attempts__gt=0), name="identity_admission_attempts"
            ),
        ]

    def __str__(self) -> str:
        return f"admission {self.kind} {self.attempts}"


class AdmissionBudget(models.Model):
    """New-key budget per kind and window (D6 r3 key lifecycle)."""

    kind = models.CharField(max_length=16)
    window_start = models.DateTimeField()
    used = models.IntegerField()

    class Meta:
        constraints: ClassVar[list[Any]] = [
            models.UniqueConstraint(fields=["kind", "window_start"], name="identity_budget_key"),
            models.CheckConstraint(
                condition=models.Q(kind__in=ADMISSION_KINDS), name="identity_budget_kind"
            ),
            models.CheckConstraint(condition=models.Q(used__gte=0), name="identity_budget_used"),
        ]

    def __str__(self) -> str:
        return f"budget {self.kind} {self.used}"
