# ADR-0003 and DR-006 evidence: durable intake, job queue measurements and Phase 2 estimates

Prepared by Developer 1 for Product Owner review of [ADR-0003](ADR-0003.md) and DR-006. This revision answers PO-023 (tasks P2-01 to P2-04). Synthetic data only. Nothing here is approved: WP-008 and WP-009 stay Proposed, and DR-002 still governs real data. All capacity figures are provisional until DR-001 fixes the reference host and workload.

## 1. Durable intake contract (P2-02)

The first draft acknowledged a job but kept only a digest, so a worker restarted after acknowledgment had nothing to parse. Two designs close that gap.

| | A. Bounded synchronous normalization | B. Durable pending payload (recommended) |
|---|---|---|
| What commits before the `201` | Intake row, provenance and normalized rows, in one transaction | Intake row, provenance, a job row and the submitted bytes as a **pending payload**, in one transaction |
| Worker | None. Parsing happens inside the request under size, expansion and time caps and a concurrency bound | A leased worker parses the payload. In **one** transaction it writes the normalized rows, deletes the payload and completes the job |
| Restart after acknowledgment | Nothing outstanding | The job is reclaimed (lease) or redelivered, the payload is still there, and the effect applies once (primary key on intake id) |
| Bytes deleted | Never stored | When the effect commits. After a hard cap (proposed 24 h), the payload is deleted and the intake is marked `expired_unprocessed`, with an audit event |
| Backups | Normalized data only | `pending_payload` data is excluded from backups (`pg_dump --exclude-table-data`). After a restore, intakes whose payload is missing become `needs_resubmission` and are never half-applied |
| Costs | Request time grows with report size; large archives are bounded by request limits; needs its own concurrency limit (see the Argon2 lesson in WP-003) | One more table and sweeper; raw bytes exist on the live database disk for minutes, at most the cap |

**Recommendation: B.**

- **Why:** reports can arrive as large archives whose parsing should not hold a request, and ADR-0003 expects processing to outlive the request.
- **No raw-data retention:** raw bytes exist only until processed and never in backups, so this is not raw-artifact retention as AC-09 means it.
- **Escalation for DR-002:** keeping submitted bytes on the live database for up to the cap is still a real-data handling choice. It goes to the Product Owner for DR-002 before any real data. Until then, synthetic data only.

**Demonstrated.** Every benchmark run crashes one worker after a submission was acknowledged and before its payload was parsed. All 12 runs then passed every check:

- the crashed job was completed by another worker on attempt or delivery 2;
- every unique report produced exactly one analytics row;
- the analytics message total matched the fixture sum exactly;
- no pending payload remained;
- duplicates created no work;
- no producer or worker error occurred.

The `recovery` and `checks` objects in each [result file](../../prototypes/adr-0003-queue/results/2026-12-11-rerun/) hold these details.

**Identity, provenance and admission (unchanged from the first draft, now on top of B)**

- **Submission key:** `(tenant_id, sha256(raw bytes as received))`, unique. A repeat submission returns the existing intake and its state.
- **Report identity:** `(tenant_id, reporting org, report_id, date range)`, taken from the parsed content. The same identity with different bytes is quarantined as a conflict and never merged (SC-03).
- **Provenance:** route, authenticated account, receipt time, sizes and claimed org. The claimed identity is never used for authorization.
- **Admission:** a report reaches analytics only for a domain verified in that tenant (AC-06). Failure reports are refused until DR-002 allows them.

## 2. Queue measurements (P2-01 and P2-03)

**Isolation (P2-01).** [`run.sh`](../../prototypes/adr-0003-queue/run.sh) provisions its own disposable containers and removes only those carrying its run label. `bench.py` refuses unsafe targets before setup and works only in a new `bench_<run id>` schema and `bench.<run id>` queue, dropping only those. The self-check passed 7/7:

- an unrelated table and an unrelated `reports` queue survived;
- no bench schema or queue was left behind;
- a non-loopback target was refused (exit 3);
- a database with an AEGIS schema was refused (exit 3);
- a refused run created nothing.

[Self-check](../../prototypes/adr-0003-queue/results/2026-12-11-rerun/self-check.txt)

**Environment** ([file](../../prototypes/adr-0003-queue/results/2026-12-11-rerun/environment.txt)):

- PostgreSQL 18.7 (Compose image digest), limited to 2 CPU and 1 GiB;
- RabbitMQ 4.2.9 (`rabbitmq:4.2-alpine@sha256:260a1a45…`), limited to 1 CPU and 512 MiB;
- clients psycopg 3.3.10, pika 1.5.1 and Python 3.13.18;
- a 4-vCPU, 15.7 GiB sandbox, not the reference host.

**Workload:** 8 producers, 10% exact duplicates, a crash after acknowledgment, and a 51-row indexed probe every 50 ms. Both variants store and delete the payload in PostgreSQL. The RabbitMQ variant has no outbox relay, so its intake is not atomic. That gap is a finding, not a measured result.

Three runs per variant are reported as min–max. Rates are per second over the stated window:

- *submitted* and *unique* cover the intake window;
- *done (intake)* counts effects committed within the intake window;
- *done (drain)* covers the period until the last effect.

