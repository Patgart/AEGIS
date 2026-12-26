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
| `deploy/bundle/compose.yaml` | WP-002/WP-004 | One new service `aegis-worker` (section 3) |
| `backend/src/aegis/release_manifest.json` | WP-002 | Lists migration `N` and the worker image |
| `deploy/bundle/aegisctl` | WP-002 | Stop, quiescence check and the restore path (sections 3 and 4) |
| image build (`deploy/image/`) and `.github/workflows/ci.yml` | WP-002 | The `jobs` package in the image; the runner's CI jobs |
| WP-006 action list | WP-006 | Audit names of section 5, with the outcome column for refusals |

Migration order: (1) WP-006 migration and action list; (2) migration `N`, which creates `jobs`,
`job_results`, `job_schedules` and their indexes and checks, as in `schema.sql` (a versioned
step, not `IF NOT EXISTS`); (3) the worker image; (4) producers switch to in-transaction enqueue;
(5) `aegis-worker` starts after the first producer ships.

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
| Health counts | `aegis_app` | read inside the product; no telemetry role (PO-044) |

## 3. Worker and scheduler in Compose, shutdown and maintenance

- One service `aegis-worker` runs the worker and the scheduler (PO-044; no separate scheduler in
  v0.1). Command `python -m jobs.run`, reading `AEGIS_JOBS_DSN` for `aegis_app`. Non-root user, no
  published port, internal database network only, memory and CPU limits set at integration.
- Healthcheck: the health file is written on every pass and at every checkpoint (`--health-file`),
  so a long job keeps it fresh; a file older than a limit set at integration means a stuck loop.
  Process tests in `jobs_tests/test_process.py` cover the stop, grace and kill behaviour.
- Several replicas are allowed: the scheduler's session advisory lock lets only one enqueue, so a
  restart never duplicates a schedule slot.
- Stop: SIGTERM ends the loop after the job in hand finishes or stops at its checkpoint. A grace
  period (`--grace`, default 30 s) bounds the wait; a loop still running then exits with status 2.
- Stop for maintenance: `aegisctl` sends a stop to `aegis-worker` and waits for it to exit (the
  loop finishes or stops at its next checkpoint). Quiescence is proved when both services are
  exited and `SELECT count(*) FROM jobs WHERE status = 'running' AND lease_until > now()` is zero
  (this is the proof WP-009 needs). If a service is still running after the grace period it is
  killed; its job then returns through the reconciler.

### 3a. Start-up check and start path (PO-059)

- `aegis-worker` starts only through the Django management command `serve_worker` (draft:
  `docs/architecture/wp-008-drafts/serve_worker.py`), beside `serve_check`. The command runs
  `aegis.ops.readiness.not_ready_reasons` in configured Django before any job is claimed: an open
  update, a pending migration, a migration mismatch, or a database that is down each refuse the
  start with the reason, and the process exits with status 1.
- The database address comes from the product settings and the password from
  `/run/secrets/db_app_password`. The draft passes the DSN to the loop through the environment; at
  integration it should call the loop directly, so the password does not sit in the environment.
- Integration tests, in configured Django (not in the isolated `jobs` package): an open update
  refuses, a pending migration refuses, a stopped database refuses, and a clean state starts and
  processes a queued job.

### 3b. Stop and start around maintenance (PO-059)

- Before an update, a restore or a recovery, `aegisctl` stops `aegis-worker` (SIGTERM, then the grace
  period) and waits for exit. It then checks quiescence: no `running` row has a live lease. Only
  then does it continue.
- The open update marker keeps the worker down if `aegisctl` is interrupted. The restart policy
  (`restart: unless-stopped`) brings the worker back, but the start-up check refuses while the update
  is open, so the worker idles in a restart loop and claims no job, until the update closes or
  `aegisctl recover` resolves the marker.
- When the update, restore or recovery completes, `aegisctl` starts `aegis-worker` again, after the
  check passes. Rows left `running` by a worker killed in maintenance are returned by the new
  worker's reconciler once their leases end (section 4).
- If `aegisctl` is interrupted before it stops the worker, no marker is open yet and the worker keeps
  running. The update journal then decides the next step, as for the web service.

## 4. Upgrade and restore through aegisctl

- Upgrade uses the existing `aegisctl` update path, which is serialized and writes a journal before
  each step (`deploy/bundle/aegisctl`). Queued jobs survive an upgrade because they are rows.
  Running rows keep their leases; the old leases expire and the new worker's reconciler returns
  them once.
- Restore from a dump: after a restore, `running` rows still carry their old `lease_until`. The
  reconciler returns each one once (`reconcile` moves it to `queued` with `lease-expired`, or
  `failed` at the attempt limit). Proven in `jobs_tests/test_restore.py`: a dump with a live lease
  and a finished job is restored after the lease ends; the reconciler returns the old lease once,
  the old token is refused, and `job_results` holds one row per job.
- If a restore is refused or a run is stopped mid-update, `aegisctl recover` is the existing path;
  the runner adds no separate recovery.
- Rollback to a release without the runner: the tables stay, the rows wait, and the operator
  records the queued count before rollback. No table is dropped.

## 5. Purge, audit and retention

- Job rows are the queue, not the audit record. Audit names follow the single WP-006 list, with the
  outcome column for refusals (PO-039): cancellation requests and schedule changes. Each carries the
  actor, time, job or schedule id and the closed outcome; no payload and no result body.
- `purge_finished` runs from a maintenance task under `aegis_app`, in batches of 500, removing
  finished jobs and their results older than the retention window. Retention default: 30 days,
  accepted by PO-044 (longer than any dedup window a caller relies on, ADR-035 rule 9). Audit events
  are kept by the WP-006 retention, not by the runner.

## 6. Health and telemetry

- Gauges from `store.snapshot` through `backend/telemetry/jobs_health.py`: counts for the six fixed
  states, the oldest due age and the expired leases. No job id, kind, payload or error text is
  exported (ADR-035 rule 6). Handler failures log class and job id only (F-151); an unexpected
  failure in the loop is logged by class and never ends it silently (F-161).
- Counts are read as `aegis_app` inside the product. No telemetry role is added (PO-044).

## Not in this plan

- Per-target start rates (J7), the production values of the constants (J-2), adaptive scheduling
  (WP-015), and the job API handlers themselves.
