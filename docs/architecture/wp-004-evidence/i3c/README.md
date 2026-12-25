<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 I3c discovery evidence (DEV-053)

Assignment: [COORD-20261221-PO-012](../../../../project/AGENT_COORDINATION.md#coord-20261221-po-012--wp-004-i3b-acceptance-and-key-ring-reset-discovery). Discovery only: the key ring reset exists here as a **disposable probe model**, not as product code; no migration was created, and no installer, proxy, dependency or contract change was made. Design: ADR-034 D9 "Key ring reset: I3c proposal"; design §8 step 8; migration proposal `identity.0004_keyring_reset_events` (ADR-034 Migrations).

> **Since DEV-054** the reset is implemented in the internal package (COORD-20261222-PO-002): see [reset/](reset/README.md), and [f058/](f058/README.md) for the Ctrl-C correction. This probe stays as discovery evidence; its K8 scenario now asserts the real recovery guard, and its conftest re-applies a constraint that `identity.0004` now creates (same values).

## Key ring reset probe

| File | Purpose |
|---|---|
| `probe/reset_model.py` | The proposed reset: assess, stage, one database transaction, activate; resume rule; reconcile of an unknown commit; eight named fault points; six mutation controls (`AEGIS_RESET_PROBE_MUTATION`). |
| `probe/test_reset_probe.py` | 20 scenarios K1–K10 against the accepted I1–I3b internal package (real sign-in views, sessions, host recovery service) with real K1 (`cryptography` 51.0.1, synthetic keys) and PostgreSQL. |
| `probe/conftest.py` | Applies the proposed two event actions to the disposable test database only. |
| `probe/run.sh` | Runs the probe, then once per mutation (each must make it fail). |
| `logs/reset-probe.txt` | Recorded run. |

Command (from `backend/`, K1 test environment as for the identity tests, `AEGIS_TEST_PG_DSN` set to a disposable server; pytest-django creates and drops its own test database):

```
UV_PROJECT_ENVIRONMENT=<k1 env> bash ../docs/architecture/wp-004-evidence/i3c/probe/run.sh
```

Recorded result (DEV container, Python 3.14.6, Django 6.1.4, cryptography 51.0.1, PostgreSQL 18.7): **20 passed**; mutations caught: no account lock (1 failing scenario), no credential-version increment (9), filesystem before database (6), no resume (6), any loadable ring counts as usable (7), recovery codes kept (11); overall PASS.

| Id | Scenario | Result |
|---|---|---|
| K1 | Usable ring: refused `ring-usable`, value snapshot unchanged, no staging left | PASS |
| K2 | Missing ring: password + TOTP gives 200 then **503** before the reset (no password-only path; existing sessions are not ended by the loss). Reset: both accounts marked, every device, code, context, session and Django session removed, `credential_version` + 1, one event. After: old sessions 401, old TOTP 401, old recovery code 401, pending context 401; host recovery re-enrols under the new key and sign-in gives 200; the second account stays locked out until recovered | PASS |
| K3 | Interruption at `assessed`, `staged-partial`, `staged`, `before-commit` (database value snapshot unchanged; restart still 503) and at `committed`, `retired` (restart: old sessions 401, old TOTP and code 503, context 401); retry completes (`reset` resp. `activated-only` with no database change), no staging left, recovery works. Interruption at `activated`: re-run reports `already-complete` | PASS |
| K4 | Unknown commit result: reconcile on a new connection gives `committed` for the attempt (`unknown` for another attempt id), re-run activates only. Rolled-back attempt reconciles as `not-changed` | PASS |
| K5 | Valid ring of another installation/time: `mismatched`, 503, reset allowed, replaced ring kept aside | PASS |
| K6 | Restore (table-level copy of every identity table and `django_session`, ring directory copy): pre-loss pair and post-recovery pair work (200); pre-loss data + new ring and post-recovery data + old ring: `mismatched`, 503; reset-but-not-re-enrolled data + old ring: `mismatched`, 401 | PASS |
| K7 | A sign-in holding the account in its session transaction: the reset waits, then revokes the session it created. A sign-in verified before the reset cannot finish after it. Lock order: a second-factor step holding the account while the reset starts completes without deadlock (with the account lock removed, PostgreSQL aborts one side: mutation caught) | PASS |
| K8 | Recovery prepared before the reset is refused at commit (`account-changed`). Recovery run between commit and activation with the old ring present seals under the old key: after activation 503 (fail closed) until recovered again; the guard condition (`mismatched`) is detectable at that point | PASS |
| K9 | Stale worker bound to the old ring directory: old credentials give no session; after re-enrolment under the new key it fails closed (503) | PASS |
| K10 | Re-run after completion: `already-complete`, value snapshot unchanged | PASS |

Remaining proof gaps: the `aegisctl` command, maintenance mode and container bind mounts (a stale worker is modelled by pointing the setting at the old directory); a real `pg_dump`/`pg_restore` (the local `pg_dump` 16 cannot dump PostgreSQL 18; the probe copies tables); power loss and fsync failure (modelled by interruptions at named points); the recovery guard itself (only its condition is shown); ring rotation; the readiness member for the key ring.

## Ctrl-C timeout investigation

| File | Purpose |
|---|---|
| `ctrl-c/test_ctrl_c_investigation.py` | Runs the real `python -m identity.recover` on a pseudo-terminal as the I3a test does and sends Ctrl-C right after the prompt; bounded wait (10 s); for a command that did not end: process state, wait channel, current system call, SIGINT bit of the signal masks (`/proc`), and `pg_stat_activity` state of the test database's other backends (no query text); then one Enter; credential state compared. No retry, no transcript printed. |
| `logs/ctrl-c-investigation.txt` | Recorded runs. After them the module got lint-only edits (unused suppression removed; the `operator` fixture requested through `usefixtures`); a 4-trial run of the committed file passed. |

Command (from `backend/`): `AEGIS_CTRL_C_TRIALS=100 AEGIS_CTRL_C_LOAD=<busy processes> uv run --no-sync pytest -c pyproject.toml --rootdir=. -p no:cacheprovider -p identity_tests.conftest --ds=apidev.identity_settings ../docs/architecture/wp-004-evidence/i3c/ctrl-c -q -s`

Result: 0 of 206 trials without load and 3 of 260 trials with 12 busy processes on 4 CPUs did not end within 10 s. In each: state `S`, wait channel `wait_woken`, system call 0 (`read`) on fd 0, SIGINT caught and neither pending nor blocked; the command's database connection `idle`, no open transaction. One Enter ended the command with exit 1 and `outcome: not changed (interrupted)`; credentials unchanged and one `host-recovery-aborted (interrupted)` event in every trial, hung or not.

Interpretation: Python's C-level SIGINT handler ran after the prompt was written but before the process blocked in `read`, so the `KeyboardInterrupt` waits until `read` returns. This is a lost wake-up in the terminal command, more likely when the host is loaded (the DEV-051 local run took 286 s instead of about 145 s), and not a database lock or transaction effect. Safety holds (nothing changes; the next keystroke ends the command as interrupted), but an operator's Ctrl-C can appear ignored. Proposed correction for a PO assignment: read the prompts through a `select` loop with a short timeout (or `signal.set_wakeup_fd`) so a received SIGINT is acted on within a bounded time; the I3a test stays as it is (no retry, no longer deadline).

## Activity definition tests (DEC-029 D5/D8)

`backend/identity_tests/test_activity_definition.py` (4 tests): an admitted wrong confirmation code at minute 29 is activity for authenticated and restricted sessions; a 429 nine minutes after the account budget was spent is activity; continuous activity never passes the absolute expiry. Removing the activity call from `confirmTotpEnrolment` makes three of them fail (checked locally, then restored).
