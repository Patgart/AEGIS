<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-003 F-063: bounded clean-up of the PostgreSQL contention tests (COORD-20261222-PO-006)

This is a test-only follow-up. No product code, contract, reference service or deadline changed.

## Finding (PO-005)

The two successive-holder tests released their second transaction only after their assertions
had passed, so a failed assertion skipped that release. The push CI run 51002239906 was
cancelled at the 25-minute job timeout after
`test_successive_holders_of_a_job_do_not_extend_the_bound` had started.

## Mechanism, reproduced locally

The test was run with one injected assertion failure while the second transaction still held
the job row ([control-old-teardown.txt](logs/control-old-teardown.txt)):

- The fixture's `DROP SCHEMA … CASCADE` waits on a `relation` lock.
- The second holder sits `idle in transaction` on `SELECT … FOR UPDATE`.
- Both belong to the same pytest process, so nothing ever releases the lock. `timeout 60`
  killed the run (exit 124).

With `pytest -v` a test's result is printed only after its teardown. A failed assertion
followed by a hung teardown therefore looks exactly like the CI log: the test started and never
finished.

What failed in CI is **not established**. The log stops before any result, and this reproduction
shows only that any failure there would hang. Twelve loaded and unloaded local runs since then
have all passed.

## Correction

All changes are in `backend/tests/test_pg_contention.py`:

- **Cleanup on every path.** Both successive-holder tests wrap their measured part in
  `try/finally`. `_end_native` rolls back and closes the second holder, or closes it at once if
  its statement is still waiting.
- **Fixture tracking.** The fixture records every held first request and every extra
  connection a test opens (`Db.held`, `Db.conns`). On teardown it does the following:
  - sets every held request free;
  - closes those connections;
  - waits at most 10 s for this test's backends to end, then terminates the rest and prints
    them (`F-063 clean-up: …`);
  - drops the schema with `lock_timeout = 10s`.
- **Identifying backends.** Every connection of a test carries the test's schema as
  `application_name`, which is how the clean-up finds them.
- **Bounded waits.** Every connection also has `statement_timeout = 60 s`. That is far above
  every measured wait: the contention bound is 2 s and the safety lock timeout is 5 s. Thread
  joins and event waits were already bounded.
- **Unchanged intent.** The 36 tests are unchanged apart from the `try/finally` and a printed
  timing line. Deadlines, the tolerance (1.0 s), the assertions and their order are as before,
  and there are no retries.
- **Forced failure.** `AEGIS_F063_FORCE_FAILURE=1` makes the two successive-holder tests fail
  while the second transaction holds the key or the row. It is set only by the demonstration
  below.

## Demonstration and results

- `backend/tests/test_pg_contention_teardown.py` runs the two tests with the forced failure in a
  subprocess. Expected: exit 1, exactly `2 failed`, no error, within 90 s, with no leftover
  `f027_*` schema or backend. Locally the run took 4.9 s
  ([contention-tests.txt](logs/contention-tests.txt), last test).
- All 36 contention tests plus the demonstration: 37 passed in 27.4 s, with per-test durations
  and the measured waits (key 2.007 s, job 2.008 s; bound 2.0 s, tolerance 1.0 s)
  ([contention-tests.txt](logs/contention-tests.txt)).
- Eight runs under load (12 busy processes on 4 CPUs, each run bounded at 120 s, no retries):
  8 × 36 passed, 26.3–27.1 s per run ([loaded-runs.txt](logs/loaded-runs.txt)).
- CI: the contention step now also runs the demonstration, with `-s --durations=0` so that
  timings and clean-up diagnostics appear in the job log.

## Limits

- The original CI failure cause stays unproven. If it recurs, the job log now shows the failing
  assertion, the measured wait and any backend the clean-up had to terminate, instead of a
  timeout.
- These are local runs on one machine. The hosted-runner timing behaviour is only observable in
  CI.
