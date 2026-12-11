# WP-008 acceptance evidence (WP-008-04)

WP-008 covers aggregate report intake, bounded parsing, the leased worker and recovery. It is on `main` at `6d21fc1` (#25, #26, #29, #30). Scope is synthetic data only: DR-002 still governs real reports, retention and raw-byte handling. Product Owner reviews: [PO-026 to PO-028](ACCEPTANCE_REGISTER.md#po-028--wp-008-admission-denial-audit-and-worker-review).

## Pass/fail per criterion

[wp008-traceability.json](wp008-traceability.json) maps AC-06, AC-07, the WP-008 part of AC-09 and report tenant isolation to 57 backend tests (`file::function`) and CI jobs. CI runs on every PR and every push to main. The backend job renders the table into its job summary with `scripts/phase1_evidence.py --map docs/quality/wp008-traceability.json --strict`. A criterion is PASS only when every mapped test ran and passed. A skipped PostgreSQL test counts as INCOMPLETE and fails the step. `backend/tests/unit/test_traceability.py` fails when a mapped test is renamed or removed.

Local run at `6d21fc1` (PostgreSQL 16, 332 backend tests passed):

| Criterion | Verdict | Tests | CI jobs on the same revision |
| --- | --- | --- | --- |
| AC-06 (WP-008 API slice) Current and legacy fixtures by API with provenance and exact counts; unverified domains and failure reports never reach analytics | **PASS** | 11 | backup and isolated restore rehearsal |
| AC-07 Oversize, unsafe XML, malformed archives, identity conflicts and interrupted processing rejected or isolated; concurrent duplicates give one result per tenant; retries never double-count | **PASS** | 28 | – |
| AC-09 (WP-008) Pending bytes bounded with audit, excluded from backups, parked on restore before serving, identical resubmission applies once | **PASS** | 7 | backup and isolated restore rehearsal |
| WP-008 isolation: forced RLS, foreign ids 404, capability, CSRF and database-role boundaries | **PASS** | 11 | compose smoke |

To reproduce:

```bash
cd backend
AEGIS_TEST_PG_ADMIN_URL=postgresql://postgres@127.0.0.1:5432/postgres AEGIS_TEST_REQUIRE_PG=1 \
  uv run pytest --junitxml=junit.xml
python3 ../scripts/phase1_evidence.py --junit junit.xml \
  --map ../docs/quality/wp008-traceability.json --revision "$(git rev-parse HEAD)" --strict
```

### What each criterion covers

- **AC-06:**
  - The RFC 9990 fixture gives 3 records and 130 messages; the RFC 7489 fixture gives 2 records and 42 messages. Counts are identical across raw, gzip and zip.
  - Provenance is committed before the `201`: tenant, submitter, receipt time, size, SHA-256 and media type.
  - The policy domain must be a verified domain of the submitting tenant. An unverified or pending domain ends `unverified_domain` with no analytics rows.
  - Failure reports are refused at intake (422) in every wrapper. If one gets past screening, it is still quarantined.
  - The restore rehearsal submits a report through a running stack's API and the worker applies it.
- **AC-07:**
  - Size limits on the body, the expansion and records. DTDs and entities are rejected. Depth and element caps. Gzip and zip bombs, including a zip that lies about its size. Malformed, nested and encrypted archives. Values beyond storage bounds.
  - Only valid aggregate reports are stored. There are 24 cross-wrapper cases.
  - A different file with the same report identity is quarantined.
  - Concurrent identical submissions create one intake, and each tenant counts its own copy.
  - Worker failure paths are covered: a dead worker's lease is reclaimed and fenced, a lease that expires mid-processing is not stolen, four concurrent workers apply 24 reports exactly once, a transient failure is retried with backoff, and retry exhaustion and input that crashes workers are both quarantined.
- **AC-09 (WP-008):**
  - The pending cap expires bytes with a `report.expired` audit event.
  - Expiry makes progress past locked rows and across several batches, and runs during long processing (measured 1.0 s at a 1 s interval).
  - Restore parking applies identical resubmissions exactly once, including under concurrency.
  - Pending bounds apply per tenant.
  - The restore rehearsal (71 checks) proves three more points. The backup had 1 pending payload, and the restored database has none and does not contain its content. `restore.sh` parks that report before the API starts. Resubmission gives `requeued` and then `duplicate`, and the report is applied once.
- **Isolation:**
  - All report and analytics tables keep FORCE RLS.
  - Foreign tenants and report ids return 404.
  - Viewers can read but not submit, and a denial is audited.
  - Origin and CSRF checks apply to submission.
  - Access is rechecked before storing, including a role downgrade on a pool of one connection.
  - Intake routes are absent unless enabled.
  - The API role cannot execute the worker functions. The worker role claims across tenants but cannot read accounts, sessions, memberships or tenants.
  - Compose smoke checks the deployed privileges and that the API container has no worker secret.

### Gaps (not claimed here)

| Gap | Where it is handled |
| --- | --- |
| AC-06 manual (UI) upload route | WP-009 upload UI |
| AC-08 analytics, drill-down, accessible states | WP-009, on the [consumer contract](../api/WP009_CONSUMER_CONTRACT.md) |
| AC-09 retention run for normalized analytics data, reapplied after restore | Needs a retention policy (DR-002); no normalized-data retention exists yet |
| Real-data intake, raw-byte exposure on live database files and WAL | DR-002. Production refuses `AEGIS_REPORT_INTAKE_ENABLED=true` |
| Capacity of the worker and intake on the reference host | DR-001 / AC-10 |

## Operator instructions

Report intake stays off unless explicitly enabled, and production refuses it. Use it only in development or test with synthetic reports.

1. **New install:** `scripts/generate-dev-secrets.sh` creates `secrets/aegis_db_worker_password` with the other passwords. initdb creates `aegis_worker`.
2. **Enable intake** (development and test only): set `AEGIS_ENVIRONMENT=development` and `AEGIS_REPORT_INTAKE_ENABLED=true`, then `docker compose up -d`. The submit and read routes appear ([REPORTS.md](../api/REPORTS.md)).
3. **Start the worker:** `docker compose --profile reports up -d worker`. One-off drain: `docker compose run --rm -T --no-deps worker python -m app.reports.worker --once`. The worker refuses to start while intake is disabled.
4. **Monitor:** alert on log event `report_pending_overdue` (WARNING; fields `overdue`, `oldest_overdue_seconds`). `report_processing_failed` gives the exception class only. Report states are visible through `GET /tenants/{t}/reports?state=…`.
5. **Back up:** `scripts/backup.sh`, unchanged. It never contains pending report bytes.
6. **Restore:** `scripts/restore.sh` parks pending reports before the API starts and prints `parked_reports=<n>`. Tell each affected tenant to upload the same file again ([BACKUP_RESTORE.md](../operations/BACKUP_RESTORE.md)).
7. **Disable intake:** unset `AEGIS_REPORT_INTAKE_ENABLED` and stop the worker. Stored reports stay readable in the database. Pending bytes are deleted by the cap only while a worker runs, so drain or let the cap expire them before stopping it.

Settings and defaults: [REPORTS.md "Worker"](../api/REPORTS.md#worker-wp-008-03) and [RUNTIME.md "Database roles"](../operations/RUNTIME.md#database-roles).

## Upgrade and rollback

Verified on 2026-12-11 in a sandbox Compose project (`aegis-upg`). The volume was initialized by the pre-WP-008 commit `cc986cc` and migrated to 0005, then upgraded with the current image:

| Step | Command | Observed |
| --- | --- | --- |
| 0. Back up | `scripts/backup.sh` | Required before every upgrade |
| 1. Upgrade without the worker role | `docker compose run --rm migrate` | Refused: `database role "aegis_worker" does not exist: provision the report worker role first (scripts/provision-worker-role.sh, …)`. The revision stays 0005: the upgrade is one transaction |
| 2. Add the role | `AEGIS_COMPOSE_PROJECT=<project> scripts/provision-worker-role.sh` | Creates the secret if missing and recreates `postgres` with it (the volume is kept). `aegis_worker` is provisioned. A second run is a no-op apart from resetting the password |
| 3. Upgrade | `docker compose build && docker compose up -d` (or `run --rm migrate`) | 0005 → 0006 → 0007 → 0008. `has_function_privilege` on `report_job_claim`: runtime false, worker true |
| Rollback (development only) | `docker compose run --rm migrate alembic downgrade 0005`, then deploy the previous image | 0008 → 0005. All report and analytics tables, policies and worker grants are dropped. **Report data is lost.** Re-upgrading works (also covered by `test_downgrade_and_reupgrade`) |
| Rollback (any data worth keeping) | Restore the pre-upgrade backup into a new project ([BACKUP_RESTORE.md](../operations/BACKUP_RESTORE.md)) | The supported path: restores forward only |

The `aegis_worker` role stays in the cluster after a downgrade. Its database login and CONNECT grant remain. Revision 0005 lacks worker application-schema and report privileges.

## Fixtures and consumer contract for WP-009

- Fixed fixtures with exact per-fixture, combined and per-source expectations: [WP009_CONSUMER_CONTRACT.md §5](../api/WP009_CONSUMER_CONTRACT.md#5-fixed-fixtures-and-exact-expectations), using the files in [`backend/tests/fixtures/reports/`](../../backend/tests/fixtures/reports/README.md).
- Consumer contract (states, normalized model, invariants, time semantics, analytics routes): [WP009_CONSUMER_CONTRACT.md](../api/WP009_CONSUMER_CONTRACT.md). PO-030 approves this contract for synthetic WP-009 development.
