<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-075: deterministic successive-holder contention tests (DEV-072, COORD-20261222-PO-025)

The PO review (COORD-20261222-PO-024) recorded F-075: CI job
[157937418336](https://github.com/Patgart/AEGIS/actions/runs/51141295905/job/157937418336) failed
`backend/tests/test_pg_contention.py::test_successive_holders_of_a_job_do_not_extend_the_bound`
with `(202, None, None)` instead of the 409 `job-busy`; `_native_waiter` started a thread without
proving its queue position, and "timing" was only a hypothesis.

## Cause (instrumented, not assumed)

The test's first holder (bob) **commits** a transition, so its `UPDATE` makes a new version of
the job row. The native second holder (`SELECT ... FOR UPDATE`) queues on bob's transaction.
When bob commits, PostgreSQL wakes it, and it must still follow the update chain and lock the
**new** row version. The waiting request (alice) does not queue: it repeats
`SELECT ... FOR UPDATE SKIP LOCKED` every 10–50 ms. If one of those attempts lands between bob's
commit and the woken transaction locking the new version, alice gets the row legitimately: the
row is free at that instant and alice is still inside her deadline. That is a **legitimate
free-lock success, not a deadline violation**: alice answers 202 after about 1.6 s, below the
2 s bound. The test's expectation (409 at the bound) only holds if the hand-off itself is not
contested.

The key test does not have this window: its first holder rolls back (no new version), and
PostgreSQL grants a released heavyweight (advisory) lock to the queued waiter at release time.

Instrumented with `handoff_probe.py` on a disposable PostgreSQL 18 container: per trial it
records when the native transaction is queued (`pg_stat_activity` lock wait), the hand-off time
and alice's outcome; to widen the window it can suspend the woken backend with SIGSTOP for 0.3 s
right after bob's commit (disposable container only).

| Lock | Stall | As before (no gate) | Corrected (gate) |
|---|---|---|---|
| job row (first holder commits) | none | 409 in 5/5 | 409 in 5/5 |
| job row | 0.3 s | **202 in 5/5** (alice after about 1.6 s: the F-075 outcome) | 409 in 5/5 at 2.007–2.008 s |
| advisory key (first holder rolls back) | none | 409 in 5/5 | 409 in 5/5 |
| advisory key | 0.3 s | 409 in 5/5 (the lock was granted at release) | 409 in 5/5 |

The native transaction was queued 1–8 ms after its thread started in every trial, so the queue
position was not the cause; it is now proven before the hand-off anyway.

## Correction (tests only; no product change)

- `wait_until_queued` proves that the second holder is in PostgreSQL's lock queue (its backend
  reports a `Lock` wait) before the first holder lets go; otherwise the test fails with the
  backend list.
- `HandOff` closes a gate around the hand-off: the reference service (`tests/pg_reference.py`,
  test-only) calls `attempt_gate(deadline)` before each repeated non-blocking attempt; the gate
  opens as soon as the second holder's statement has returned (it holds the lock). It only delays
  an attempt, as the scheduler could, and never past the request's deadline, so assertions,
  deadlines and retry semantics are unchanged (the bound, the 409 code, `Retry-After`, the
  elapsed-time window and the later retry). Measured hand-off: 2 ms locally.
- The same pattern is applied to the key test (queue proof and gate) for uniformity.
- F-063 teardown preserved: with `AEGIS_F063_FORCE_FAILURE=1` both tests fail as intended and
  the clean-up stays bounded (`test_pg_contention_teardown.py`, about 4.8 s).

## Evidence

| Check | Command | Result |
|---|---|---|
| Hand-off probe | `cd backend && AEGIS_TEST_PG_DSN=... uv run --no-sync python -I -B ../docs/architecture/wp-003-evidence/f075/handoff_probe.py --container <pg> --trials 5` | PASS ([log](logs/handoff-probe-local.txt)) |
| 10 repeated full contention runs incl. the forced-failure teardown | `uv run --no-sync pytest -q -p no:cacheprovider tests/test_pg_contention.py tests/test_pg_contention_teardown.py -s` ×10 | 37 passed in each run ([log](logs/repeated-contention-local.txt)) |
| The unchanged test before the correction, 30 repetitions locally | `pytest tests/test_pg_contention.py -k successive_holders_of_a_job` ×30 | 30/30 passed: the window is too narrow to hit on an idle local host; the CI failure and the stalled probe show it exists |
| CI | job "backend PostgreSQL contention (F-027)" | DEV-072 handoff |

Limits: the SIGSTOP stall is an artificial widening of a real window; the probe's numbers come
from one amd64 host. The gate is a test hook in the test-only reference service; the product jobs
runtime (gated WP-003 integration) must still reproduce the reference behaviour, where a request
that finds a lock free takes it.
