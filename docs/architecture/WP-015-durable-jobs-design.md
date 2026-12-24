<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-015: Durable jobs and adaptive scheduling, decision proposal (DEV-088)

- **Assignment:** [COORD-20261224-PO-003](../../project/AGENT_COORDINATION.md#coord-20261224-po-003--wp-015-job-discovery),
  discovery only (DEC-060, DEC-065, DEC-066).
- **Status:** Proposed. Nothing here is approved: no product code, runtime, dependency, broker,
  API, schema, contract or migration. WP-014 completion and approval gate implementation;
  F-029 gates cancellation (section 6).
- **Requirements:** CORE-006 (on-demand and adaptive scheduled checks, jitter, retries,
  backoff, dependency triggers, rate limits; T: scheduling and failure recovery), CORE-007
  (durable jobs, idempotent and recoverable after worker or broker interruption; T: crash and
  retry without duplicate results); anchor SEC-008 (bounded concurrency, queues, retries,
  timeouts); risks RSK-024 (broker loss or retries duplicate work) and RSK-027 (scheduler
  overload of the system or monitored infrastructure).
- **Builds on:** ADR-001 and ADR-005 (PostgreSQL authoritative), ADR-014 contract revision 5
  (locked: `JobReference`, `Job` states, the cancellation table and `Idempotency-Key`
  semantics), WP-008 inventory (M-1: no job runner; T-2 worker kill, T-3 broker unavailable),
  WP-014 revision 2 (scope guard at start and before the result, D-6 and D-9), WP-013 results
  (immutable, deduplicated), AGENTS.md section 7 ("do not treat the broker as the sole
  authoritative record").
- **Evidence:** [wp-015-evidence](wp-015-evidence/README.md): one reference model, 28 cases,
  3 fault-injection properties over 8 invariants, 17 counterexamples, generated
  [case matrix](wp-015-evidence/case-matrix.md). Synthetic and offline: no broker, worker
  process, database or target; the scope guard is a synthetic outcome.

## 1. Proposal in brief

1. **The database is the job record; the broker is only a doorbell.** A job exists once its
   row is committed (status, attempts, lease, dedup key, due time). Messages carry a job id and
   nothing else. Losing, duplicating or redelivering them changes nothing a reconciler cannot
   restore: it re-sends wake-ups for queued rows and returns expired leases.
2. **Leases with fencing tokens.** A claim is one transaction (queued to running, token + 1,
   lease until now + `LEASE`). The worker renews while it works and its final commit is
   accepted only with the current token inside the lease. A paused or partitioned worker that
   comes back is refused and abandons the work; the job has already been retried under a new
   token.
3. **The commit transaction decides publication.** It rechecks the lease, the cancellation
   request and the WP-014 scope guard, writes the result (unique per job and per dedup key),
   moves the job to its terminal state and writes dependency trigger rows, all at once. After a
   crash before it, the job is retried; after a crash after it, redelivery finds a terminal
   job and does nothing.
4. **Deduplication keys for every origin:** on demand, the caller's key (ADR-014
   `Idempotency-Key` namespace); scheduled, schedule and slot; triggered, parent and child.
5. **Bounded everything (SEC-008, RSK-027):** queue length (`queue-full` answer, nothing
   silently dropped), global concurrency, per-target start rate, attempts, backoff cap, lease
   and step deadlines (WP-014 D-6).
6. **Schedules coalesce.** After an outage only the latest due slot runs; slots carry a
   deterministic jitter. Two scheduler copies are harmless.
7. **Cancellation follows the locked ADR-014 table**, with the running case bounded by the
   lease (section 3, J10).

## 2. Alternatives

| | A. PostgreSQL job table, `SKIP LOCKED` claims, `LISTEN/NOTIFY` or polling wake-up | B. PostgreSQL job table plus Celery and Valkey as wake-up and transport | C. Celery and Valkey as the job record |
|---|---|---|---|
| Durable intent | The table | The table; Valkey messages are doorbells | Broker only: lost on broker loss (RSK-024) |
| New services | None (ADR-005 database only) | Valkey container, Celery worker and beat processes | Same as B |
| Duplicate and stale results | Fenced by token and unique result | Same as A; Celery `acks_late` and visibility timeouts become irrelevant to correctness | Depends on broker acknowledgement settings; no fencing |
| Scheduling | Scheduler process with slot dedup keys | Celery beat, but slots must still be deduplicated in the table | Celery beat; duplicates on beat failover |
| Rate limits, concurrency | In the claim transaction | In the claim transaction (Celery limits are per worker only) | Per worker only |
| Throughput fit | Polling cost; for 1,000 domains with daily to hourly checks (order of 10^4 jobs per day) a claim query per second is small, to be benchmarked | Higher wake-up rates | Highest |
| Operations | One fewer service to back up, monitor and upgrade (WP-008, WP-009) | Valkey persistence optional (doorbell only) | Valkey persistence becomes critical |
| Licence / dependency | None new | Celery BSD-3-Clause, Valkey BSD-3-Clause: PO and human owner decision (new mandatory service) | Same as B |

The model is transport-agnostic: its broker can be lost, duplicated and redelivered, and the
invariants hold because nothing depends on it. **DEV recommendation: A** for v0.2, keeping B
available if the benchmark shows polling cost or wake-up latency to be a problem; reject C.
The vision baseline lists Celery and Valkey; AGENTS.md section 7 asks to prefer PostgreSQL
capabilities and add infrastructure only after a demonstrated need. Decision J-1.

## 3. Rules modelled (job_model.py)

| Rule | Statement | Cases |
|---|---|---|
| J1 durable intent | the row is the job; explicit `queue-full` refusal beyond `QUEUE_BOUND` | JC-01, JC-06, JC-12 |
| J2 deduplication | live or succeeded key returns the existing job; one result per job and key | JC-02, JC-17, JC-19 |
| J3 leases and fencing | claim, renew while working, fenced commit; stale renewal or commit refused (half-open lease) | JC-03 to JC-05, JC-07, JC-08, JC-28 |
| J4 commit rechecks | cancellation and WP-014 scope reread inside the commit; no result otherwise | JC-25, JC-27 |
| J5 reconciliation | re-send wake-ups after `REDISPATCH`, return or cancel expired leases, admit trigger rows | JC-03, JC-06, JC-20, JC-24 |
| J6 retries | exponential backoff `min(16, 2^n)` plus jitter below 3, at most 3 attempts; permanent errors not retried | JC-09 to JC-11 |
| J7 limits | at most 2 active, at most 2 starts per target in 10 ticks, at most 4 queued | JC-12 to JC-14 |
| J8 schedules | latest due slot only, slot dedup, jitter, full queue leaves the slot due | JC-15 to JC-18 |
| J9 triggers | trigger rows written in the success commit, admitted by the reconciler, never on failure or cancellation | JC-10, JC-19 to JC-21 |
| J10 cancellation | ADR-014: queued 202 `cancelled`; running 202 `cancelling` then `cancelled`; cancelling and cancelled unchanged; succeeded or failed 409 `job-finished` | JC-22 to JC-25 |
| Scope (WP-014) | refused at the claim (failed `scope-stopped`, never started) and at the commit | JC-26, JC-27 |

The model's constants (`LEASE` 4, `RECONCILE` 2, `REDISPATCH` 3, bounds above) are small
integers chosen to make the fault space enumerable; their production values are decision J-2.

## 4. Evidence

`python3 -I -B docs/architecture/wp-015-evidence/check_wp015.py` (about 1.5 minutes):

- **Cases:** 28/28 as expected (positive, failure, negative), each traced to its requirements.
- **Invariants** I1 to I8 (no lost durable intent; no duplicate committed result; no stale
  publication under an old token, an expired lease, a cancellation or a revoked scope; limits;
  retry timing against an independent oracle; ADR-014 cancellation answers and bounded
  cancellation; one job per schedule slot without catch-up bursts; exactly one child per
  trigger of a succeeded parent), checked after every run of three properties:
  - **FX** 2,899 fault plans: three on-demand jobs (one retrying, one with a child), one
    schedule run by two scheduler copies, three workers; every single fault of 13 (worker
    crash before or after the commit, worker stall past its lease, broker loss, duplicate
    delivery, cancellation, scope revocation, one or both schedulers down) at every tick 0 to
    14 and every ordered pair at ticks 0, 4, 8 and 12;
  - **CS** 63 cancellation runs: every tick 0 to 20, alone, with a stalled and with a crashed
    worker;
  - **SR** 440 scheduler outages: every start 0 to 10 and length 1 to 20 with one and two
    scheduler copies.
- **Counterexamples:** 17/17 detected, including the broker as the only record, no lease
  expiry, no fencing, no dedup, catch-up of every missed slot, no cancellation or scope
  recheck at commit, unbounded retries or queue, no backoff or jitter, no concurrency or rate
  limit, triggers on failure or not durable, re-execution on redelivery and acknowledgement
  before commit without lease expiry.
- **Determinism:** the matrix is byte-identical under hash seeds 0 and 1 (effective seed
  control, F-085 pattern) and under a cp1252 output encoding; jitter uses SHA-256, not
  `hash()`.

The WP-008 failure evidence maps as follows: T-2 (worker killed mid-job: interrupted,
retried with backoff, bounded queue) is JC-03 and FX; T-3 (broker unavailable) is JC-06 and FX
broker loss; readiness reporting of the broker belongs to WP-008 and is not modelled.

## 5. Decisions for the PO (before contracts or implementation)

| ID | Question | DEV recommendation |
|---|---|---|
| J-1 | Runtime: A (PostgreSQL only), B (PostgreSQL plus Celery/Valkey doorbell) or C (broker as record) | A; B only after a benchmark need; reject C. B needs PO and human owner approval as a new mandatory service |
| J-2 | Production values: lease, renewal period, reconcile and re-dispatch periods, worker count, global concurrency, per-target rate, queue bound | Lease 30 s renewed every 10 s (above the WP-014 10 s step deadline), reconcile 5 s, concurrency 4, 2 starts per target per minute, queue bound 10,000; benchmark before activation (D-6 style evidence) |
| J-3 | Retry policy | 3 attempts, base 2 s doubling to 5 min cap, full jitter per job and attempt; execution errors only, never confirmed failures; WP-013 ERROR on exhaustion |
| J-4 | Missed schedule slots | Latest slot only (coalesce); record the number of skipped slots on the job for operators |
| J-5 | Overflow answer for on-demand work | 503 problem `queue-full` with `Retry-After` (needs an ADR-014 additive problem type; a contract change for PO review) |
| J-6 | Result uniqueness | One result per job and per dedup key, enforced by unique constraints in the commit transaction |
| J-7 | Persistence | Tables `job` (state, attempts, lease token and expiry, dedup key, due, problem), `job_attempt` (append-only), `schedule` (with `last_slot`), `job_trigger` (outbox); results stay WP-013 records referencing the job |
| J-8 | Retention | Terminal jobs and attempts 90 days, configurable; results follow WP-013 retention; dedup keys expire with their jobs except schedule slots (kept with the schedule); ADR-014 idempotency records 24 hours as locked |
| J-9 | API | Keep ADR-014 revision 5: `JobReference`, `Job`, the cancellation table. Map WP-014 refusals to `failed` with problem `scope-stopped` (no result). Scheduled and triggered jobs are visible under the same scope rules as their target (WP-005). Cancellation stays unexposed until F-029 is closed |
| J-10 | Operator surface | Job health for WP-008 (queued, active, oldest queued age, lease expiries, retries, refusals) as metrics; no new endpoint before WP-004 O1 scope |
| J-11 | Adaptive intervals (CORE-006) | The effective WP-014 interval is the input; a schedule may shorten it after a FAIL or ERROR down to a policy minimum, never below the per-target rate or above the restriction's maximum interval; it returns to the policy interval after a current PASS. Model it with the WP-014 implementation |

## 6. Prerequisites kept, not resolved here

- **F-029 (Medium, cancellation gate):** the reference key lock maps principal and key to a
  32-bit `hashtext` advisory lock class, so distinct keys can contend. Before cancellation is
  implemented or exposed, a reviewed lock identity and lifecycle design must keep independent
  key contention and the published denial semantics, verified on PostgreSQL with distinct
  principals and keys and a controlled collision case. The model uses per-job row leases and
  does not touch the idempotency key lock; it neither closes nor weakens F-029.
- **Independent key contention:** ADR-014 revision 5 contention behaviour (one 2 s deadline,
  non-blocking attempts) applies to the cancellation endpoint unchanged; job claims use
  `SKIP LOCKED` on job rows and never wait on key locks.
- **WP-014:** the scope guard used at claim and commit is WP-014 revision 2 (under PO review);
  implementation waits for its approval.

## 7. Not modelled

Real PostgreSQL isolation and timing (the model takes each store method as one serialisable
transaction); clock skew between hosts; a database outage (the store is assumed available;
readiness covers it in WP-008); priorities and fairness between organisations or schedules
beyond the per-target rate; adaptive intervals (CORE-006 "adaptive": the interval is an input
here, decision J-11); throughput and latency. The
model is a specification aid, not product code.
