"""Domain API schemas (WP-004), frozen early so WP-005 can build against fixtures.

The contract is described in docs/api/DOMAINS.md. These models are the single source for
the published Phase 1 contract (contracts/phase1/openapi.json) and validate its fixtures.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DomainStatus(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"


class VerificationOutcome(StrEnum):
    VERIFIED = "verified"
    """The exact current challenge value was found; the domain moved to verified now."""
    ALREADY_VERIFIED = "already_verified"
    """The domain was verified before this call; nothing changed (replay or race)."""
    PENDING = "pending"
    """No TXT record exists at the record name yet; DNS may still be propagating."""
    MISMATCH = "mismatch"
    """TXT records exist at the record name, but none equals the current challenge value."""
    EXPIRED = "expired"
    """The current challenge has expired; issue a new one."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DomainCreate(_Model):
    name: str = Field(
        min_length=1,
        max_length=300,
        description="Domain name as typed; Unicode or A-label. Normalized server-side; "
        "the normalized name may be at most 236 octets so that the challenge record name "
        "(_aegis-challenge.<name>) fits the 253-octet DNS limit.",
        examples=["Example.COM.", "bücher.example"],
    )


class Domain(_Model):
    id: uuid.UUID
    name: str = Field(description="Normalized ASCII name (IDNA A-label, lower case, no dot)")
    display_name: str = Field(description="Unicode form of name, for display only")
    status: DomainStatus
    created_at: datetime
    verified_at: datetime | None
    challenge_expires_at: datetime | None = Field(
        description="Expiry of the current challenge; null when none is active or verified"
    )


class DomainPage(_Model):
    items: list[Domain]
    next_cursor: str | None = Field(description="Pass as ?cursor= for the next page")


class Challenge(_Model):
    domain_id: uuid.UUID
    record_name: str = Field(description="Fully qualified TXT record name to create")
    record_type: str = Field(pattern="^TXT$")
    record_value: str = Field(
        description="Exact TXT value. Shown only in this response: the server stores a hash."
    )
    expires_at: datetime


class VerificationResult(_Model):
    outcome: VerificationOutcome
    domain: Domain
    checked_at: datetime
