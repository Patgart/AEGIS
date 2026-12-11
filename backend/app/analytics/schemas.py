"""Analytics API schemas (WP-009-01). Contract: docs/api/WP009_CONSUMER_CONTRACT.md §4.

Every message count is an exact nonnegative decimal string (consumer contract §3,
"Count representation"): sums can exceed JavaScript's safe integer range.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Count = Annotated[
    str,
    Field(pattern=r"^(0|[1-9][0-9]*)$", description="Exact message count as a decimal string"),
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Dispositions(_Model):
    none: Count
    pass_: Count = Field(alias="pass")
    quarantine: Count
    reject: Count

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class AnalyticsWindow(_Model):
    domain_id: uuid.UUID
    from_: date = Field(alias="from", description="First UTC day (inclusive)")
    to: date = Field(description="Last UTC day (inclusive)")

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class AnalyticsSummary(AnalyticsWindow):
    reports: int = Field(ge=0, description="Applied reports whose begin_at falls in the window")
    messages: Count
    dmarc_pass: Count = Field(description="Messages with DKIM or SPF aligned pass")
    dmarc_fail: Count
    dkim_aligned_pass: Count
    dkim_aligned_fail: Count
    spf_aligned_pass: Count
    spf_aligned_fail: Count
    disposition: Dispositions


class SourceSummary(_Model):
    source_ip: str
    messages: Count
    dmarc_pass: Count
    dmarc_fail: Count
    reports: int = Field(ge=0)
    reporting_orgs: list[str] = Field(description="Distinct reporting organizations, sorted")


class SourcePage(AnalyticsWindow):
    items: list[SourceSummary]
    next_cursor: str | None


class AuthResult(_Model):
    domain: str
    result: str
    selector: str | None = None
    scope: str | None = None


class EvidenceRecord(_Model):
    id: int = Field(description="Stable record id")
    report: uuid.UUID = Field(description="Applied report (intake id); see GET /reports/{id}")
    org_name: str
    report_id: str
    begin_at: datetime
    end_at: datetime
    source_ip: str
    messages: Count
    disposition: str
    dkim_aligned: str
    spf_aligned: str
    override_reasons: list[str]
    header_from: str
    envelope_from: str | None
    envelope_to: str | None
    dkim_results: list[AuthResult]
    spf_results: list[AuthResult]


class RecordPage(AnalyticsWindow):
    source_ip: str
    items: list[EvidenceRecord]
    next_cursor: str | None
