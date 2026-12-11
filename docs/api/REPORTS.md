# Aggregate report intake API (WP-008 contract)

Status: **WP-008-01 to WP-008-03 and WP-008-05 to WP-008-09 implemented** (routes `backend/app/api/v1/reports.py`; logic `backend/app/reports/`: `service.py` intake, `parser.py` parsing, `processing.py` per-intake outcome, `worker.py` leased worker and sweeper; migrations `0006_report_intake`, `0007_aggregate_reports`, `0008_report_worker`). Acceptance evidence: [WP008_EVIDENCE.md](../quality/WP008_EVIDENCE.md). Decisions: [ADR-0003](../decisions/ADR-0003.md) (approved with conditions, PO-025), DR-006 (leased PostgreSQL job table). DR-002 is open: **synthetic data only**. Requirements: AEGIS-DATA-001, AEGIS-FR-003, AC-06, AC-07, AC-09.

This document and the [WP-009 consumer contract](WP009_CONSUMER_CONTRACT.md) are the shared contract that WP-009 consumes. Changes to states, fields or codes after Product Owner review go through a contract change, as for Phase 1.

## Activation

Report intake is **off by default**. The routes below exist only when the operator sets `AEGIS_REPORT_INTAKE_ENABLED=true`, and the API refuses to start with that setting in `production` while DR-002 is open. Enable it only in development or test environments with synthetic reports (PO-026). With intake off, the paths return 404 like any unknown path. The `reports:*` capabilities are still listed in sessions.

## Operations

All paths are under `/api/v1/tenants/{tenant_id}/reports`. Unknown tenant, non-member tenant and another tenant's report id all return the same 404.