| Scenario | Variant | Submitted | Unique | Done (intake) | Done (drain) | Ack p95 ms | Submit→effect p95 s | Probe p95 ms idle → load |
|---|---|---|---|---|---|---|---|---|
| 2,000 unique, 20 ms each, 4 workers | PostgreSQL | 682–716 | 620–651 | 76–78 | 114–115 | 17.3–18.4 | 13.5–13.8 | 1.7–2.3 → 3.2–4.0 |
| | RabbitMQ | 585–666 | 532–605 | 76–83 | 111–113 | 17.7–19.6 | 13.5–13.8 | 2.0–2.6 → 3.8–5.9 |
| 20,000 unique, 2 ms each, 8 workers | PostgreSQL | 388–492 | 353–447 | 214–261 | 294–352 | 24.8–33.1 | 19.5–25.3 | 1.6–2.9 → 7.5–10.0 |
| | RabbitMQ | 432–450 | 393–409 | 267–280 | 328–346 | 26.8–29.3 | 15.6–18.2 | 1.6–1.7 → 9.0–9.2 |

**Reading the results**

- **Normal workload:** at a 20 ms parse cost the variants cannot be told apart. Both are worker-bound (about 115 effects/s from 3 surviving workers is close to the 150/s ideal) and acknowledge in about 18 ms at p95.
- **Burst:** in the 20,000 burst, both complete about 300–350 effects/s, below the unique arrival rate of about 350–450/s, so a backlog forms in either case. Now that both variants write payloads and effects to PostgreSQL, the broker no longer drains clearly faster. The first draft's gap does not hold once the effect and payload writes are included. RabbitMQ shows a lower and tighter end-to-end p95, and PostgreSQL shows more run-to-run spread.
- **Interactive probe:** p95 rises to about 8–10 ms under the burst in both variants. The probe measures correlation with load, not its cause. Intake and effect writes are shared by both variants, so the queue mechanism is not shown to be the cause.
- **Limits:** these figures come from one sandbox and are provisional. They support a comparison between the two variants. They do not set a capacity threshold.

**Recommendation for DR-006: a leased PostgreSQL job table.** The queue choice did not change throughput or interactive impact here. Only the job table gives atomic intake with no outbox relay, and it adds no service, backup scope or runbook. Revisit the broker if any of these hold on the reference workload:

- sustained unique intake exceeds what the job table drains (backlog growing for more than 1 minute);
- consumers need fan-out;
- vacuum on the job table measurably affects interactive p95.

Not tried: batch claims and `LISTEN/NOTIFY` instead of 20 ms polling.

## 3. WP-009 consumer contract draft (P2-04)

WP-009 consumes these WP-008 outputs: the intake states, the normalized report and record model, and provenance. All routes are tenant-scoped, run as the runtime role under RLS, and return 404 for foreign or unverified domain ids, as in Phase 1.

| Route (proposed) | Purpose | Notes |
|---|---|---|
| `GET /tenants/{t}/reports?state&cursor&limit` | Upload and processing states | States: `received`, `processing`, `applied`, `duplicate`, `quarantined` (reason), `unverified_domain`, `rejected` (code), `expired_unprocessed`, `needs_resubmission` |
| `GET /tenants/{t}/reports/{id}` | One intake with provenance and outcome | No raw bytes are ever served |
| `GET /tenants/{t}/analytics/summary?domain_id&from&to` | Totals: messages, SPF/DKIM aligned pass or fail, disposition | `domain_id` must be verified in `t`; range at most 366 days; UTC day boundaries |
| `GET /tenants/{t}/analytics/sources?domain_id&from&to&cursor` | Drill-down by source IP and org | Stable order with a cursor, as for domain lists |
| `GET /tenants/{t}/analytics/sources/{source}/records?...` | Normalized evidence rows | Each row links back to its report |

New capability: `analytics:read` for viewer, tenant_admin and above.

**Mapping to AC-08**

| AC-08 requirement | How it is checked |
|---|---|
| Filtering by verified domain and time | API tests with fixed fixtures; totals equal the fixture sums exactly |
| Drill-down to evidence | Source to records to report links, checked in a live browser test |
| Upload state with accessible loading, empty and error states | Fixture browser tests in the Phase 1 style, at 360 px and by keyboard |
| Alternate tenant | Gets 404 for the first tenant's domain and report ids and sees empty analytics; checked in API tests and the live suite |

## 4. Estimates (provisional; Developer 1, assuming B and a PostgreSQL job table)

These are developer-days, including tests and docs.

| Slice | Package | Days |
|---|---|---|
| Intake API and upload route, size caps, provenance, pending payload, migration | WP-008 | 4–5 |
| Safe decompression and XML parsing (RFC 9990 and RFC 7489), adversarial fixtures | WP-008 | 4–6 |
| Job table, leased worker service in Compose, retry, quarantine, payload cap sweeper | WP-008 | 3–5 |
| Normalized model, idempotent apply, verified-domain admission | WP-008 | 3–4 |
| Backup exclusion of pending payloads, `needs_resubmission` after restore, retention job and audit, rehearsal | WP-008 / AC-09 | 3–4 |
| Analytics and report-state API (section 3) with tenant isolation tests | WP-009 | 3–4 |
| Analytics and upload-state UI, accessible states, browser tests | WP-009 | 4–6 |
| AC-06 to AC-09 evidence, CI wiring, operator docs | both | 2–3 |
| **Total** | | **26–37** |

A broker would add about 4–6 days for the outbox relay, Compose service, backup scope and runbook. The WP-009 slices depend on WP-008's state and model contract and start after its review.

## 5. Decisions requested

- **ADR-0003:** accept intake design B (section 1) as the WP-008 basis.
- **DR-006:** a leased PostgreSQL job table, with the revisit triggers in section 2.
- **DR-002 (human owner, via the Product Owner):** whether submitted report bytes may sit on the live database until processed, for up to 24 h and never in backups, once real data is allowed. Until then, synthetic data only.
- **DR-001:** the reference host and workload, so that capacity thresholds can be set from these measurements.
