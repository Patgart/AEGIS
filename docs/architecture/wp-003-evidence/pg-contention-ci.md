<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-027 PostgreSQL contention evidence

Answers the required verification of [COORD-20261217-PO-002](../../../project/AGENT_COORDINATION.md#coord-20261217-po-002--wp-003-retry-contract-and-isolated-api-foundation) and, for revision 5 (one deadline for all waits), [COORD-20261217-PO-003](../../../project/AGENT_COORDINATION.md#coord-20261217-po-003--wp-003-retry-budget-and-api-dependency-separation). The revision 5 run and its new cases are at the end; the revision 4 run below is kept for history. Design: [ADR-014, "Contention and rollback (F-027)"](../../adr/ADR-014-versioned-rest-api-contract.md#contention-and-rollback-f-027).

## Run

| Item | Value |
|---|---|
| Tested revision | `345c8a6452a6de06fbb48cf5788a5e4b6768ec48915c70d14235b98d74d071ab` |
| CI | [run 49955328410](https://github.com/Patgart/AEGIS/actions/runs/49955328410), job `backend PostgreSQL contention (F-027)` 153976994861 |
| Service image | `docker.io/library/postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` (official, the deployment baseline; `RepoDigests` confirmed in the job) |
| Server | `18.7 (Debian 18.7-1.pgdg13+5)` |
| Client | psycopg 3.3.10 (pure Python, backend lock), runner libpq 19.0, CPython 3.14.10, pytest 9.2.0 |
| Data | Synthetic: principals `alice` and `bob`, two jobs with fixed UUIDs, keys `synthetic-key-000N`; one throwaway schema per test, dropped afterwards |
| Result | **29 passed, 0 skipped, 0 failed** in 7.61 s |

The job sets `AEGIS_TEST_PG_REQUIRED=1`, so a missing database fails the job instead of skipping it. In the ordinary backend job (no database) the module is skipped, by design.

Local cross-check on PostgreSQL 16.15 (Ubuntu package, `initdb` in `/tmp`, trust on loopback): 29 passed in each of five consecutive runs.

## Commands

```sh
cd backend
uv sync --locked
AEGIS_TEST_PG_DSN="host=127.0.0.1 port=5432 user=postgres dbname=postgres" \
AEGIS_TEST_PG_REQUIRED=1 uv run pytest -v -rA -p no:cacheprovider tests/test_pg_contention.py
```

## Method

- One connection and one thread per request. The first request is held open by an event after its transition and before it stores its result and commits.
- Revision 4: a second request was known to be waiting when `pg_stat_activity` showed its backend with `wait_event_type = 'Lock'`. Revision 5 never blocks in the database, so the reference calls a test hook when a request's first attempt fails. No test relies on a sleep to order events; sleeps only make an open period measurable (retention) or place a holder change inside the bound (revision 5).
- An interruption is `pg_terminate_backend` on the first request's backend, as a crash or lost connection would do.
- Time bounds: contention bound 2 s (read from the contract), declared tolerance 1 s, no-wait limit 0.5 s.

## Cases

| Test | Checks |
|---|---|
| `test_contract_scenarios_hold_on_postgresql` (16 scenarios from the contract) | status, code, `Idempotent-Replayed`, `Retry-After`, problem `request_id` equals `X-Request-ID`, exact committed transitions and records afterwards, one transition for the job |
| concurrent-repeat-committed | waits, then replays after the first commit; ends after the first request ended |
| concurrent-repeat-rolled-back | first terminated; the waiting request is a first use; one transition, one record |
| concurrent-repeat-bound | 409 `idempotency-key-in-use` between 2 s and 3 s; the first request then commits normally |
| concurrent-other-target | waits, then 422 after the first commits |
| concurrent-other-principal | answers within 0.5 s while the first request is open |
| concurrent-job-lock-bound | 409 `job-busy` between 2 s and 3 s; its own key is not stored |
| `test_interrupted_request_leaves_nothing_and_the_retry_is_a_first_use` | no transition, no record row at all (not even a reservation), job unchanged; retry with the same key is a fresh 202 |
| `test_explicit_rollback_releases_a_waiting_request_for_another_target` | after rollback, the waiting request takes the key for its own job |
| `test_non_202_results_are_not_stored` | 409 `job-finished` leaves no record and no transition |
| `test_many_concurrent_repeats_commit_one_transition` | four waiting repeats all replay; one transition |
| `test_other_principal_same_job_waits_for_the_job_lock_not_the_key` | waits on the job row, then 202 for the current state; two records, one transition |
| `test_retention_starts_when_the_202_is_completed` | `completed_at` is at least 0.9 s after the request started, when it was held 1 s |
| `test_denials_are_identical_with_or_without_a_stored_record` (4) | revoked permission, changed scope, unauthenticated, CSRF failure: status, body and headers identical after removing the per-request ID, for the bound and another job; no `Idempotent-Replayed` |
| `test_denied_caller_does_not_wait_for_an_open_request` | 403 within 0.5 s while a request with the key is open |
| `test_reference_uses_the_contract_bound`, `test_server_version_is_reported` | bound and `Retry-After` equal the contract; server version printed |

## Not covered

- HTTP, sessions and CSRF middleware: the reference evaluates authentication and CSRF as inputs. The HTTP runtime tests follow at the jobs gate (ADR-014 runtime test plan).
- Server restart during a request: covered by the same mechanism as a terminated backend (PostgreSQL rolls back any uncommitted transaction), but not run separately.
- arm64: the job runs on amd64 only.

## Revision 5: one deadline for all waits (PO-003)

The reference no longer waits inside PostgreSQL: the key is taken with `pg_try_advisory_xact_lock` and the job row with `SELECT … FOR UPDATE SKIP LOCKED`, repeated (10 ms, doubling to 50 ms) until one deadline 2 s after the request started, with at least one attempt per step. A safety `lock_timeout` of 5 s turns any other lock wait into an error.

| Item | Value |
|---|---|
| Revision | `2b6a641` (code), CI [run 49958564086](https://github.com/Patgart/AEGIS/actions/runs/49958564086), job 153987806592; repeated at the tested revision (see the DEV-022 handoff) |
| Image and server | same official `postgres:18-trixie@sha256:768da55b…`, 18.7 |
| Result | **36 passed, 0 skipped, 0 failed** (29 earlier cases, the new contract scenario and 6 new tests) |
| Local | PostgreSQL 16.15: 36 passed in three consecutive runs |

| New test | Checks |
|---|---|
| `concurrent-accumulated-bound` (contract scenario) and `test_waits_for_the_key_and_the_job_share_one_deadline` | The key holder rolls back after 1.5 s, the job holder stays open: 409 `job-busy` in [1.95 s, 3 s]; the request waited for the key, then the job; afterwards only the job holder's transition and record; the retry after release is a 202 first use |
| `test_successive_holders_of_a_key_do_not_extend_the_bound` | A plain SQL transaction queued on the key lock takes it when the first holder rolls back at 1.5 s: 409 `idempotency-key-in-use` in [1.95 s, 3 s]; no transition or record; retry succeeds |
| `test_successive_holders_of_a_job_do_not_extend_the_bound` | Same for the job row with a queued `SELECT … FOR UPDATE`: 409 `job-busy` in [1.95 s, 3 s]; retry succeeds without a second transition |
| `test_a_request_past_its_deadline_still_takes_a_free_lock` | The key frees 0.1 s before the deadline and the job is free: 202, no spurious 409 |
| `test_unrelated_query_failures_are_not_reported_as_contention` | A missing table raises `UndefinedTable` (internal error); nothing stored |
| `test_an_unexpected_lock_wait_is_an_error_not_a_409` | A table lock that blocks the record insert: the safety `lock_timeout` raises `LockNotAvailable` after 5 s as an error, not a 409; nothing stored |

With the revision 4 design (`lock_timeout` per statement), each of the first three tests would take about 1.5 s + 2 s and fail the 3 s upper limit; this was reasoned from the PostgreSQL semantics, not run.