| Operation | Capability | Success | Errors |
| --- | --- | --- | --- |
| `POST ""` submit | `reports:submit` (tenant admin) + `Origin` + `X-CSRF-Token` | 201 `ReportSubmission` (`outcome: new`); 200 `ReportSubmission` (`outcome: duplicate` or `requeued`) | 401, 403, 404, 413 `report_too_large`, 415 `unsupported_media_type`, 408 `upload_timeout`, 422 `empty_report`, `failure_report_disabled` or a parser code (nothing stored; see [admission](#admission-before-storage-po-026-po-027)), 429 `intake_backlog_full` (+`Retry-After`), 503 `intake_busy` (+`Retry-After`) |
| `GET ""` list | `reports:read` (tenant admin, viewer) | 200 `ReportPage`, newest first, `limit` 1–200 (default 50), opaque `cursor`, optional `state` filter | 401, 404, 422 bad cursor or state |
| `GET /{report_id}` | `reports:read` | 200 `ReportIntake` | 401, 404 |

The request body of a submission is the report file itself, not JSON. `Content-Type` must be one of `application/xml`, `text/xml`, `application/gzip`, `application/x-gzip` or `application/zip` (parameters such as `charset` are ignored). The submission route is the documented route for both manual (browser) and API clients; Phase 1 authenticates both with a session and CSRF token. API tokens for unattended clients are a later decision.

```bash
# Synthetic example: a signed-in session cookie and its CSRF token
curl -sS -X POST "https://aegis.example/api/v1/tenants/$TENANT/reports" \
  -H "Origin: https://aegis.example" -H "X-CSRF-Token: $CSRF" -b "$COOKIE_JAR" \
  -H "Content-Type: application/gzip" --data-binary @synthetic-report.xml.gz
```

## Models

`ReportIntake`

| Field | Meaning |
| --- | --- |
| `id` | Intake id (UUID) |
| `state` | See [states](#states) |
| `state_reason` | Stable code for `quarantined`, `rejected` and `unverified_domain`, otherwise `null` |
| `received_at` | Server receipt time (UTC) |
| `state_changed_at` | Time of the last state change |
| `size_bytes` | Size of the submitted bytes as received |
| `sha256` | Hex SHA-256 of the submitted bytes; with the tenant, the deduplication key |
| `content_type` | Normalized media type as submitted |
| `submitted_by` | Account that first submitted these bytes |

`ReportSubmission` is a `ReportIntake` plus `outcome`: `new`, `duplicate` (the same tenant already submitted identical bytes; nothing was stored or scheduled) or `requeued` (identical bytes restored a `needs_resubmission` intake). A duplicate is a submission outcome, never a stored state. `ReportPage` is `{items, next_cursor}`.

No route ever returns the submitted bytes.

## States

| State | Meaning | Entered by |
| --- | --- | --- |
| `pending` | Bytes stored, processing scheduled or running. The UI shows *processing* | Submission (`new`) or resubmission (`requeued`) |
| `applied` | Parsed, admitted and counted once in analytics; bytes deleted | Worker |
| `quarantined` | Isolated without analytics, with `state_reason` (for example `identity_conflict`, `failure_report`, `retries_exhausted`); bytes deleted | Worker |
| `unverified_domain` | The report's policy domain is not a verified domain of this tenant; bytes deleted | Worker |
| `rejected` | Unsafe or malformed input, with `state_reason` (for example `oversize_expansion`, `unsafe_xml`, `malformed_archive`); bytes deleted | Worker |
| `expired_unprocessed` | Not processed within the pending cap (proposed 24 h); bytes deleted, audited | Sweeper (WP-008-03) |
| `needs_resubmission` | A restore lost the pending bytes; the job is parked until identical bytes arrive. The UI asks to upload the same file again | Restore parking step (`park-pending`) |

Allowed transitions: `pending` → any other state except `needs_resubmission` by the worker or sweeper; `pending` → `needs_resubmission` only by the operator restore step; `needs_resubmission` → `pending` only by a submission of identical bytes in the same tenant. Every other state is final. Submitting bytes that match a final state returns `duplicate` with that state; to retry a rejected report, fix and submit different bytes.

## Admission before storage (PO-026, PO-027)

Admission fails closed. Before a submission is stored, the API unpacks the container and parses and validates the whole document exactly as processing will. The same bounds and rules apply (see the next section). Only a valid RFC 9990 or RFC 7489 aggregate report is stored. Anything else gets 422 with a stable code, and no intake, payload, job or audit row is written:

| Code | Cause |
| --- | --- |
| `failure_report_disabled` | An RFC 6591 failure report, raw or inside gzip or zip; failure-report intake stays disabled under DR-002 |
| `malformed_archive`, `nested_archive`, `oversize_expansion` | Unsafe or invalid container, nesting, or too large after decompression or in element or record count |
| `unsafe_xml`, `malformed_xml` | DOCTYPE or entities; not well-formed XML (including plain text, JSON and other non-XML content) |
| `not_aggregate_report` | Well-formed XML whose root is not `feedback` (HTML, other XML documents) |
| `invalid_report` | A `feedback` document that fails the required fields, enumerations or bounds |

Processing parses again and applies the same rules as a second line, so the `rejected` states below remain defined.

## Parsing and admission (WP-008-02)

Processing one intake happens in one transaction: parse the pending bytes, decide the outcome, store the normalized report only when applied, delete the bytes, record the final state and complete the job. If it fails before commit, nothing changed and it can run again without double counting.

- **Formats:** RFC 9990 (namespace `urn:ietf:params:xml:ns:dmarc-2.0`, `version` 1.0 if present) and legacy RFC 7489 (no namespace). The container is detected from its bytes, not from `Content-Type`: raw XML, gzip (one member) or zip (exactly one unencrypted `.xml` member, stored or deflated).
- **Bounds** (operator settings): at most `AEGIS_REPORT_MAX_EXPANDED_BYTES` = 50 MiB after decompression and `AEGIS_REPORT_MAX_RECORDS` = 100,000 records; depth 16; 100 authentication results per record. Records are interpreted as they close, so memory follows the normalized output.
- **Safe XML:** expat with no DTD processing. Any DOCTYPE, entity declaration or external entity is rejected before expansion.
- **Fail closed:** required fields, integer ranges, IP addresses and the RFC enumerations (union of both RFCs) are checked. Unknown optional elements are ignored and `<extension>` is never interpreted.
- **Admission:** the published policy domain must be a *verified* domain of the submitting tenant. A report never verifies or authorizes a domain, and the claimed organization is never used for authorization.
- **Identity:** `(tenant, lower(org_name), report_id, date range begin, date range end)` is unique among applied reports, as approved in the ADR-0003 evidence. A different file with the same identity is quarantined and never merged; the same report id for another period is a distinct report.
- **Storage bounds:** `date_range` values must lie between 0 and 253402300799 (9999-12-31T23:59:59Z), per-record counts at most 2^53−1 and the report's message total at most 2^63−1. Values beyond them are `rejected` / `invalid_report` and no normalized rows are written.

| Final state | `state_reason` | Cause |
| --- | --- | --- |
| `applied` | – | Stored in `aggregate_reports` and `aggregate_records` |
| `rejected` | `unsafe_xml` | DOCTYPE, entity declaration or external entity |
| `rejected` | `malformed_xml` | Not well-formed XML, undeclared entity, unsupported encoding |
| `rejected` | `malformed_archive` | Invalid, truncated or multi-member gzip; zip with other than one `.xml` member, encryption or unsupported compression |
| `rejected` | `nested_archive` | An archive inside an archive |
| `rejected` | `oversize_expansion` | Expansion, element or record cap exceeded |
| `rejected` | `not_aggregate_report` | Root element is not `feedback` |
| `rejected` | `invalid_report` | Missing or invalid required field, bad enumeration value, unknown namespace, no records |
| `quarantined` | `failure_report` | An RFC 6591 failure report that passed intake screening (second line only; intake refuses them) |
| `quarantined` | `identity_conflict` | Same reporting organization, report id and date range as an applied report, different bytes |
| `unverified_domain` | `domain_not_verified` | Policy domain not verified in this tenant |

Audit event `report.processed` (actor `system`, details `outcome` and `reason`). Synthetic fixtures with exact expected counts: [`backend/tests/fixtures/reports/`](../../backend/tests/fixtures/reports/README.md).

## Authorization

- `reports:submit` (tenant admin) submits; `reports:read` (tenant admin, viewer) lists and reads. Instance admins have no implicit tenant access (ADR-0002).
- The deduplication key is `(tenant_id, sha256(bytes as received))`, unique. A submission can only ever match its own tenant's intake, so resubmission needs no extra capability and there is no admin requeue route. Another tenant submitting the same bytes gets its own intake.
- The claimed reporting organization and policy domain inside the report are never used for authorization; admission is by verified domain of the submitting tenant (AC-06, WP-008-02).

## Storage and concurrency

One request transaction stores the intake row (provenance: tenant, account, receipt time, size, media type, digest, request id), the bytes as a pending payload and the queued job, plus the audit event `report.submitted` (details `outcome`). It commits before the response is sent, so a `201` or `requeued` means the bytes are durable.

- **Concurrent identical submissions** in one tenant: the unique key admits one `new`; the rest wait for it and return `duplicate`. A resubmission takes the intake row lock, so exactly one concurrent resubmission returns `requeued`, the rest `duplicate`.
- **Database connections during uploads**: none is held while an upload waits for a slot or streams. Session, CSRF, membership and `reports:submit` are checked in a short transaction before the body is read, and again in the transaction that stores the report, so access revoked during the upload is honoured (404 or 403, nothing stored). When the recheck finds the role no longer grants `reports:submit`, the storing transaction ends and its connection returns to the pool first; the denied `report.submitted` audit event is then written in its own transaction (WP-008-07), so a denial never waits on a second pooled connection.
- **Upload bounds** (operator settings, defaults): body at most `AEGIS_REPORT_MAX_UPLOAD_BYTES` = 10 MiB as received (larger `Content-Length` is refused before reading; a longer stream is cut off at the limit); at most `AEGIS_REPORT_UPLOAD_MAX_CONCURRENCY` = 2 uploads buffered at once per API process, others wait up to 10 s and then get 503 `intake_busy`.
- **Pending bounds per tenant**: at most `AEGIS_REPORT_MAX_PENDING_PER_TENANT` = 100 pending intakes and `AEGIS_REPORT_MAX_PENDING_BYTES_PER_TENANT` = 100 MiB of pending bytes; beyond that a submission that would store bytes gets 429 `intake_backlog_full` with `Retry-After`. Checks run under a per-tenant transaction lock, so concurrent submissions cannot overshoot.
- Tables `report_intakes`, `report_pending_payloads`, `report_jobs` and `report_requeue_events` are tenant-scoped with forced row-level security.

## Worker (WP-008-03)

`python -m app.reports.worker` (Compose service `worker`, profile `reports`, no ports) processes pending intakes with its own database role `aegis_worker`. `--once` sweeps, processes until nothing is claimable and exits. Several workers can run at once.

- **Privilege boundary (WP-008-08).** Only `aegis_worker` may execute the cross-tenant functions below; the API's `aegis_runtime` gets `permission denied`. The worker role has only the table privileges processing needs and no access to accounts, sessions, memberships or tenants ([RUNTIME.md](../operations/RUNTIME.md#database-roles)). Tenant row-level security applies to both roles.
- **Claim.** `report_job_claim` (SECURITY DEFINER, migration 0008) leases one job in its own short transaction: `queued` and due, or `running` with an expired lease, and only if its pending bytes exist. It increments `attempts`, which is the fencing token, and returns only the intake id, tenant id and attempt. Cross-tenant visibility comes from policies that apply only to the migrator role (the function owner): SELECT and UPDATE on `report_jobs`, SELECT on `report_pending_payloads` and `report_intakes`. The worker and runtime roles keep the tenant policy only.
- **Ownership.** Processing runs in one transaction with the intake's tenant context, bounded by the lease: `statement_timeout` and `idle_in_transaction_session_timeout` equal to the lease, and `transaction_timeout` for the whole transaction on PostgreSQL 17+ (the Compose and CI version is 18). It first locks the job row and checks it is still `running` for this worker and attempt. Claims use `FOR UPDATE SKIP LOCKED`, so a job cannot be handed to another worker while it is processed, even past its lease. A worker that lost its lease before locking finds another attempt and does nothing.
- **One effect.** Effect, byte deletion, final state, job completion and the `report.processed` audit event commit together. A worker that dies holds no lock; its job is reclaimed when the lease expires and the next attempt starts from the unchanged pending bytes.
- **Retries.** An exception rolls processing back and requeues the job after `retry_seconds × 2^(attempt−1)` with `last_error_code` (exception class name only). A claim whose attempt exceeds `max_attempts` (for example input that crashes workers) is not processed again: the intake becomes `quarantined` / `retries_exhausted` and its bytes are deleted.
- **Pending cap (WP-008-09).** The sweeper runs in its own thread every `AEGIS_REPORT_SWEEP_INTERVAL_SECONDS`, independent of processing, so a long processing transaction does not delay it (measured: a payload made due while another job was being processed expired after 1.0 s with a 1 s interval). Each batch calls `report_expiry_lock`, which locks up to 100 jobs whose bytes are older than `AEGIS_REPORT_PENDING_CAP_SECONDS` (default 24 h), oldest first, skipping jobs locked by processing *before* the limit applies. In the same transaction it deletes their bytes and marks them `expired_unprocessed` with audit event `report.expired` (actor `system`). Batches repeat until fewer than a full batch is due, so locked or older rows never hold back later due rows. Jobs being processed finish normally and are expired by a later sweep if they are still pending. A requeued intake's cap starts again at resubmission.
- **Overdue signal.** After every sweep, `report_pending_overdue` counts bytes still older than the cap. If any remain (for example because their jobs are being processed), the worker logs `report_pending_overdue` at WARNING with `overdue` and `oldest_overdue_seconds`. Alert on this event; it should be rare and short-lived.

| Setting | Default | Meaning |
| --- | --- | --- |
| `AEGIS_REPORT_WORKER_LEASE_SECONDS` | 120 | Lease per claim; also the processing statement timeout |
| `AEGIS_REPORT_WORKER_MAX_ATTEMPTS` | 3 | Claims before `retries_exhausted` |
| `AEGIS_REPORT_WORKER_RETRY_SECONDS` | 30 | Base retry delay, doubled per attempt |
| `AEGIS_REPORT_WORKER_POLL_SECONDS` | 1 | Idle poll interval |
| `AEGIS_REPORT_PENDING_CAP_SECONDS` | 86400 | Pending cap (DR-002 escalation: 24 h proposed) |
| `AEGIS_REPORT_SWEEP_INTERVAL_SECONDS` | 60 | Sweeper interval |

The worker refuses to start while `AEGIS_REPORT_INTAKE_ENABLED` is false.

## Restore parking (WP-008-03)

`scripts/restore.sh` runs `python -m app.cli park-pending` in the `migrate` service (migrator credentials) after migrating and before the API starts. Every `pending` intake without bytes becomes `needs_resubmission`, its job `parked` (never claimed), with audit event `report.parked` (actor `operator_cli`, reason `pending_bytes_not_restored`). Intakes that still have bytes are left alone, so the step is safe to repeat. A same-tenant submission of identical bytes then requeues the intake exactly once (`200 requeued`, a `report_requeue_events` row, attempts reset); later identical submissions return `duplicate`. Another tenant's identical bytes create that tenant's own intake.

## Where submitted bytes exist

| Location | How long | Deleted by |
| --- | --- | --- |
| API process memory | During the upload and the persistence transaction | End of the request |
| `report_pending_payloads` (live table) | From the commit before `201` until processing commits or the pending cap | Processing (applied, rejected, quarantined, `retries_exhausted`) or the sweeper (`expired_unprocessed`), in the same transaction as the state change |
| Worker process memory | During one processing attempt | End of the attempt |
| Dead tuples in the table and TOAST files | After deletion until (auto)vacuum reclaims the space | Vacuum; the file pages are reused, not overwritten immediately |
| WAL segments | After insertion until the segment is recycled after checkpoints | WAL recycling (typically minutes; longer under replication slots) |
| Logical backups (`scripts/backup.sh`) | Never | The table's data is excluded (`--exclude-table-data`) |
| Restored instances | Never | Pending intakes are parked; tenants resubmit identical bytes |

Logs and audit events never contain report bytes or content. Physical backups, WAL archiving, replicas and volume snapshots are **not supported** because they would carry pending bytes (and dead tuples) beyond the cap. Whether this is acceptable for real data is DR-002; until it is decided, only synthetic reports are allowed.
