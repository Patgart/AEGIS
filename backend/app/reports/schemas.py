"""Report intake API schemas (WP-008-01). Contract: docs/api/REPORTS.md."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ReportState(StrEnum):
    PENDING = "pending"
    """Bytes stored; processing scheduled or running (shown as processing)."""
    APPLIED = "applied"
    """Parsed, admitted and counted once in analytics; bytes deleted."""
    QUARANTINED = "quarantined"
    """Isolated without analytics; see state_reason. Bytes deleted."""
    UNVERIFIED_DOMAIN = "unverified_domain"
    """The policy domain is not verified in this tenant; no analytics. Bytes deleted."""
    REJECTED = "rejected"
    """Unsafe or malformed input; see state_reason. Bytes deleted."""
    EXPIRED_UNPROCESSED = "expired_unprocessed"
    """Not processed within the pending cap; bytes deleted."""
    NEEDS_RESUBMISSION = "needs_resubmission"
    """A restore lost the pending bytes; submit the identical file again."""


class SubmissionOutcome(StrEnum):
    NEW = "new"
    """First submission of these bytes in this tenant; stored and scheduled."""
    DUPLICATE = "duplicate"
    """Identical bytes were submitted before; nothing stored or scheduled."""
    REQUEUED = "requeued"
    """Identical bytes restored a needs_resubmission intake; stored and rescheduled."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportIntake(_Model):
    id: uuid.UUID
    state: ReportState
    state_reason: str | None = Field(
        description="Stable code for quarantined, rejected and unverified_domain"
    )
    received_at: datetime
    state_changed_at: datetime
    size_bytes: int = Field(ge=1, description="Size of the submitted bytes as received")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Hex SHA-256 of the submitted bytes")
    content_type: str
    submitted_by: uuid.UUID | None = Field(description="Account that first submitted the bytes")


class ReportSubmission(ReportIntake):
    outcome: SubmissionOutcome


class ReportPage(_Model):
    items: list[ReportIntake]
    next_cursor: str | None
