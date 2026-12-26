<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-035: Background jobs on PostgreSQL only (v0.1)

| Field | Value |
|---|---|
| Status | Accepted under DEC-090 (PO-032, 2026-12-26). Decision owner: Patrick Zander, recorded as DEC-090 on 2026-12-26 ("PostgreSQL only") |
| Work package | WP-008 (health, worker and job foundation), WP-015 (durable jobs model) |
| Evidence | [WP-008 worker evidence](../architecture/wp-008-evidence/worker/README.md), [WP-015 model](../architecture/WP-015-durable-jobs-design.md) at 670340c, runner at `backend/jobs/` with tests in `backend/jobs_tests/` |

## Context

The vision baseline named Celery and Valkey for background jobs. Before adopting them, the
WP-008 worker evidence measured both options on disposable containers. Celery with Kombu's Redis
transport needs `acks_late`, a tuned restore sweep and a producer-side bound to be safe, and it
adds a broker service and six or more packages. A PostgreSQL job table with leases reached the
same redelivery behaviour at a comparable scale and adds no service.

## Decision

1. AEGIS runs background jobs with its own runner on PostgreSQL 18 (ADR-005). Celery, Kombu and
   Valkey are not product dependencies for v0.1.
2. The job row is the record. A broker, if one is ever added, is only a wake-up signal and never
   the source of truth (WP-015 section 1).
3. The runner follows the reviewed WP-015 model: bounded admission that counts every unfinished
   job, one claim per free slot under a global concurrency limit, leases with fencing tokens,
   renewal as the stop check, fenced commit with one result per job, bounded retries with backoff,
   a failed state, cancellation by the ADR-014 table, and a reconciler for expired leases.
4. One active scheduler, chosen by a database session lock. Schedules enqueue only the latest due
   slot, keyed by schedule and slot, so two schedulers and missed ticks cannot duplicate or flood.
5. Handlers must tolerate a repeated start. A job is at-least-once: a worker that loses its lease
   can run the work before its completion is refused, and the same job then runs again on another
   worker. The runner guarantees one committed result per job, not one execution. Side effects
   therefore need an idempotency key derived from the job id and the step, or an outbox owned by
   the handler.
6. Health is exported as bounded gauges: job counts by fixed state, the age of the oldest due job,
   and expired leases. No job id, kind, payload or error text is exported (`backend/telemetry`).
7. The worker runs the reconciler on an interval inside its own loop, so an expired lease is returned
   without a manual call. The worker reopens its database connection after a lost connection.
8. Errors are stored as closed codes only: `retryable`, `permanent`, `unknown-kind` or
   `lease-expired`. Handler text, including exception messages, is never stored, so no NUL byte or
   secret reaches the database. A cancelling job that fails ends `cancelled` and is not requeued. A
   succeeded job is never overwritten by a late worker.
9. Finished jobs and their results are removed by `purge_finished` after a retention window. The
   window must be longer than any dedup window a caller relies on, because a purged succeeded job
   frees its dedup key. Purge runs in batches and is tested in `jobs_tests/test_store.py`.
10. Admission is serialised by a transaction-scoped advisory lock taken before the bound check and
   the dedup recheck. Concurrent same-key enqueues resolve to one job. The lock is held until the
   caller commits, so a caller should enqueue as its last write; the measured wait is in
   `jobs_tests/test_admission_lock.py`.

## Measured basis

From [the worker evidence](../architecture/wp-008-evidence/worker/README.md), both platforms:

- A killed worker's job is redelivered after 18 s at a 10 s lease. Celery needs tuning to reach
  23 s and takes about 108 s with its default sweep.
- A database outage with a job in flight gives two side-effect starts and one committed result,
  which is the repeated-start case in rule 5.
- Two competing runners commit each of 300 jobs exactly once. The queue bound holds at 1,000 under
  concurrent admission.
- Throughput on CI is 117 to 130 jobs per second for the PostgreSQL runner against 608 to 865 for
  Celery. The owner's decision records that v0.1 has no throughput requirement above the measured
  117 jobs per second. The runner polls for claims with one claim per free slot; batching and
  notifications are not added for speed alone.
- Idle polling load, one idle runner on PostgreSQL 18 for 30 s per setting, transactions per
  second from `pg_stat_database`: 19.3 at a 0.05 s poll, 4.9 at 0.2 s, 1.1 at 1.0 s. The default
  is 0.2 s: about 5 transactions per second when idle, and at most 0.2 s of added start latency.
  The probe ran on amd64 only; the CI job runs the same tests on both platforms.

## Consequences

- Positive: no new service, package or licence; transactional enqueue with the business change;
  the same durability semantics as the rest of the data.
- Negative: AEGIS owns the runner's correctness and its tests; the database carries the queue load;
  at-least-once execution requires idempotent handlers.
- Not decided here: the production values of the WP-015 constants (decision J-2), per-target start
  rates, the job API, and the database roles each operation runs as (the runner's tests run as the
  database owner; role separation is a separate step).

## Review

For the PO: accept or reject this ADR, and allocate the decision-log entry if it differs from
DEC-090.
