# ADR-0003 and DR-006 evidence: job queue prototype, intake contract and Phase 2 estimates

Prepared by Developer 1 on 2026-12-11 for Product Owner review of [ADR-0003](ADR-0003.md) and DR-006. Synthetic data only. Nothing here is approved: WP-008 and WP-009 stay Proposed until the Product Owner scopes them, and DR-002 still governs real data.

## 1. Queue prototype measurement

[`prototypes/adr-0003-queue/bench.py`](../../prototypes/adr-0003-queue/bench.py) is throwaway measurement code. Both variants use the same intake contract (section 2): a submission is keyed by tenant and SHA-256 of its raw bytes, and a duplicate is acknowledged without creating new work.

- **PostgreSQL leased job table.** The intake row and job row commit in one transaction. Workers claim jobs with `FOR UPDATE SKIP LOCKED` under a 3 s lease, and a job whose lease expires is claimed again.
- **RabbitMQ 4.2 quorum queue.** The intake row commits in PostgreSQL first. A persistent message is then published with publisher confirms, and workers ack after recording the result. This path was measured **without** a transactional outbox, so a crash between commit and publish would lose the job. Production would need an outbox and relay.

**Setup.** PostgreSQL 18 (Compose image) limited to 2 CPU and 1 GiB. RabbitMQ `rabbitmq:4.2-alpine` (`sha256:260a1a45…`) limited to 1 CPU and 512 MiB. The host is a 4-vCPU sandbox, not the reference host.

**Workload.** 8 producers submit a burst of reports; 10% are exact duplicates. One worker crashes while holding a job. A probe runs an indexed 51-row page query (the domain-list shape) every 50 ms, idle and under load. Raw results are in [`prototypes/adr-0003-queue/results/`](../../prototypes/adr-0003-queue/results/).

| Scenario | Variant | Lost | Duplicates acknowledged without new work | Intake rate | Ack p95 | Submit→result p95 | Drain | Probe p95 idle → load |
|---|---|---|---|---|---|---|---|---|
| 2,000 reports, 20 ms each, 4 workers | PostgreSQL | 0 | 200/200 | 1,074/s | 11.4 ms | 13.2 s | 15.9 s | 1.8 → 3.1 ms |
| same | RabbitMQ | 0 | 200/200 | 942/s | 12.8 ms | 12.6 s | 15.6 s | 2.0 → 3.4 ms |
| 20,000 reports, 2 ms each, 8 workers | PostgreSQL | 0 | 2,000/2,000 | 503/s | 26.6 ms | 17.8 s | 51.5 s | 2.7 → 9.8 ms |
| same | RabbitMQ | 0 | 2,000/2,000 | 568/s | 22.2 ms | 21 ms | 38.7 s | 2.1 → 10.4 ms |

In both variants the crashed worker's job completed exactly once. PostgreSQL reclaimed it after the lease, and RabbitMQ redelivered it.

**Reading the results**

- **Normal parsing cost.** At a realistic per-report cost (20 ms), the two are equivalent. Both are worker-bound, acknowledge in about 11–13 ms at p95, and lose nothing.
- **Burst ceiling.** In the 20,000-report burst, the naive single-row claim made the PostgreSQL queue fall behind: about 390 completions/s against about 500 submissions/s, so the backlog grew. The broker kept pace. Batch claims or `LISTEN/NOTIFY` instead of 20 ms polling are known remedies that were not tried here.
- **Interactive impact.** Interactive p95 rose from about 2–3 ms to about 10 ms with either variant. That cost comes from intake writes to PostgreSQL, which both variants share, not from the queue.
- **Atomicity.** Only the PostgreSQL variant gives atomic intake without additional components.

**Recommendation for DR-006: a leased PostgreSQL job table for Phase 2.**

- **Why:** it meets AC-07's atomicity and retry requirements with no new service, backup scope or runbook. Its measured ceiling, at least 390 jobs/s with naive claims, is orders of magnitude above aggregate-report volumes, which arrive daily per reporting organisation.
- **Revisit the broker if any of these occur:**
  - sustained intake above 100 jobs/s;
  - a need for fan-out to separate consumers;
  - queue maintenance (vacuum on the job table) measurably affecting interactive p95 on the reference host.
- **Guardrails:**
  - delete finished jobs on a schedule;
  - a partial index on claimable states;
  - batch claims if the backlog exceeds one minute.

