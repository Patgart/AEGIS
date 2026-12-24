<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-015 evidence: durable jobs and adaptive scheduling (DEV-088)

Offline reference model for [WP-015-durable-jobs-design.md](../WP-015-durable-jobs-design.md)
(COORD-20261224-PO-003). Standard library only; synthetic job keys, schedules and targets
(`*.example`). No broker, worker process, database, socket or target: the job store stands for
PostgreSQL transactions, the broker is a list of messages that can be lost, duplicated or
redelivered, and workers are state machines that crash, stall and restart on an integer clock.
The WP-014 scope guard is a synthetic outcome.

| File | Content |
|---|---|
| [job_model.py](job_model.py) | J1 to J10: durable admission and dedup keys, leases with fencing tokens, commit rechecks, reconciliation, retries with backoff and jitter, limits, schedules, dependency triggers, ADR-014 cancellation; 17 mutation switches |
| [job_cases.py](job_cases.py) | 28 hand-written cases (JC) with requirement trace |
| [check_wp015.py](check_wp015.py) | cases, invariants I1 to I8 over properties FX, CS and SR, all mutations, trace, determinism, committed matrix |
| [case-matrix.md](case-matrix.md) | generated (`--markdown`) |
| [logs/check-wp015.txt](logs/check-wp015.txt) | recorded run |

Commands (from the repository root; Python 3.13 or later):

```sh
python3 -I -B docs/architecture/wp-015-evidence/check_wp015.py           # about 1.5 minutes
python3 -I -B docs/architecture/wp-015-evidence/check_wp015.py --markdown > docs/architecture/wp-015-evidence/case-matrix.md
PYTHONIOENCODING=cp1252 python3 -s -B docs/architecture/wp-015-evidence/check_wp015.py --markdown | cmp - docs/architecture/wp-015-evidence/case-matrix.md
```

The determinism check runs the generator in children with `-s -B` and an environment holding
only `PYTHONHASHSEED` and `PYTHONIOENCODING` (F-085 pattern), and compares seeds 0 and 1.
Jitter is derived from SHA-256 of the job or schedule key and the attempt or slot, never from
`hash()` or the clock.
