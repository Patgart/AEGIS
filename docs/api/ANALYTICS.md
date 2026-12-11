# DMARC analytics API (WP-009-01)

Status: **WP-009-01 implemented** (routes `backend/app/api/v1/analytics.py`; queries `backend/app/analytics/service.py`; models `backend/app/analytics/schemas.py`; no migration). It implements §3-§4 of the [WP-009 consumer contract](WP009_CONSUMER_CONTRACT.md) (approved under PO-030) and adds nothing to the model. DR-002 is open: **synthetic data only**. Requirement: AC-08.

## Activation

The analytics routes exist only together with the report routes, when `AEGIS_REPORT_INTAKE_ENABLED=true` ([REPORTS.md](REPORTS.md#activation)). Production refuses that setting while DR-002 is open. With intake off, the paths return 404 like any unknown path, and the frozen Phase 1 contract (`contracts/phase1/openapi.json`) is unchanged. The `analytics:read` capability is still listed in sessions.

## Operations

All paths are under `/api/v1/tenants/{tenant_id}/analytics`. They are read-only (`GET`, no CSRF token) and need `analytics:read`, which viewers and tenant admins have.

| Operation | Query | Success |
| --- | --- | --- |
| `GET /summary` (`getAnalyticsSummary`) | `domain_id`, `from`, `to` | 200 `AnalyticsSummary` |
| `GET /sources` (`listAnalyticsSources`) | `domain_id`, `from`, `to`, `limit` 1–200 (default 50), `cursor` | 200 `SourcePage` |
| `GET /sources/{source_ip}/records` (`listAnalyticsRecords`) | `domain_id`, `from`, `to`, `limit` 1–200 (default 50), `cursor` | 200 `RecordPage` |

Errors use the standard envelope:

| Status | Code | When |
| --- | --- | --- |
| 401 | `unauthenticated` | No valid session |
| 403 | `forbidden` | Member without `analytics:read` (audited as `analytics.read` denial) |
| 404 | `not_found` | Unknown or non-member tenant; `domain_id` unknown, of another tenant, or not verified. All look the same |
| 422 | `invalid_input` | `to` before `from`, more than 366 days, a malformed date, cursor or IP, or `limit` out of range |

## Window and counting rules

- `from` and `to` are UTC calendar dates, both inclusive, at most 366 days apart (`to - from + 1 <= 366`), from `0001-01-01` to `9999-12-31`. The last day is a valid query: the exclusive upper bound is computed in PostgreSQL, so `9999-12-31` does not overflow (PO-031).
- A report belongs to the UTC day of its `begin_at`. The window selects reports with `begin_at` in `[from 00:00Z, to + 1 day 00:00Z)`. Reports are never prorated.
- Only `aggregate_reports` and `aggregate_records` are read, as the runtime role with the tenant context set, so row-level security limits every query to the tenant. Intakes in any state other than `applied` never contribute.
- *DMARC pass* means `dkim_aligned = 'pass'` or `spf_aligned = 'pass'`. Disposition is reported separately.
- Every message count is a nonnegative **decimal string**, summed in PostgreSQL as `numeric`. Values above 2^53−1 keep every digit. Only the number of reports (`reports`) is a JSON integer.

## Models

`AnalyticsSummary`: `domain_id`, `from`, `to`, `reports` (distinct applied reports in the window), `messages`, `dmarc_pass`, `dmarc_fail`, `dkim_aligned_pass`, `dkim_aligned_fail`, `spf_aligned_pass`, `spf_aligned_fail`, `disposition` (`none`, `pass`, `quarantine`, `reject`). An empty window returns zeros.

`SourcePage`: `domain_id`, `from`, `to`, `items`, `next_cursor`. Each `SourceSummary` has `source_ip` (canonical text form), `messages`, `dmarc_pass`, `dmarc_fail`, `reports`, and `reporting_orgs` (distinct organization names, sorted, at most 20). Order: `messages` descending, then IP ascending in PostgreSQL `inet` order (IPv4 before IPv6, numeric within a family). The order is stable, so the cursor never skips or repeats a source while the data is unchanged.

`RecordPage`: `domain_id`, `from`, `to`, `source_ip`, `items`, `next_cursor`. The path accepts any valid spelling of an IPv4 or IPv6 address and answers with its canonical form. Each `EvidenceRecord` has `id`, `report` (the intake id, usable with `GET /tenants/{t}/reports/{id}`), `org_name`, `report_id`, `begin_at`, `end_at`, `source_ip`, `messages`, `disposition`, `dkim_aligned`, `spf_aligned`, `override_reasons`, `header_from`, `envelope_from`, `envelope_to`, `dkim_results` and `spf_results` (`{domain, result, selector | scope}`). Order: report `begin_at` descending, then record `id` descending.

Cursors are opaque. A malformed or out-of-range cursor (for records: a timestamp without a UTC offset or outside years 1–9999, or an id outside the `bigint` range) returns 422 `invalid_input`. A client passes `next_cursor` back unchanged with the same `domain_id`, `from` and `to`. `next_cursor` is `null` on the last page.

`org_name`, `report_id`, `header_from` and the envelope fields are reporter-supplied text: the UI renders them as text, never as markup or links.

## Evidence

`backend/tests/integration/test_analytics.py` (real PostgreSQL, runtime role):

| Assertion | Test |
| --- | --- |
| Both fixtures give 172 messages, 160 pass, 12 fail, disposition none 42 / pass 120 / quarantine 7 / reject 3; sources 160 / 7 / 3 / 2 in the contract order; records link to applied intakes | `test_fixture_totals_are_exact` |
| Sums of five records at 2^53−1 are exact strings (`45035996273704955`) | `test_counts_above_the_javascript_safe_integer_are_exact` |
| `begin_at` on both edges of a UTC day, a non-UTC offset, an empty window, a 365-day range | `test_utc_day_boundaries_use_begin_at_only` |
| 366 days (leap year) accepted; `to < from`, 367 days and bad dates refused | `test_366_day_range_is_accepted`, `test_invalid_ranges_are_rejected` |
| Cursor pagination with ties on messages; records newest first across pages | `test_sources_paginate_in_stable_order`, `test_records_paginate_newest_first` |
| Unverified, foreign and unknown domains, foreign and unknown tenants give 404 | `test_unverified_domain_and_foreign_ids_are_not_found` |
| Each tenant counts only its own copy of the same report | `test_tenants_see_only_their_own_copies` |
| Viewer reads; non-member gets 404; anonymous gets 401 | `test_viewer_reads_and_non_member_is_not_found` |
| `9999-12-31` and `0001-01-01` windows; out-of-range record cursors refused, the largest valid one accepted (PO-031) | `test_last_representable_day_is_counted_without_overflow`, `test_out_of_range_record_cursors_are_invalid_input`, `test_largest_valid_record_cursor_is_accepted` |
| Routes absent and undocumented with intake off | `test_routes_are_absent_without_report_intake` |

## User interface (WP-009-02)

The tenant workspace shows two sections when the session lists the capabilities (`frontend/src/features/reports/`):

- **DMARC reports** (`reports:read`): upload history newest first with a state filter, the contract's state labels and reason texts (a raw code is never shown alone). An expired report is final, so its guidance asks for a newly generated copy, and a duplicate of an expired file says so; only a restored report that needs resubmission asks for the same file again (PO-031). It also offers "Refresh status" and "Load more uploads". With `reports:submit`, an upload form sends the file unchanged with its media type (`.xml`, `.xml.gz`/`.gz`, `.zip`; anything else is refused before sending) and reports `new`, `duplicate` and `requeued` outcomes and every refusal code, including `Retry-After` for 429 and 503.
- **DMARC analytics** (`analytics:read`): verified domains only, UTC `from`/`to` dates (default: the last 30 days), validated before sending (order, 366 days). Results show summary tiles with exact grouped counts and shares computed with `BigInt`, disposition, a paged source table, and an evidence panel per source with paged records. Starting a new query resets source paging, so a page still loading for the previous query never blocks the new one (PO-031). Focus moves to the results heading and the evidence heading; Escape or "Back to sources" returns focus to the source's button.

Where report intake is disabled, both sections show a section error instead of signing the user out: a 404 from these routes never revalidates the session. Browser evidence: `frontend/tests/browser/reports.spec.ts` (synthetic responses).