## 2. Proposed provenance and deduplication contract (precondition for WP-008 estimates)

- **Identity of a submission.** Key it on `(tenant_id, sha256(raw bytes as received))`. That key is unique, and a repeat submission returns the existing intake id and state with `200` instead of `201`. This makes concurrent duplicates idempotent (AC-07), as the prototype's 10% duplicates confirmed.
- **Identity of a report.** Use `(tenant_id, reporting org, report_id, date range)` from the parsed content, kept separate from the submission. A second submission with the same report identity but different bytes is marked a **conflict** and quarantined, never merged (SC-03).
- **Provenance record.** It holds:
  - the route (`upload` or `api`), the authenticated account, and the receipt time;
  - byte size, compressed and expanded;
  - the claimed reporting org;
  - the verified domain the report was matched to.

  The claimed identity is stored, but never trusted for authorization.
- **Admission.** A report reaches analytics only when its `policy_published` domain is a domain verified for that tenant. Otherwise it is held as `unverified_domain` and is never used to verify a domain (AC-06).
- **Failure reports** (RUF) are refused at intake until DR-002 permits them.
- **Raw artifacts.** None are retained by default. The prototype stores only the digest and metrics. Keeping raw bytes for reprocessing waits on DR-002 (AC-09 "document whether raw artifacts exist").
- **Exactly-once effect.** Normalized rows are written in one transaction, keyed by intake id, so a reclaimed job cannot double-count (prototype `results` table, AC-07 retry).

## 3. Synthetic validation cases (fixtures to build first in WP-008)

| Case | Expectation | AC |
|---|---|---|
| RFC 9990 aggregate, gzip | Accepted; record counts and per-source totals match the fixture exactly | AC-06 |
| Legacy RFC 7489 aggregate, zip | Same, normalized to the same model | AC-06 |
| Same bytes submitted 2× concurrently, 2 tenants | One intake per tenant, one result each, second call answers existing | AC-07 |
| Same report id, different bytes | Conflict, quarantined, no analytics change | AC-07, SC-03 |
| Report for an unverified or foreign domain | Held as `unverified_domain`; no analytics; no domain verified | AC-06 |
| Oversize upload; decompression bomb (ratio and absolute cap); nested archive | Rejected before full expansion, bounded memory and time | AC-07, SC-02 |
| DTD, external entity, entity expansion, deep nesting | Rejected by parser configuration | AC-07, SC-02 |
| Truncated or malformed XML / archive | Rejected with a stable error code, nothing persisted beyond intake state | AC-07 |
| Worker killed mid-parse | Job reclaimed after lease; totals counted once | AC-07 |
| Failure report (RUF) | Refused at intake | AC-06, DR-002 |
| Retention run over expired synthetic data, then restore and reapply | Deleted with audit evidence; restored copy re-expired before serving | AC-09 |
| Viewer in tenant B | Sees none of tenant A's analytics or upload states | AC-08 |

## 4. Estimates (Developer 1, assuming DR-006 = PostgreSQL job table)

These are ranges in developer-days, including tests and docs, and excluding PO review time.

| Slice | Package | Days |
|---|---|---|
| Intake API and upload route, size limits, provenance schema and migration | WP-008 | 3–4 |
| Safe decompression and XML parsing (RFC 9990 and RFC 7489), fixtures above | WP-008 | 4–6 |
| Job table, leased workers in a separate Compose service, retry and quarantine | WP-008 | 3–4 |
| Normalized aggregate model, idempotent apply, verified-domain admission | WP-008 | 3–4 |
| Retention job and audit, restore-then-retention in the rehearsal | WP-008 / AC-09 | 2–3 |
| Analytics API: filters by verified domain and time, drill-down, tenant isolation tests | WP-009 | 3–4 |
| Analytics and upload-state UI with accessible loading, empty and error states, browser tests | WP-009 | 4–6 |
| AC-06–09 evidence, CI wiring, operator docs | both | 2–3 |
| **Total** | | **24–34** |

A broker instead of the job table would add about 4–6 days: outbox relay, Compose service, backup and restore scope, and runbook.

## 5. Decisions requested

- **DR-006:** approve a leased PostgreSQL job table for Phase 2 with the revisit triggers above, or ask for the batch-claim variant to be measured first.
- **ADR-0003:** accept the intake contract in section 2 as the basis for WP-008.
- **DR-002 (human owner):** whether raw aggregate reports may be retained, and for how long. Until then the design keeps none.
