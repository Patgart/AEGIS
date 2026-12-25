<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-015 evidence: durable jobs and adaptive scheduling (DEV-088, revised DEV-090)

Offline reference model for [WP-015-durable-jobs-design.md](../WP-015-durable-jobs-design.md)
(COORD-20261224-PO-003; corrections for F-089 and F-090 under COORD-20261224-PO-007). Standard library only; synthetic job keys, schedules and targets
(`*.example`). No broker, worker process, database, socket or target: the job store stands for
PostgreSQL transactions, the broker is a list of messages that can be lost, duplicated or
redelivered, and workers are state machines that crash, stall and restart on an integer clock.
The WP-014 scope guard is a synthetic outcome.

| File | Content |
|---|---|
| [job_model.py](job_model.py) | J1 to J10: durable admission and dedup keys, leases with fencing tokens, commit rechecks, reconciliation, retries with backoff and jitter, limits, schedules, dependency triggers, ADR-014 cancellation; reserved queue capacity (F-089) and bounded stop at renewal and reconciliation (F-090); 20 mutation switches, three of them the DEV-088 behaviours (`LEGACY`) |
| [job_cases.py](job_cases.py) | 36 hand-written cases (JC) with requirement trace; JC-29 to JC-36 added for PO-007 |
| [check_wp015.py](check_wp015.py) | cases, invariants I1 to I9 over properties FX, CS, SR, QF (full queue) and ST (stop timing), all mutations, trace, determinism, golden replay, committed matrix |
| [po007_regressions.py](po007_regressions.py) | the PO's F-089 (two variants) and F-090 reproductions against `--model PATH` (default: the corrected model) |
| [golden.json](golden.json) | SHA-256 digests of every unmutated run (cases and each property); `--update-golden` rewrites it |
| [logs/po007-before.txt](logs/po007-before.txt), [logs/po007-after.txt](logs/po007-after.txt) | reproductions on the DEV-088 model (FAIL) and the corrected model (PASS) |
| [case-matrix.md](case-matrix.md) | generated (`--markdown`) |
| [logs/check-wp015.txt](logs/check-wp015.txt) | recorded run |

Commands (from the repository root; Python 3.13 or later):

```sh
python3 -I -B docs/architecture/wp-015-evidence/check_wp015.py           # about 2 minutes
python3 -I -B docs/architecture/wp-015-evidence/check_wp015.py --markdown > docs/architecture/wp-015-evidence/case-matrix.md
PYTHONIOENCODING=cp1252 python3 -s -B docs/architecture/wp-015-evidence/check_wp015.py --markdown | cmp - docs/architecture/wp-015-evidence/case-matrix.md
python3 -I -B docs/architecture/wp-015-evidence/po007_regressions.py
git show 8b031cd:docs/architecture/wp-015-evidence/job_model.py > /tmp/job_model_dev088.py
python3 -I -B docs/architecture/wp-015-evidence/po007_regressions.py --model /tmp/job_model_dev088.py   # FAIL expected
```

The determinism check runs the generator in children with `-s -B` and an environment holding
only `PYTHONHASHSEED` and `PYTHONIOENCODING` (F-085 pattern), and compares seeds 0 and 1.
Jitter is derived from SHA-256 of the job or schedule key and the attempt or slot, never from
`hash()` or the clock.

Golden replay: `check_wp015.py` hashes the events, trace, log and results of every unmutated
run, per property and for the cases, in children under hash seeds 0 and 1, and requires both to
equal the committed [golden.json](golden.json). A behaviour change therefore shows as a digest
change that must be committed with `--update-golden` and reviewed.
