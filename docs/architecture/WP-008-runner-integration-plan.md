# WP-008 runner integration plan (worker, scheduler, telemetry)

Status: draft plan, documents only (PO-033). It does not wire the runner into the product, change
settings, Compose, migrations, `backend/src/aegis/` or `backend/contracts/`. It applies once WP-004
is integrated and the PO assigns the integration. Decisions: DEC-090 (PostgreSQL-only runner,
ADR-035 accepted).

## 1. Processes and shutdown

- Worker process: one `Worker` loop per process, created with a connection factory (F-151). It
  claims one job per free slot up to `max_running`, runs the reconciler on `reconcile_every_s`, and
  reopens its connection after a lost connection.
- Scheduler process: one `tick` pass per interval. Only the holder of the session advisory lock
  `SCHEDULER_LOCK` enqueues; the others stand by. A scheduler can run in the worker process or on
  its own, but never more than one active at a time, by the lock.
- Shutdown: a stop event ends the loop after the job in hand finishes or stops at its next
  checkpoint. The supervisor sends a stop signal and waits for a bounded grace period (for example
  30 s, a value to set at integration). A process still running after the grace period is killed.
  A killed worker's job is recovered by the reconciler on another worker after lease expiry
  (proved by `jobs_tests/test_recovery.py`). Handlers must tolerate a repeated start (ADR-035).
- Startup: a worker does nothing before its first connection succeeds; a failing connection is
  retried with a delay, never by a tight loop.

## 2. Database role per operation

The runner tests run as the database owner. The integration must separate roles; the names below
are the product role names (`aegis_migrator` for schema, `aegis` for the application). The exact
grants are a later review item.

| Operation | Role | Rights |
|---|---|---|
| Apply `jobs/schema.sql` | `aegis_migrator` | create tables, indexes, check constraints |
| enqueue (business transaction) | `aegis` | insert into `jobs`, read `jobs` for dedup |
| claim, renew, commit, fail, finish_cancelled | `aegis` (worker) | update `jobs`, insert and delete `job_results` only by the worker path |
| reconcile | `aegis` (worker) | update `jobs` |
| scheduler tick | `aegis` (scheduler) | select and update `job_schedules`, enqueue |
| purge_finished | `aegis` (maintenance job) | delete from `jobs` and `job_results` |
| health snapshot | read-only role for telemetry | select counts on `jobs` only |
| request_cancel | `aegis` through the job API | update `cancel_requested`/status under `jobs.cancel` |

Both advisory lock keys (`CLAIM_LOCK`, `ADMISSION_LOCK`, `SCHEDULER_LOCK`) need `aegis` to call
`pg_advisory_*`. The telemetry role must not write.

## 3. Migration order

1. Migration `N`: create `jobs`, `job_results`, `job_schedules`, the partial unique dedup index and
   the check constraints, as shown in `jobs/schema.sql`. Idempotent `IF NOT EXISTS` is not
   sufficient for a product migration; it must be a reviewed, versioned step.
2. Deploy the new worker and scheduler images, with no producer enqueueing yet.
3. Switch producers to enqueue inside their business transaction.
4. Start the scheduler after the first producer ships, so schedules never enqueue into a schema
   with no worker.

The migration does not touch existing data. It creates empty tables.

## 4. Queued jobs during an upgrade, and return to the previous release

- During an upgrade the old and new workers must not run the same kind in incompatible ways. The
  kind name and payload shape are the compatibility contract; a payload change adds a new kind.
- Queued jobs survive a restart: a job is a row, so a restart changes nothing except running
  leases, which the reconciler returns after expiry.
- Rollback to the previous release: the previous release has no runner. Queued and running rows
  stay in the table and wait until a runner is back. Before rollback, the operator drains: stop
  producers, let the workers finish or stop, and record the count of `queued` jobs. Do not drop the
  tables on rollback; they hold the audit of what ran.
- A job whose kind the release does not know fails with `unknown-kind` (permanent), not silently.

## 5. Who runs purge_finished

- A scheduled maintenance job, `purge_finished(conn, older_than_s=..., batch=500)`, run by the
  `aegis` role from the scheduler, in its own transaction per batch.
- Retention must be longer than the longest dedup window a caller relies on, because a purged
  succeeded job frees its key (ADR-035 rule 9). The retention value is set at integration; the
  plan does not fix it.
- Its counts go to telemetry as a bounded counter with no job content.

## 6. Health states and telemetry

- Gauges from `store.snapshot` through `backend/telemetry/jobs_health.py`: job counts for the six
  fixed states (`queued`, `running`, `cancelling`, `succeeded`, `failed`, `cancelled`), the age of
  the oldest due job, and expired leases.
- No job id, kind, payload or error text is exported (ADR-035 rule 6). Handler failures are logged
  with class and job id only (F-151).
- Alert thresholds (oldest due age, expired leases above zero for longer than one lease) are set at
  integration. Without a worker the oldest due age grows; that is the signal.

## 7. Job API and permissions

- `jobs.view`: read a job's state, kind, attempts and closed `last_error` code. No payload, no
  result body, no error text.
- `jobs.cancel`: request cancellation under ADR-014. Queued jobs are cancelled at once; running
  jobs are cancelling until the next checkpoint. Terminal jobs return a conflict.
- Both permissions come from WP-005 (role and service-account design). The API is not in this
  stream; this plan only names the permissions it will need.

## Not in this plan

- Per-target start rates (J7), the production values of the constants (J-2), adaptive scheduling
  (WP-015). Those stay open.
- Any product wiring, settings, or Compose change.
