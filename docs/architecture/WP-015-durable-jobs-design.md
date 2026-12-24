<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-015: Durable jobs and adaptive scheduling, decision proposal (DEV-088, revised DEV-090)

- **Assignment:** [COORD-20261224-PO-003](../../project/AGENT_COORDINATION.md#coord-20261224-po-003--wp-015-job-discovery),
  discovery only (DEC-060, DEC-065, DEC-066).
- **Status:** Proposed. Nothing here is approved: no product code, runtime, dependency, broker,
  API, schema, contract or migration. WP-014 completion and approval gate implementation;
  F-029 gates cancellation (section 6). **Revision 2 (DEV-090,
  [COORD-20261224-PO-007](../../project/AGENT_COORDINATION.md#coord-20261224-po-007--wp-015-offline-corrections)):**
  the PO review of DEV-088 found F-089 (retries and lease returns could exceed the queue bound)
  and F-090 (a renewal kept a revoked job running); both are corrected in the model and the
  rules below (section 3a). Still a proposal: no service, schema or API.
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
- **Evidence:** [wp-015-evidence](wp-015-evidence/README.md): one reference model, 36 cases,
  5 properties over 9 invariants, 20 counterexamples, golden replay, the PO-007 reproductions
  before and after the correction, generated [case matrix](wp-015-evidence/case-matrix.md). Synthetic and offline: no broker, worker
  process, database or target; the scope guard is a synthetic outcome.

## 1. Proposal in brief

1. **The database is the job record; the broker is only a doorbell.** A job exists once its
   row is committed (status, attempts, lease, dedup key, due time). Messages carry a job id and
   nothing else. Losing, duplicating or redelivering them changes nothing a reconciler cannot
   restore: it re-sends wake-ups for queued rows and returns expired leases.
2. **Leases with fencing tokens.** A claim is one transaction (queued to running, token + 1,
   lease until now + `LEASE`). The worker renews before every step of work, and the renewal
   is also a stop check (cancellation and scope, F-090); its final commit is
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
5. **Bounded everything (SEC-008, RSK-027):** queue length with reserved capacity (admission
   counts every unfinished accepted job, so a retry or a returned lease always has its slot,
   F-089; `queue-full` answer, nothing silently dropped), global concurrency, per-target start rate, attempts, backoff cap, lease
   and step deadlines (WP-014 D-6).
6. **Schedules coalesce.** After an outage only the latest due slot runs; slots carry a
   deterministic jitter. Two scheduler copies are harmless.
7. **Cancellation follows the locked ADR-014 table**, and stopping is bounded independently of
   the worker: the reconciler ends cancelling jobs and every job of a revoked scope within
   `STOP_BOUND` (one reconciliation period), and no step of work starts after the request is
   visible (section 3, J5 and J10; F-090).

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
| J1 durable intent | the row is the job; explicit `queue-full` refusal once `QUEUE_BOUND` accepted jobs are unfinished (reserved capacity, F-089) | JC-01, JC-06, JC-12, JC-29, JC-30 |
| J2 deduplication | live or succeeded key returns the existing job; one result per job and key | JC-02, JC-17, JC-19 |
| J3 leases and fencing | claim, renew (stop check) before every step of work, fenced commit; stale renewal or commit refused (half-open lease); a renewal never extends a cancelled or revoked job (F-090) | JC-03 to JC-05, JC-07, JC-08, JC-28, JC-31, JC-32 |
| J4 commit rechecks | cancellation and WP-014 scope reread inside the commit, also for requests that land after the last stop check; no result otherwise | JC-25, JC-27, JC-34, JC-35 |
| J5 reconciliation | stop revoked and cancelling jobs without the worker (F-090), re-send wake-ups after `REDISPATCH`, return or cancel expired leases into their reserved slot, admit trigger rows while admission accepts them | JC-03, JC-06, JC-20, JC-24, JC-30, JC-33, JC-36 |
| J6 retries | exponential backoff `min(16, 2^n)` plus jitter below 3, at most 3 attempts; permanent errors not retried | JC-09 to JC-11 |
| J7 limits | at most 2 active, at most 2 starts per target in 10 ticks, at most 4 unfinished accepted jobs (so at most 4 queued, retries included) | JC-12 to JC-14, JC-29, JC-30, JC-36 |
| J8 schedules | latest due slot only, slot dedup, jitter, full queue leaves the slot due | JC-15 to JC-18 |
| J9 triggers | trigger rows written in the success commit, admitted by the reconciler, never on failure or cancellation | JC-10, JC-19 to JC-21 |
| J10 cancellation | ADR-014: queued 202 `cancelled`; running 202 `cancelling` then `cancelled` at the worker's next stop check or the next reconciliation (within `STOP_BOUND`); cancelling and cancelled unchanged; succeeded or failed 409 `job-finished` | JC-22 to JC-25, JC-34 |
| Scope (WP-014) | refused at the claim (failed `scope-stopped`, never started), at every renewal, by the reconciler for queued and running jobs within `STOP_BOUND`, and at the commit | JC-26, JC-27, JC-32, JC-33, JC-35 |

### 3a. PO-007 corrections (DEV-090)

- **F-089 (queue bound).** DEV-088 admitted a submission while fewer than `QUEUE_BOUND` jobs
  were *queued*; a running job then returned to the queue by a transient failure or an expired
  lease and the queue held five jobs against a bound of four (the PO's reproduction). Chosen
  correction: **reserved capacity**. Admission (on-demand, scheduled and triggered alike)
  counts every accepted unfinished job (queued, running, cancelling), so each running job keeps
  its slot until it is terminal and every return to the queue fits. Nothing accepted is
  deferred or dropped; refused work is answered `queue-full` (on demand) or stays durable and
  due (schedule slot, trigger row) until a later admission. Alternative considered: a separate
  durable deferral state for returns beyond the bound; rejected because it adds a state whose
  own bound and ordering would need the same proof. Consequence for J-2: the production queue
  bound counts unfinished jobs, so it must cover concurrency plus the wanted backlog (for
  example 10,000 plus the worker concurrency).
- **F-090 (timely stop).** DEV-088 suppressed a revoked job's result only at the commit; its
  renewals kept it running for the whole work time. Corrected in three places: (1) the renewal
  rereads cancellation and scope and ends the job instead of extending the lease, and workers
  renew before every step, so no step of work starts after the request is visible; (2) the
  reconciler, independently of any worker, ends every unfinished job of a revoked target
  (failed `scope-stopped`) and every cancelling job (`cancelled`) at its next run, so the store
  is terminal within `STOP_BOUND` (= `RECONCILE`) even when the holder is stalled, crashed or
  partitioned; (3) the fenced commit still rechecks both for requests that land after the last
  stop check. A worker that returns later is refused at its first renewal or commit. In
  production the renewal period bounds the work done after a revocation (J-2: 10 s renewal,
  reconcile 5 s), and WP-014 D-6 step deadlines bound a single step.

The model's constants (`LEASE` 4, `RECONCILE` 2, `REDISPATCH` 3, bounds above) are small
integers chosen to make the fault space enumerable; their production values are decision J-2.

## 4. Evidence

`python3 -I -B docs/architecture/wp-015-evidence/check_wp015.py` (about 2 minutes) and
`python3 -I -B docs/architecture/wp-015-evidence/po007_regressions.py`:

- **PO-007 reproductions:** the PO's three scenarios (transient commit at 1 and lease expiry at
  `LEASE` with a full queue; renewals 1 to 15 after a revocation at 1) fail on the DEV-088
  model (`logs/po007-before.txt`: 5 queued twice, 15/15 renewals continue) and pass on the
  corrected one (`logs/po007-after.txt`: 4 queued with the fourth submission refused; the first
  renewal stops the job, the commit at 16 is stale). CI compares the after log.
- **Cases:** 36/36 as expected (positive, failure, negative), each traced to its requirements.
- **Invariants** I1 to I9 (no lost durable intent; no duplicate committed result; no stale
  publication under an old token, an expired lease, a cancellation or a revoked scope; limits,
  including at most `QUEUE_BOUND` unfinished accepted jobs; retry timing against an independent
  oracle; ADR-014 cancellation answers, cancellation terminal within `STOP_BOUND` and no work
  after it; one job per schedule slot without catch-up bursts; exactly one child per trigger
  of a succeeded parent; I9 bounded stop after a revocation: terminal within `STOP_BOUND`, no
  claim, renewal or work at or after it), checked after every run of five properties:
  - **FX** 2,899 fault plans: three on-demand jobs (one retrying, one with a child), one
    schedule run by two scheduler copies, three workers; every single fault of 13 (worker
    crash before or after the commit, worker stall past its lease, broker loss, duplicate
    delivery, cancellation, scope revocation, one or both schedulers down) at every tick 0 to
    14 and every ordered pair at ticks 0, 4, 8 and 12;
  - **CS** 63 cancellation runs: every tick 0 to 20, alone, with a stalled and with a crashed
    worker;
  - **SR** 440 scheduler outages: every start 0 to 10 and length 1 to 20 with one and two
    scheduler copies;
  - **QF** 32 full-queue runs (F-089): more parents than the bound (transient first attempts,
    two triggers each), submissions refused at every tick while full, every worker crashing at
    the same tick 0 to 7 (simultaneous lease expiry), with and without duplicate delivery and a
    contending third worker; backpressure must be observed and every accepted job and trigger
    row must reach its disposition;
  - **ST** 63 stop-timing runs (F-090): a revocation at every tick 0 to 20 of a long job's
    target with a second job of that target retrying, alone, with the holder stalled across
    the revocation and with the holder crashed.
- **Counterexamples:** 20/20 detected: the DEV-088 behaviours `no_reservation` (F-089),
  `no_renew_stop` and `no_reconcile_stop` (F-090), and the earlier 17, including the broker as the only record, no lease
  expiry, no fencing, no dedup, catch-up of every missed slot, no cancellation or scope
  recheck at commit, unbounded retries or queue, no backoff or jitter, no concurrency or rate
  limit, triggers on failure or not durable, re-execution on redelivery and acknowledgement
  before commit without lease expiry.
- **Determinism:** the matrix is byte-identical under hash seeds 0 and 1 (effective seed
  control, F-085 pattern) and under a cp1252 output encoding; jitter uses SHA-256, not
  `hash()`. **Golden replay:** SHA-256 digests of every unmutated run's events, trace, log and
  results per property and of the case observations are identical under hash seeds 0 and 1
  and equal to the committed `golden.json`.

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

**Residual limits after the PO-007 corrections (DEV-090).** The stop bound is in model ticks:
work after a revocation is bounded by one renewal period plus one step (not zero), and the
store reaches a terminal state within one reconciliation period only while the reconciler
runs; a reconciler outage extends both, as it extends lease returns. Reserved capacity lowers
the usable backlog by the number of running jobs and lets a long-running job hold a slot for
its whole lease chain. The scope guard and the revocation instant are synthetic inputs; how a
WP-014 revocation reaches the store (and the transaction ordering against a commit) is assumed
serialisable, not proven. The properties are bounded enumerations (one or two faults, small
constants), not a proof for every schedule; QF and ST fix their job mixes.
