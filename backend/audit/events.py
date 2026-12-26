# SPDX-License-Identifier: AGPL-3.0-only
"""Event contract and write-failure policy (WP-006 §2, §4)."""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from datetime import datetime

from .principal import Principal

_SUBJECT_RE = re.compile(
    r"^(account|service-account|role|group|token|key|installation|identity|host):[A-Za-z0-9._:-]{1,80}$"
)
_MAX_CLIENT_ADDRESS = 45


class Outcome(enum.StrEnum):
    SUCCESS = "success"
    REFUSED = "refused"
    FAILURE = "failed"  # the product column word (identity_event_outcome_bounded)


class WriteMode(enum.StrEnum):
    SAME_TRANSACTION = "same-transaction"  # success: roll the change back if the write fails
    BEST_EFFORT = "best-effort"  # refusal or failure: keep the original outcome


class Action(enum.StrEnum):
    """The one action list (DEC-096). Mirrors identity.models.EventAction, checked by the tests."""

    ENROLMENT_COMPLETED = "enrolment-completed"
    SIGN_IN_PASSWORD_VERIFIED = "sign-in-password-verified"  # noqa: S105 - event code
    SIGN_IN_COMPLETED = "sign-in-completed"
    SIGN_IN_FAILED = "sign-in-failed"
    SESSION_SIGNED_OUT = "session-signed-out"
    ROLE_CREATED = "role-created"
    DOMAIN_GROUP_CREATED = "domain-group-created"
    REPAIR_DISPOSITION_RECORDED = "repair-disposition-recorded"
    CREDENTIAL_VALUE_SET = "credential-value-set"
    ROLE_CHANGED = "role-changed"
    BINDING_ADDED = "binding-added"
    BINDING_REMOVED = "binding-removed"
    GROUP_MEMBERSHIP_CHANGED = "group-membership-changed"
    SERVICE_ACCOUNT_CREATED = "service-account-created"
    SERVICE_ACCOUNT_DEACTIVATED = "service-account-deactivated"
    # Token lifecycle events: the action name only, never token material.
    TOKEN_ISSUED = "token-issued"  # noqa: S105
    TOKEN_REVOKED = "token-revoked"  # noqa: S105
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
    KEYRING_RESET_COMPLETED = "keyring-reset-completed"
    AUDIT_RETENTION_APPLIED = "audit-retention-applied"
    AUDIT_EXPORTED = "audit-exported"
    IDENTITY_AVAILABILITY_CHANGED = "identity-availability-changed"


ACTION_WRITE_MODE = {
    Action.ROLE_CHANGED: WriteMode.SAME_TRANSACTION,
    Action.BINDING_ADDED: WriteMode.SAME_TRANSACTION,
    Action.BINDING_REMOVED: WriteMode.SAME_TRANSACTION,
    Action.GROUP_MEMBERSHIP_CHANGED: WriteMode.SAME_TRANSACTION,
    Action.SERVICE_ACCOUNT_CREATED: WriteMode.SAME_TRANSACTION,
    Action.SERVICE_ACCOUNT_DEACTIVATED: WriteMode.SAME_TRANSACTION,
    Action.TOKEN_ISSUED: WriteMode.SAME_TRANSACTION,
    Action.TOKEN_REVOKED: WriteMode.SAME_TRANSACTION,
    Action.KEY_ROTATED: WriteMode.SAME_TRANSACTION,
    Action.KEYRING_RESET_COMPLETED: WriteMode.SAME_TRANSACTION,
    Action.ENROLMENT_COMPLETED: WriteMode.SAME_TRANSACTION,
    Action.SIGN_IN_COMPLETED: WriteMode.SAME_TRANSACTION,
    Action.SESSION_SIGNED_OUT: WriteMode.SAME_TRANSACTION,
    Action.SIGN_IN_FAILED: WriteMode.BEST_EFFORT,
    Action.IDENTITY_AVAILABILITY_CHANGED: WriteMode.SAME_TRANSACTION,
    Action.AUDIT_RETENTION_APPLIED: WriteMode.SAME_TRANSACTION,
    Action.AUDIT_EXPORTED: WriteMode.BEST_EFFORT,
}


@dataclass(frozen=True)
class Event:
    occurred_at: datetime
    principal: Principal
    action: Action
    outcome: Outcome
    subject: str  # "" or "<kind>:<id>"; never a secret, token digest, username or user agent
    client_address: str | None = None
    request_id: str = ""

    def __post_init__(self) -> None:
        if self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware")
        if self.subject and not _SUBJECT_RE.match(self.subject):
            raise ValueError("subject must be kind:id with bounded characters")
        if self.client_address is not None and len(self.client_address) > _MAX_CLIENT_ADDRESS:
            raise ValueError("client address too long")
        if len(self.request_id) > 64:
            raise ValueError("request id too long")
        if self.action == Action.SIGN_IN_FAILED and self.principal.kind != "anonymous":
            # P3: a failed sign-in never names an account as actor.
            raise ValueError("failed sign-in must use the anonymous actor")


def write_mode(action: Action, outcome: Outcome) -> WriteMode:
    """Success of a state change is written in its transaction; everything else is best effort."""
    if outcome is Outcome.SUCCESS:
        return ACTION_WRITE_MODE[action]
    return WriteMode.BEST_EFFORT
