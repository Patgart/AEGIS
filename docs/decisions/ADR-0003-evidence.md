# ADR-0003 and DR-006 evidence: durable intake, job queue measurements and Phase 2 estimates

Prepared by Developer 1 for Product Owner review of [ADR-0003](ADR-0003.md) and DR-006. This revision answers PO-024 (P2-01 cleanup scope, P2-03 clean rerun with acknowledgment-synchronised recovery, P2-05 restore and resubmission, P2-04 state alignment) on top of PO-023. Synthetic data only. See [PO-025](../quality/ACCEPTANCE_REGISTER.md#po-025--phase-2-preparation-accepted) for the architecture decision and package scope. DR-002 still governs real data. All capacity figures are provisional until DR-001 fixes the reference host and workload.

## 1. Durable intake contract (P2-02)

The first draft acknowledged a job but kept only a digest, so a worker restarted after acknowledgment had nothing to parse. Two designs close that gap.

| | A. Bounded synchronous normalization | B. Durable pending payload (recommended) |
|---|---|---|
| What commits before the `201` | Intake row, provenance and normalized rows, in one transaction | Intake row, provenance, a job row and the submitted bytes as a **pending payload**, in one transaction |
| Worker | None. Parsing happens inside the request under size, expansion and time caps and a concurrency bound | A leased worker parses the payload. In **one** transaction it writes the normalized rows, deletes the payload and completes the job |
| Restart after acknowledgment | Nothing outstanding | The job is reclaimed (lease) or redelivered, the payload is still there, and the effect applies once (primary key on intake id) |
| Bytes deleted | Never stored | When the effect commits. After a hard cap (proposed 24 h), the payload is deleted and the intake is marked `expired_unprocessed`, with an audit event |
| Backups | Normalized data only | `pending_payload` data is excluded from backups (`pg_dump --exclude-table-data`). After a restore, intakes whose payload is missing become `needs_resubmission` and are never half-applied (section 1.1) |
| Costs | Request time grows with report size; large archives are bounded by request limits; needs its own concurrency limit (see the Argon2 lesson in WP-003) | One more table and sweeper; raw bytes exist on the live database disk for minutes, at most the cap |

**Recommendation: B.**

- **Why:** reports can arrive as large archives whose parsing should not hold a request, and ADR-0003 expects processing to outlive the request.
- **Pending raw bytes:** the supported logical dump excludes pending payload data. The live database files and WAL can still contain raw bytes, including after a row is deleted. Section 1.1 describes this exposure and the DR-002 decision.
- **Escalation for DR-002:** keeping submitted bytes on the live database for up to the cap is still a real-data handling choice. It goes to the Product Owner for DR-002 before any real data. Until then, synthetic data only.

**Demonstrated (P2-03).** Every benchmark run kills worker `w0` on the first job whose client acknowledgment has already been recorded (intake committed and, for RabbitMQ, the publish confirmed), before its payload is parsed. All 12 runs from the clean commit then passed every check:

- the acknowledgment of the crashed job was recorded before the crash;
- the crashed job was completed by another worker on attempt or delivery 2, with exactly one effect, its payload deleted, its intake `applied` and (PostgreSQL) its job `done`;
- (RabbitMQ) the queue was empty after the drain;
- every unique report produced exactly one analytics row and every intake ended `applied`;
- the analytics message total matched the fixture sum exactly;
- no pending payload remained;
- duplicates created no work;
- no producer or worker error occurred.

The `recovery` and `checks` objects in each [result file](../../prototypes/adr-0003-queue/results/2026-12-11-po024/) hold these details.

### 1.1 Restore and resubmission (P2-05)

**Intake states.** `pending` (bytes stored, job queued or running) → `applied` when the effect commits. Two more transitions exist, and nothing else may change the state:

| Transition | Who | How |
|---|---|---|
| `pending` → `needs_resubmission` | Operator, as a step of the restore runbook | After a restore, every `pending` intake without a payload is marked and its job is parked (`parked` is never claimed). Runs as the migrator role, like `recover-admin`; recorded in the audit log |
| `needs_resubmission` → `pending` | The tenant, by submitting identical bytes | The normal submit route with the normal `report:submit` capability in that tenant. The dedup key `(tenant_id, sha256(bytes))` means only the same tenant and the same bytes can match. No admin path and no new capability |
| `pending` → `expired_unprocessed` | Payload cap sweeper | After 24 h unprocessed; payload deleted, audit event |

**Race with concurrent duplicates.** A submission that hits an existing key takes the intake row with `SELECT … FOR UPDATE`. Only a holder that sees `needs_resubmission` stores the bytes, sets `pending`, requeues the job and writes a `requeue_events` row, in one transaction. Every other concurrent or later submission then sees `pending` or `applied` and gets the duplicate response, with the current state. A different tenant submitting the same bytes creates its own intake.

**Demonstrated** (`run.sh` restore step, 3 repeats, synthetic): 400 unique reports submitted, 200 applied, then `pg_dump -n <run schema> --exclude-table-data=<schema>.pending_payload` and `pg_restore` into a fresh run-owned database. On the restored copy the 200 pending intakes were parked; 4 workers ran while 8 clients, released together on a barrier, resubmitted all 400 reports in the same order (3,200 submissions), plus one submission of a parked report's bytes by another tenant. All 3 repeats passed all 14 checks ([results](../../prototypes/adr-0003-queue/results/2026-12-11-po024/)):

- the backup's table of contents had no `pending_payload` data and the restored copy held 0 payload rows; every restored `applied` intake kept its effect;
- all 200 pending intakes were parked, and no worker claimed a parked job before resubmission;
- of 3,200 same-tenant resubmissions, exactly 200 returned `requeued`, one per parked intake, and 3,000 returned `duplicate`; every parked intake has exactly one `requeue_events` row and exactly one analytics effect;
- the other tenant's submission created its own intake and effect and did not requeue the restored one;
- totals were exact, no payload remained, every intake ended `applied` and every job `done`.

**Where pending bytes may exist.** Only in the live `pending_payload` table and the database's own files and WAL, from intake until the effect commits or the cap expires. The supported backup is the WP-006 logical `pg_dump` ([runbook](../operations/BACKUP_RESTORE.md)), which WP-008 changes to exclude `pending_payload` data; the restore runbook gains the parking step. Physical backups, WAL archiving or point-in-time recovery and volume snapshots cannot exclude a table and would carry pending bytes. They are not supported for AEGIS, and adding one would need a new DR-002 decision. Deleted payload rows remain in table and WAL files until vacuum and segment recycling; that is the same exposure as any deleted row and ends with them.

**Needed for real data (DR-002).** Whether submitted bytes may sit on the live database for up to 24 h, never in backups, with resubmission as the recovery path after a restore. Undecided: no raw retention, synthetic data only.

**Identity, provenance and admission (unchanged from the first draft, now on top of B)**

- **Submission key:** `(tenant_id, sha256(raw bytes as received))`, unique. A repeat submission returns the existing intake and its state.
- **Report identity:** `(tenant_id, reporting org, report_id, date range)`, taken from the parsed content. The same identity with different bytes is quarantined as a conflict and never merged (SC-03).
- **Provenance:** route, authenticated account, receipt time, sizes and claimed org. The claimed identity is never used for authorization.
- **Admission:** a report reaches analytics only for a domain verified in that tenant (AC-06). Failure reports are refused until DR-002 allows them.

## 2. Queue measurements (P2-01 and P2-03)

**Isolation (P2-01).** [`run.sh`](../../prototypes/adr-0003-queue/run.sh) provisions its own disposable containers. On every exit, including SIGINT and SIGTERM, it removes only the containers carrying its run label together with their anonymous data volumes (`docker rm -f -v`), verifies that none remain, records the result in `cleanup.txt` and exits non-zero if cleanup failed. [`cleanup-check.sh`](../../prototypes/adr-0003-queue/cleanup-check.sh) passed 16/16 ([log](../../prototypes/adr-0003-queue/results/2026-12-11-po024/cleanup-check.txt)): against an unrelated running container with a named and an anonymous volume, the full container and volume sets were unchanged after a completed run, after a run interrupted by SIGTERM (exit 143) and after a run with an injected cleanup failure (exit 4). `bench.py` refuses unsafe targets before setup and works only in a new `bench_<run id>` schema and `bench.<run id>` queue, dropping only those. The self-check passed 7/7:

- an unrelated table and an unrelated `reports` queue survived;
- no bench schema or queue was left behind;
- a non-loopback target was refused (exit 3);
- a database with an AEGIS schema was refused (exit 3);
- a refused run created nothing.

[Self-check](../../prototypes/adr-0003-queue/results/2026-12-11-po024/self-check.txt)

**Environment** ([file](../../prototypes/adr-0003-queue/results/2026-12-11-po024/environment.txt)), measured from clean commit `e8baf15` (`dirty: no`; the full revision is in that file and in every result file):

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
| 2,000 unique, 20 ms each, 4 workers | PostgreSQL | 684–728 | 622–662 | 73–74 | 111–114 | 16.5–17.3 | 13.7–14.0 | 1.6–1.8 → 3.4–3.7 |
| | RabbitMQ | 566–663 | 514–603 | 72–77 | 108–112 | 17.3–20.4 | 13.8–13.9 | 1.5–2.5 → 3.5–4.4 |
| 20,000 unique, 2 ms each, 8 workers | PostgreSQL | 369–438 | 335–399 | 186–213 | 264–293 | 27.1–33.7 | 22.4–30.4 | 1.4–1.8 → 8.0–10.2 |
| | RabbitMQ | 382–408 | 347–371 | 211–223 | 282–290 | 29.1–30.8 | 20.5–24.0 | 1.6–2.2 → 9.4–10.0 |

**Reading the results**

- **Normal workload:** at a 20 ms parse cost the variants cannot be told apart. Both are worker-bound (about 115 effects/s from 3 surviving workers is close to the 150/s ideal) and acknowledge in about 18 ms at p95.
- **Burst:** in the 20,000 burst, both complete about 265–295 effects/s, below the unique arrival rate of about 335–400/s, so a backlog forms in either case. Now that both variants write payloads and effects to PostgreSQL, the broker no longer drains clearly faster. The first draft's gap does not hold once the effect and payload writes are included. RabbitMQ shows a slightly lower and tighter end-to-end p95, and PostgreSQL shows more run-to-run spread. The PO-023 run (`results/2026-12-11-rerun/`) showed the same picture at somewhat higher rates on the same sandbox.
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
| `GET /tenants/{t}/reports?state&cursor&limit` | Upload and processing states | States as in section 1.1: `pending` (shown as *processing*), `applied`, `quarantined` (reason), `unverified_domain`, `rejected` (code), `expired_unprocessed`, `needs_resubmission` (shown with "upload the same file again") |
| `GET /tenants/{t}/reports/{id}` | One intake with provenance and outcome | No raw bytes are ever served |
| `GET /tenants/{t}/analytics/summary?domain_id&from&to` | Totals: messages, SPF/DKIM aligned pass or fail, disposition | `domain_id` must be verified in `t`; range at most 366 days; UTC day boundaries |
| `GET /tenants/{t}/analytics/sources?domain_id&from&to&cursor` | Drill-down by source IP and org | Stable order with a cursor, as for domain lists |
| `GET /tenants/{t}/analytics/sources/{source}/records?...` | Normalized evidence rows | Each row links back to its report |

A submission that matches an existing intake is not a state: the submit response returns that intake with `outcome: duplicate` (or `requeued` when it moved `needs_resubmission` back to `pending`) and its current state.

New capability: `analytics:read` for viewer, tenant_admin and above. Resubmission uses the existing submit capability; there is no separate requeue route.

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
| Backup exclusion of pending payloads, restore parking step, `needs_resubmission` resubmission path, retention job and audit, rehearsal | WP-008 / AC-09 | 3–4 |
| Analytics and report-state API (section 3) with tenant isolation tests | WP-009 | 3–4 |
| Analytics and upload-state UI, accessible states, browser tests | WP-009 | 4–6 |
| AC-06 to AC-09 evidence, CI wiring, operator docs | both | 2–3 |
| **Total** | | **26–37** |

A broker would add about 4–6 days for the outbox relay, Compose service, backup scope and runbook. The WP-009 slices depend on WP-008's state and model contract and start after its review.

## 5. Decisions requested

- **ADR-0003:** accept intake design B (section 1) and the restore and resubmission transitions (section 1.1) as the WP-008 basis.
- **DR-006:** a leased PostgreSQL job table, with the revisit triggers in section 2.
- **DR-002 (human owner, via the Product Owner):** whether submitted report bytes may sit on the live database until processed, for up to 24 h and never in backups, once real data is allowed. Until then, synthetic data only.
- **DR-001:** the reference host and workload, so that capacity thresholds can be set from these measurements.
