# WP-009 consumer contract for WP-008 outputs

Status: **approved for synthetic WP-009 implementation** under [PO-030](../quality/ACCEPTANCE_REGISTER.md#po-030--wp-008-acceptance-and-wp-009-release). It finalizes the [P2-04 draft](../decisions/ADR-0003-evidence.md#3-wp-009-consumer-contract-draft-p2-04), which was accepted for planning, against what WP-008 shipped (main `6d21fc1`). WP-009 builds on this page only. A change to anything listed here is a contract change and needs PO review. Synthetic data only while DR-002 is open.

## 1. What WP-009 may read

WP-009 reads the tables below as the **runtime role**, inside a transaction with the tenant context set (`set_tenant_context`). Every table is tenant-scoped under forced row-level security, so a missing context returns no rows (fail closed). WP-009 never writes to these tables. The intake API, worker, sweeper and restore parking step write the data listed below.

| Source | Grain | Written by |
| --- | --- | --- |
| `report_intakes` | One row per tenant and distinct submitted bytes (`UNIQUE (tenant_id, sha256)`) | Intake API, worker, sweeper, restore parking |
| `aggregate_reports` | One row per **applied** intake (`intake_id` is the primary key and the intake's id) | Worker, in the transaction that sets `applied` |
| `aggregate_records` | One row per record of an applied report | Worker, in the same transaction |
| `audit_events` (`report.*`) | Submission, processing, expiry and parking events | Intake API, worker, operator CLI |

`report_pending_payloads`, `report_jobs` and `report_requeue_events` are internal to WP-008. WP-009 does not read them. No WP-009 route may ever return submitted bytes.

## 2. Intake states (stable)

| State | UI label (proposed) | Final | `state_reason` values |
| --- | --- | --- | --- |
| `pending` | Processing | no | – |
| `applied` | Processed | yes | – |
| `quarantined` | Not counted | yes | `failure_report`, `identity_conflict`, `retries_exhausted` |
| `rejected` | Rejected | yes | `unsafe_xml`, `malformed_xml`, `malformed_archive`, `nested_archive`, `oversize_expansion`, `not_aggregate_report`, `invalid_report` |
| `unverified_domain` | Domain not verified | yes | `domain_not_verified` |
| `expired_unprocessed` | Expired before processing | yes | – |
| `needs_resubmission` | Upload the same file again | no | – |

Transitions and their owners are listed in [REPORTS.md](REPORTS.md#states). A UI that shows a reason maps the stable code to text and never shows the raw code alone. New reason codes may be added; WP-009 shows an unknown code as a generic "not counted" or "rejected" message.

The existing routes `GET /tenants/{t}/reports` (`state`, `cursor`, `limit`) and `GET /tenants/{t}/reports/{id}` (capability `reports:read`) already serve these states and provenance ([REPORTS.md](REPORTS.md#operations)). WP-009 reuses them for the upload-state UI.

## 3. Normalized model (stable)

`aggregate_reports`

| Column | Meaning |
| --- | --- |
| `intake_id` | The applied intake; links a report to its provenance (`received_at`, `submitted_by`, `sha256`) |
| `domain_id` | The tenant's domain that was **verified** when the report was applied. Reports for unverified domains never get a row |
| `format` | `rfc9990` or `rfc7489` |
| `org_name`, `email`, `report_id` | As reported, after validation. Display text only, never used for authorization |
| `begin_at`, `end_at` | Report date range, UTC, `end_at >= begin_at` |
| `policy` | Published policy as JSON: `domain`, `p`, `sp`, `adkim`, `aspf`, plus `pct` (RFC 7489) or `np`, `testing`, `discovery_method` (RFC 9990) when reported |
| `record_count`, `message_count` | Number of records and the sum of their `message_count` |
| `applied_at` | When the worker applied it |

`aggregate_records`

| Column | Meaning |
| --- | --- |
| `id` | Stable record id, for drill-down links |
| `intake_id`, `domain_id` | Parent report and its domain |
| `source_ip` | `inet`, IPv4 or IPv6 |
| `message_count` | Messages in this row, at most 2^53−1 |
| `disposition` | `none`, `pass`, `quarantine`, `reject` (RFC 9990 adds `pass`) |
| `dkim_aligned`, `spf_aligned` | DMARC-aligned results, `pass` or `fail` |
| `override_reasons` | Policy override reason types (array, possibly empty) |
| `header_from`, `envelope_from`, `envelope_to` | Identifiers as reported; the last two may be null |
| `dkim_results`, `spf_results` | Raw authentication results: arrays of `{domain, selector, result}` and `{domain, scope, result}` |

**Invariants WP-009 may rely on**

1. Applying an intake creates exactly one `aggregate_reports` row. Its records sum to the report's `message_count`. Domain removal cascades to analytics rows. Upload history can still show the intake as `applied`.
2. A report counts once per tenant. Identical bytes deduplicate at intake. A different file with the same reporting organization, report id and date range is quarantined (`identity_conflict`), never merged. Another tenant's copy counts only in that tenant.
3. Rows appear only in the transaction that sets `applied`. Retries, worker crashes and restores never add a second copy.
4. `domain_id` always belongs to the same tenant. Deleting a domain removes its reports and records (`ON DELETE CASCADE`).
5. No raw report bytes are stored next to these rows.

**Time semantics.** A report covers `[begin_at, end_at]`. For day-based analytics, WP-009 assigns a report to the UTC day of `begin_at`. A range filter `from`/`to` (UTC dates, at most 366 days) selects reports with `begin_at` in `[from 00:00, to + 1 day 00:00)`. Reports are not prorated across days. Any other rule must be added here first.

**Alignment summary.** A record counts as *DMARC pass* when `dkim_aligned = 'pass'` or `spf_aligned = 'pass'`, otherwise as *DMARC fail*. The summary uses reported alignment and keeps disposition separate. Totals are sums of `message_count`. [RFC 9989 §5.3.5](https://www.rfc-editor.org/rfc/rfc9989.html#section-5.3.5)

**Count representation.** Analytics returns every message count as a nonnegative decimal string, including per-record, summary, disposition and per-source counts. Sum and sort counts numerically before encoding. The browser preserves their digits even above JavaScript's safe integer range.

## 4. Analytics routes (from P2-04, unchanged)

| Route | Purpose | Notes |
| --- | --- | --- |
| `GET /tenants/{t}/analytics/summary?domain_id&from&to` | Totals: messages, DMARC pass/fail, DKIM and SPF aligned pass/fail, disposition | `domain_id` must be a verified domain of `t`, otherwise 404 |
| `GET /tenants/{t}/analytics/sources?domain_id&from&to&cursor&limit` | Per source IP: messages, pass/fail, reporting organizations | Stable order (messages desc, then IP), opaque cursor |
| `GET /tenants/{t}/analytics/sources/{source}/records?domain_id&from&to&cursor` | Evidence rows | Each row links to its report (`intake_id`) |

New capability: `analytics:read` for viewer, tenant_admin and above. Foreign or unknown tenant, domain, report and record ids return 404, as in Phase 1. Analytics are computed from `aggregate_*` only, never from intakes in other states.

## 5. Fixed fixtures and exact expectations

Fixtures live in [`backend/tests/fixtures/reports/`](../../backend/tests/fixtures/reports/README.md). WP-009 tests use them with `example.com` verified in the submitting tenant. Both reports cover 2026-12-11T00:00:00Z to 2026-12-11T23:59:59Z, so they fall on the same UTC day, 2026-12-11.

| Fixture | Org / report id | Records | Messages | DMARC pass | DMARC fail | Disposition |
| --- | --- | --- | --- | --- | --- | --- |
| `rfc9990-example.com.xml` | receiver.example / synthetic-9990-0001 | 3 | 130 | 120 | 10 | pass 120, quarantine 7, reject 3 |
| `rfc7489-example.com.xml` | legacy-receiver.example / legacy-7489-0001 | 2 | 42 | 40 | 2 | none 42 |
| Both, one tenant | – | 5 | 172 | 160 | 12 | none 42, pass 120, quarantine 7, reject 3 |

Per source, both fixtures together: `192.0.2.10` 160 messages (pass), `2001:db8::25` 7 (fail), `198.51.100.77` 3 (fail), `203.0.113.5` 2 (fail).

| Scenario | Expected analytics |
| --- | --- |
| Both fixtures in tenant A, `example.com` verified | Totals as in the last row above |
| Same fixtures, `example.com` not verified | Intakes `unverified_domain`; analytics empty |
| Same bytes submitted again | `duplicate`; totals unchanged |
| Tenant B submits the same files | Tenant B gets its own totals; tenant A unchanged; each tenant gets 404 for the other's ids |
| `failure-report.eml` | When sent through a supported upload wrapper, refused before storage (422 `failure_report_disabled`); analytics unchanged. Unsupported media types are refused with 415. |

`tests/unit/test_report_parser.py` and `tests/integration/test_report_processing.py` assert the per-fixture counts. A WP-009 test asserting the table above is part of AC-08.
