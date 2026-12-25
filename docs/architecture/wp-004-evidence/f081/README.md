<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-081: throttle-admission probe made independent of the wall clock (DEV-084, COORD-20261223-PO-012)

**F-081 (Medium; SEC-007, ADR-034 D6, DOD-032).** The probe's "retention and address cap" part failed in CI
when the address spray ran across a 15-minute window boundary. The probe caps new address keys **per window**,
but the assertion counted the **whole table**. The rollover was a property of the test, not of the admission
rules.

Hosted failures at `143a6ea` (job logs):

| Job | Logged | Whole-table result | Reading |
|---|---|---|---|
| 158653465681 (PO-cited) | 14:15:02Z | `{'address': 1400, 'account': 100}` | Spray split across two windows, neither reached the cap |
| 158653515478 | 14:15:07Z | `{'address': 1400, 'account': 100}` | Same |
| 158653516790 | 14:15:00Z | `{'account': 51, 'address': 1000, 'address-overflow': 2}` | Window filled before the boundary; a second overflow row opened in the next window |

Only the probe and its evidence changed. `backend/identity/admission.py` was not touched; it already takes an
explicit `moment`, computes windows from it and keeps budgets per window. No runtime discrepancy was found, so
nothing was escalated.

## Before (unmodified probe, real boundary)

[logs/before-legacy-boundary.txt](logs/before-legacy-boundary.txt) ([`reproduce_before.py`](reproduce_before.py)): the unmodified probe at `06eed6f`, with
`retention_and_cap()` started 3 s before 23:00:00Z, on PostgreSQL 18.7 (`postgres:18-trixie` at the pinned
digest `768da55b…`). Result: `FAIL … {'account': 100, 'address': 1400}`, the same shape as the PO-cited job.
Away from a boundary the same code passes (22:45 run, `{'account': 50, 'address': 1000, 'address-overflow': 1}`).
A second run with `reproduce_before.py` itself, as committed in `a300541`, across the 23:15:00Z boundary gave the same
`FAIL … {'account': 100, 'address': 1400}` ([logs/before-legacy-boundary-run2.txt](logs/before-legacy-boundary-run2.txt)).

## After (revised probe)

Every statement now takes an explicit instant:
- admission, the cap count, MFA expiry and retention;
- windows are `date_bin('15 minutes', <instant>, '2000-01-01')`;
- the synthetic instants are W0 = 2030-01-01T00:00Z, W1 = W0 + 15 min and T_MID = W0 + 7 min 30 s.

Assertions are per window.

The production semantics are kept: limits 10/30/5, cap 1,000, one overflow key per window with the address
limit, retention of the current and previous window only. Note that `admission.py` holds a configurable budget
(default 10,000) in a separate budget table; the probe models only the per-window allocation rule, as before.

| Part | Explicit inputs | Expected and observed |
|---|---|---|
| Same-window saturation | 1,400 new addresses at W0 + 0.5 s × i (all in W0) | W0: 1,000 address rows, 1 overflow row with 30 attempts, 50 account rows; 1,030 admitted |
| Boundary rollover | 700 addresses ending at W1 − 1 µs, 700 starting exactly at W1 | W0: 700 address and 50 account rows; W1: the same; no overflow. An instant on the boundary belongs to W1 |
| Saturation in two windows | 1,200 addresses in W0, 1,200 new ones in W1 | Each window: 1,000 + 1 overflow (30 attempts), 50 accounts; 1,030 admitted in each; the allocation restarts with the window |
| Expiry | Rows in W0 − 1 h (500), W0 − 30 min, W0 − 15 min, W0 (10 each); retention at T_MID | 510 deleted (W0 − 1 h and W0 − 30 min); previous window and W0 kept; a second run deletes 0 |
| Concurrency, MFA and reset parts | Unchanged checks, now at T_MID | 10 of 64, 30 of 100, 5 of 32, reset as before |

Controls (each must fail or be detected):

| Control | Result |
|---|---|
| Naive count-then-record | over-admits (64 of 10) |
| Legacy whole-table assertion on the correct rollover state | fails (`{'account': 100, 'address': 1400}`): it reproduces F-081 deterministically |
| Mutation `whole_table_cap` (cap counted over all windows) | detected: W1 admits only the overflow key (30 of 1,200) |
| Mutation `wall_clock_window` (`now()` instead of the instant) | detected: all rows land in the current wall-clock window |

The `wall_clock_window` line prints the current window and so differs between runs. Every other line is
identical across the two local runs (`diff` of [run 1](logs/after-run1.txt) and [run 2](logs/after-run2.txt)
without that line: no difference).

## Environment and commands

- Local DEV container: Docker 29 with a disposable `postgres` container (pinned digest `768da55b…`, PostgreSQL
  18.7, trust authentication on 127.0.0.1:55434).
- Python 3.14.6, psycopg 3.3.10, libpq 16.0.15, run through the locked backend environment (uv 0.13.15).
- Command: `cd backend && uv run --locked python -I ../docs/architecture/wp-004-evidence/probes/throttle-admission.py "<DSN>"`, about 15 s.
- CI runs the same step in the `backend PostgreSQL contention (F-027)` job.
- `ruff check` on the probe passes. `S608` is waived file-wide with a reason: every SQL fragment is a module
  constant and all values are bound parameters.
- The other WP-004 probes were checked for fixed-window bucketing. `enrolment-lifecycle.py` and
  `enrolment-race.py` use `now()` only for relative token expiry (minutes to an hour ahead), not for windows.
  `admission-window.py` and `host-recovery.py` do not use `now()`.
