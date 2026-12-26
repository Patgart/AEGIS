# WP-008 runner integration plan (worker, scheduler, telemetry)

Status: draft plan, documents only (PO-033, revised for PO-043). It changes no settings, Compose
file, migration, `backend/src/aegis/`, `backend/contracts/` or `deploy/` file. It applies only
after WP-004 is integrated and the PO assigns the integration. Decisions: DEC-090 (PostgreSQL-only
runner, ADR-035 accepted). The WP-006 migration and action list land first; this plan assumes
them and names where its own migration follows.

## 1. Shared files, owners and migration order

| File or object | Owner | Change by this plan |
|---|---|---|
| `backend/jobs/schema.sql` | WP-008 | Becomes product migration `N` (number set at integration, after WP-006) |
| `backend/jobs/*.py` | WP-008 | Imported by the product as a package, no other change |
| `deploy/bundle/compose.yaml` | WP-002/WP-004 | One new service `aegis-worker` (see section 3) |
| release manifest (`deploy/release/`) | WP-002 | Lists the migration `N` and the worker image |
| WP-006 action list | WP-006 | Adds the audit event names in section 5 |

Migration order: (1) WP-006 migration and action list; (2) migration `N`, which creates `jobs`,
`job_results`, `job_schedules` and their indexes and checks, as in `schema.sql` (a versioned
step, not `IF NOT EXISTS`); (3) the worker image; (4) producers switch to in-transaction enqueue;
(5) the scheduler starts after the first producer ships.

## 2. Database roles per operation

The application role is `aegis_app` and the migration role is `aegis_migrator`, as set in
ADR-005 and `backend/src/aegis/settings.py`. There is no role `aegis`. The runner's own tests run
as the database owner, so each row below is to be verified by a test that connects as the named
role (a `SET LOCAL ROLE` check in the style of `role_check.py`).

| Operation | Role | Rights to verify |
|---|---|---|
| Apply migration `N` | `aegis_migrator` | create tables, indexes, checks |
| Enqueue inside a business transaction | `aegis_app` | insert `jobs`; select for dedup |
| Claim, renew, commit, fail, finish_cancelled, reconcile | `aegis_app` (worker) | update `jobs`; insert `job_results`; advisory locks |
| Scheduler tick | `aegis_app` (scheduler) | select and update `job_schedules`; enqueue |
| `purge_finished` | `aegis_app` (maintenance task) | delete `jobs` and `job_results` |
| Job API read (`jobs.view`) | `aegis_app` | select without payload or result body |
| Job API cancel (`jobs.cancel`) | `aegis_app` | update through the ADR-014 transitions only |
| Health telemetry | no role yet | a read-only role must be created in migration `N`; until then telemetry does not read `jobs` |

## 3. Worker and scheduler in Compose, shutdown and maintenance

- Service `aegis-worker`: same image as the web service's release, command `python -m jobs.run
  worker`, user non-root, no published port, network: the internal database network only, memory
  and CPU limits set at integration, healthcheck: the process has completed a loop within the last
  N seconds (a file touched by the loop).
- The scheduler runs as its own service `aegis-scheduler` with one replica. The session advisory
  lock makes a second replica stand by, so a restart never duplicates.
- Stop for maintenance: `aegisctl` sends a stop to both services and waits for them to exit (the
  loop finishes or stops at its next checkpoint). Quiescence is proved when both services are
  exited and `SELECT count(*) FROM jobs WHERE status = 'running' AND lease_until > now()` is zero
  (this is the proof WP-009 needs). If a service is still running after the grace period it is
  killed; its job then returns through the reconciler.

## 4. Upgrade and restore through aegisctl

- Upgrade uses the existing `aegisctl` update path, which is serialized and writes a journal before
  each step (`deploy/bundle/aegisctl`). Queued jobs survive an upgrade because they are rows.
  Running rows keep their leases; the old leases expire and the new worker's reconciler returns
  them once.
- Restore from a dump: after a restore, `running` rows still carry their old `lease_until`. The
  reconciler returns each one once (`reconcile` moves it to `queued` with `lease-expired`, or
  `failed` at the attempt limit). The test to prove, to be added at integration: restore a dump
  with running rows, start a worker, and assert that each job is claimed once more and that
  `job_results` holds at most one row per job, with no result written twice.
- If a restore is refused or a run is stopped mid-update, `aegisctl recover` is the existing path;
  the runner adds no separate recovery.
- Rollback to a release without the runner: the tables stay, the rows wait, and the operator
  records the queued count before rollback. No table is dropped.

## 5. Purge, audit and retention

- Job rows are the queue, not the audit record. Audit events are proposed through the WP-006
  action list: `job.cancel_requested`, `job.cancelled`, `schedule.created`, `schedule.changed`,
  `schedule.disabled`. Each carries the actor, time, job or schedule id and the closed outcome; no
  payload and no result body.
- `purge_finished` runs from a maintenance task under `aegis_app`, in batches of 500, removing
  finished jobs and their results older than the retention window. Proposed default: 30 days
  (longer than any dedup window a caller relies on, ADR-035 rule 9). The default is confirmed at
  integration; the audit events are kept beyond the job rows by the WP-006 retention, not by the
  runner.

## 6. Health and telemetry

- Gauges from `store.snapshot` through `backend/telemetry/jobs_health.py`: counts for the six fixed
  states, the oldest due age and the expired leases. No job id, kind, payload or error text is
  exported (ADR-035 rule 6). Handler failures log class and job id only (F-151); an unexpected
  failure in the loop is logged by class and never ends it silently (F-161).
- Telemetry reads through the read-only role of migration `N` (section 2), not through `aegis_app`.

## Not in this plan

- Per-target start rates (J7), the production values of the constants (J-2), adaptive scheduling
  (WP-015), and the job API handlers themselves.
