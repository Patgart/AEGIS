# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable model shapes for the F-047 migration-graph probe (not product code).

Account deliberately has no PermissionsMixin: authorisation is WP-005's, so the identity
migrations need no dependency on auth's group and permission tables.
"""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models.functions import Lower


class Account(AbstractBaseUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Stored case-folded (normalised before save); Django requires USERNAME_FIELD to be unique.
    username = models.CharField(max_length=150, unique=True)
    display_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)

    USERNAME_FIELD = "username"

    class Meta:
        constraints = [  # noqa: RUF012 - Django Meta convention
            models.CheckConstraint(
                condition=models.Q(username=Lower("username")), name="identity_account_username_folded"
            )
        ]


class EnrolmentState(models.Model):
    singleton = models.BooleanField(primary_key=True, default=True)
    state = models.TextField(default="open")
    token_version = models.BigIntegerField(default=0)
    token_sha256 = models.CharField(max_length=64, null=True)
    expires_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [  # noqa: RUF012 - Django Meta convention
            models.CheckConstraint(condition=models.Q(singleton=True), name="identity_enrolment_singleton"),
            models.CheckConstraint(
                condition=models.Q(state__in=["open", "completed"]), name="identity_enrolment_state"
            ),
            models.CheckConstraint(
                condition=models.Q(state="open") | models.Q(token_sha256__isnull=True, expires_at__isnull=True),
                name="identity_enrolment_no_token_after_completion",
            ),
        ]


class SessionRecord(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE)
    session_key_sha256 = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    absolute_expiry = models.DateTimeField()
