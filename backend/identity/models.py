# SPDX-License-Identifier: AGPL-3.0-only
"""Identity models of increment I1 (ADR-034 r3 D1, D2, D10).

- ``Account``: the custom user model, fixed from the first identity migration (D2, F-047).
  No ``PermissionsMixin``: authorisation is WP-005's, so ``identity.0001`` has no dependency
  on auth's group and permission tables. The columns that later increments need on the
  account (``credential_version``, ``failed_streak``, ``needs_reenrolment``) are created now so
  that the first release ships one account table; I1 only sets their defaults.
- ``EnrolmentState``: the singleton, versioned enrolment row that issue, reissue and
  completion lock (D1, F-044). The initial migration creates it as ``open`` with no token.
- ``SecurityEvent``: the interim, bounded event record (D10). It never holds passwords,
  tokens, token digests, codes, secrets or user-agent strings.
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
