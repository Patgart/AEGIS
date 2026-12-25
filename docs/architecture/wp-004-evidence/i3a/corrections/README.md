# WP-004 I3a corrections: F-052, F-053, F-054 and migration evidence (DEV-048)

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-007](../../../../../project/AGENT_COORDINATION.md#coord-20261221-po-007--wp-004-host-recovery-corrections): Changes Requested on [DEV-047](../README.md). Correct F-052 (High), F-053 (Medium) and F-054 (Medium). Supply the DEC-029 migration evidence and the outcome wording. |
| Reviewed revision | DEV-047, tested `ffad928f599f…`, submitted `a3579df755cc…`. PO commit `a74497b` was merged as `864e225`. |
| Tested revision | `15b53b43e23c5138dfd29ea99d6b10f79a872e7ad3352f52355aaa49f1c3de1f`. Exact source diff: `git diff 864e225 15b53b4 -- backend` (12 files). |
| Submitted diff | Tested revision plus documentation, evidence, status and coordination files only. `git diff 15b53b4 <submitted head>` contains no file under `backend/`. |
| Scope | Changed: `backend/identity` (`recover.py`, `recovery.py`, `signin.py`, `views.py`), `backend/identity_tests`, and `migrations-pg.sh`. Unchanged: schema and migrations (no new migration; `identity.0003` as approved), dependencies, lockfiles, product settings, routes, image, installer, contract and draft. K1 stays in the separate hash-locked test environment. |
| Status | Ready for PO recheck. Not accepted. |

## 1. F-052 (High): hidden input fails closed; diagnostics carry no secret

**Defect.** `getpass.getpass` falls back to visible input, after a `GetPassWarning`, when it cannot control echo. A check that stdin is a terminal does not prevent that fallback.

**Correction** (`identity/recover.py::read_hidden`). Both password prompts are read by `read_hidden`:

1. It switches `ECHO` off on stdin's terminal with `termios.tcsetattr`.
2. It reads the setting back with `tcgetattr`.
3. Only then does it write the prompt and read one line.
4. It always restores the previous settings afterwards.

The command refuses before writing the prompt and before reading anything if any of these holds:
- the terminal settings cannot be read or changed;
- the read-back fails;
- echo is still on after the change.

The refusal raises `RecoveryAbortedError("echo-unavailable")` and prints `outcome: not changed (echo-unavailable)` (exit 1). It also records `host-recovery-aborted` with that reason, best effort. There is no fallback, and `getpass` is no longer used. `echo-unavailable` is a new value of the bounded abort reason. It is the target text of the existing aborted event, so it needs no schema change.

**Proof on a pseudo-terminal** (`identity_tests/test_recovery_terminal.py`):

- **Normal hidden input.** At both prompts the test reads the terminal flags (`tcgetattr` on the pty) and asserts that `ECHO` is off. The typed password is absent from the transcript and from the sampled `/proc/<pid>/cmdline` and `environ`. This holds for the existing account, the new administrator and every early ending.
- **Forced faults.** The command runs under a wrapper that patches `termios.tcsetattr` (`identity_tests/terminal.py::FAULTY_TERMIOS`). There are four cases in `test_echo_control_failure_refuses_before_reading`:
  - `fail-1`: error when echo is switched off for the first prompt;
  - `keep-echo-1`: the change silently does nothing at the first prompt;
  - `fail-3` and `keep-echo-3`: the same at the second prompt.

  Each case must show all of the following:
  - the refused prompt is never shown;
  - there is no "may be echoed" warning and no traceback;
  - the outcome is `not changed (echo-unavailable)`, exit 1;
  - the credentials are unchanged;
  - exactly one `host-recovery-aborted` event `echo-unavailable` exists;
  - the password typed at the first prompt (second-prompt cases) appears nowhere.

| Run | Result |
|---|---|
| Before: the DEV-047 password reads (`getpass`), with the same tests ([f052-before-getpass.patch](logs/f052-before-getpass.patch), [f052-before.txt](logs/f052-before.txt)) | **4 FAIL**. The command never refused. It kept reading after the echo fault, as `getpass` does with its fallback, until the test timed out. |
| After ([identity-tests-local.txt](logs/identity-tests-local.txt)) | 4 PASS |

**Diagnostics.** Failure reports of the recovery tests no longer print synthetic secrets:

- `Admin` (support) and `Terminal` keep their secret fields out of `repr`.
- `Terminal` failure messages name only the fixed marker that was expected. They no longer include the transcript.
- Secrets are compared only through booleans asserted with fixed messages, so assertion introspection shows `assert not True`, not the value.
- `identity_tests/conftest.py` switches identity tests from the long traceback style to the short one. The long style lists the arguments of every frame.

The race tests compare outcome type names rather than objects that hold secrets.

The proof is `identity_tests/test_terminal_diagnostics.py`:
- It runs the five deliberately failing probes of `identity_tests/diagnostics_probe.py` in a separate pytest, with a fresh synthetic canary.
- The probes fail with the canary held in a fixture argument, a helper argument, the transcript, the `Admin` object and a `Prepared` object, and through the leak check itself.
- It runs once with the CI options (`-v -rA`) and once with `--tb=long` requested.
- It requires 5 failures and no occurrence of the canary in stdout or stderr.

| Run | Canary lines in the report |
|---|---|
| Before: DEV-047 `Admin` repr and long tracebacks ([diag-before.txt](logs/diag-before.txt)). The DEV-047 `Terminal` was a plain dataclass whose repr and timeout messages also contained the transcript; that state is not reconstructed here. | **5** |
| After ([diag-after.txt](logs/diag-after.txt), and the meta-test in the suite) | 0 |
| `--showlocals` (not used by CI; [diag-showlocals.txt](logs/diag-showlocals.txt)) | 3: it prints local variables by design. The conftest docstring and this section say not to use it with these tests. |

## 2. F-053 (Medium): preparation failures and the commit outcome

**Corrections** (`identity/recovery.py`, `identity/recover.py`):

- **Preparation.** `prepare` maps every database error to `RecoveryAbortedError("database-error")`. Nothing has been written or shown at that point. The command prints the bounded outcome and no traceback.
- **Commit.**
  - The transaction sets `lock_timeout` to 10 s, so a recovery that cannot lock the account becomes a known rollback instead of an indefinite wait.
  - A flag is set after the last write and before `COMMIT`. A failure before that point is a **known rollback**: PostgreSQL never commits an unfinished transaction. It raises `RecoveryAbortedError`, and the aborted event is recorded.
  - A failure or interruption after that point (`COMMIT` not acknowledged, connection lost, an error or Ctrl-C from an after-commit callback) raises `RecoveryUncertainError`. Its cause is `commit-not-acknowledged` or `interrupted-at-commit`.
- **Reconciliation.** `recovery.reconcile(username, version_before, since=…)` opens a new connection. A recovery is **confirmed** only when the account has `version_before + 1` and a `host-recovery-completed` event for it at or after the start. If the version is unchanged, or a new administrator was never created, the result is **not changed**. Any other version is **changed again**. A database error leaves the result unknown.
- **Command output** (design §8, DEC-029 "Terminal"):
  - Confirmed: `outcome: recovered; sessions revoked at commit: N` (exit 0). This is printed only on known success, either directly or confirmed by reconciliation, with the count taken from the event.
  - Known rollback: `outcome: not changed (<reason>)` (exit 1), with the aborted event.
  - Unknown: `outcome: unknown (<cause>; credential version before recovery: V)` (exit 3) and "Do not run recovery again yet. Check the result first with: `python -m identity.recover <username> --check V`". **No aborted event is written** while the result is unknown.
- **Checking a result.** `--check V` reports `recovered`, `not changed` or `changed again` without changing anything.
- **Ctrl-C during the commit.** It is held until the outcome is known and reported. Ctrl-C before the commit is a known rollback, as before.

**Tests** (disposable PostgreSQL 18.7, real K1 ring):

| Case | Test | Result |
|---|---|---|
| Database failure before any prompt, service | `test_recovery.py::test_database_failure_during_preparation_is_a_known_no_change` | PASS: `database-error`, nothing changed |
| Database unreachable before any prompt, command on a pty (closed port) | `test_recovery_terminal.py::test_database_unavailable_before_the_prompts_is_a_bounded_refusal` | PASS: `outcome: not changed (database-error)`, exit 1, no prompt, no traceback, no driver message |
| Disconnect at `COMMIT` (`pg_terminate_backend` of the recovery connection after every write) | `test_disconnect_at_commit_is_uncertain_then_reconciled_as_not_changed` | PASS: uncertain, then reconciled `not-changed`; state identical; no aborted event while unknown |
| Acknowledgement lost, or Ctrl-C, right after an applied `COMMIT` | `test_failure_right_after_an_applied_commit_reconciles_as_recovered[lost-acknowledgement, interrupt-after-commit]` | PASS: uncertain, then reconciled `recovered`, version +1, 1 session revoked, no aborted event |
| A later change is not taken for this recovery | `test_reconcile_tells_a_later_change_apart` | PASS: `changed-again` |
| Command output for each combination | `test_recovery_terminal.py::test_outcome_is_reported_only_when_known[4 cases]` | PASS. Disconnect + reconcile: `not changed (database-error)`, exit 1, aborted event. Lost acknowledgement + reconcile: `recovered; sessions revoked at commit: 0`, exit 0. Either fault with the database still unreachable: `unknown (…; credential version before recovery: 1)`, exit 3, "Do not run recovery again yet", `--check 1`, no aborted event. The database state matches each line. |
| Ctrl-C while the commit waits for the account lock (pty; a second connection holds `FOR UPDATE`) | `test_interrupt_during_the_commit_is_held_until_the_outcome_is_known` | PASS: `recovered; sessions revoked at commit: 0`, the "held" note, exit 0, new password works, no aborted event |
| `--check` | `test_check_reports_the_result_without_changing_anything` | PASS: `check: recovered (credential version 2; sessions revoked at commit: 0)` (exit 0), `check: not changed (credential version 2)` (exit 1), state unchanged |
| Existing rollback cases (audit failure, database failure, Ctrl-C inside the body, six aborts) | unchanged DEV-047 tests | PASS |

## 3. F-054 (Medium): re-enrolment serialised with recovery

**Correction** (`identity/signin.py`, `identity/views.py`). `start_totp_enrolment` now takes the session record, not the account. Both it and `confirm_totp_enrolment` begin their transaction with `_lock_session(record)`:

- `SELECT credential_version, is_active FROM identity_account … FOR SHARE`, which conflicts with recovery's `FOR UPDATE`;
- under that lock, the account must be active, the session's `credential_version` must equal the account's, and the session row must still exist with the same key digest.

Otherwise `SessionRevokedError` is raised, which the views answer with 401 (the existing `AEGIS-Session` challenge), and nothing is written.

Lock order is the same as recovery's (account first, then devices), so the two cannot deadlock. A test hook, `signin.after_session_lock` (`None` in production), holds the point after the lock.

**Tests** (`test_recovery.py`; two connections on PostgreSQL; the waiting side is observed as a non-granted row lock in `pg_locks`, not by sleeping):

| Ordering | Test | Requirement |
|---|---|---|
| Start or confirmation holds the lock; recovery waits, then commits | `test_reenrolment_holding_the_lock_finishes_first_then_recovery_replaces_it[start, confirm]` | Recovery really waits. Re-enrolment finishes. Afterwards there is exactly one device, active and sealing the recovered secret, so no stale pending device. The recovered codes are kept and the session is revoked, with no resurrection. |
| Recovery holds its transaction (after every write, before `COMMIT`); start or confirmation waits | `test_reenrolment_after_a_recovery_commit_is_refused_and_writes_nothing[start, confirm]` | Re-enrolment really waits, then gets `SessionRevokedError`. Same final state: no pending device, the recovered device and codes, no session. |

| Run | Result |
|---|---|
| Before: DEV-047 `signin.py` with only the hook added ([f054-before-hook.patch](logs/f054-before-hook.patch), [f054-before.txt](logs/f054-before.txt)) | **4 FAIL**. Recovery did not wait for start or confirmation. A start that resolved its session before the recovery commit wrote a pending device afterwards (`NewTotp` returned instead of a refusal). A late confirmation got `CodeRefusedError` (400) instead of the session refusal. |
| After ([f054-after.txt](logs/f054-after.txt)) | 4 PASS |

## 4. DEC-029 migration evidence (`identity.0003` unchanged)

The new checks are in `identity_tests/migrations-pg.sh` (now 50 checks; [migrations-pg-local.txt](logs/migrations-pg-local.txt)):

- Both event types (`host-recovery-completed` from the real-K1 recovery, `host-recovery-aborted` from `recovery.abort`) are recorded as `aegis_app`.
- `migrate identity 0002` is **refused**. The log names the constraint `identity_event_action_bounded`.
- After the refusal:
  - 18 migrations are still applied;
  - the constraint definition is unchanged;
  - all event rows are unchanged (count and MD5 over `row_to_json` of every row).

  Fix forward, no audit rows discarded.
- `pg_dump`/`pg_restore` of that database into a fresh one gives:
  - identical event rows (same digest);
  - an identical recovered account row (password hash, version and flags);
  - the same 17 allowed actions, including both host-recovery actions. This is compared as a value set, because PostgreSQL re-renders the constraint text after a restore.

The planned manifest is unchanged: 18 names ([planned-manifest.json](../logs/planned-manifest.json), identical to DEV-047).

## 5. Verification at `15b53b4`

| Check | Where | Result |
|---|---|---|
| Identity tests: 208 = 186 + 9 service (5 F-053, 4 F-054) + 11 terminal (4 echo faults, 1 database before the prompts, 1 interrupt during the commit, 4 outcome reporting, 1 `--check`) + 2 diagnostics | local, PostgreSQL 18.7 (Compose pin), Python 3.14.6, K1 environment: [identity-tests-local.txt](logs/identity-tests-local.txt); CI: [ci-backend-postgres.txt](logs/ci-backend-postgres.txt) | 208 passed |
| `migrations-pg.sh` | local [migrations-pg-local.txt](logs/migrations-pg-local.txt); CI (same extract) | 50 PASS, "PASS (I1, I2 and I3a)" |
| ruff, format (109 files), mypy in the product and K1 environments (108 files), backend pytest without database (with the product isolation test), schema parity (revision 5), `uv lock --check`, fresh `k1-env.sh`, revision 6 draft check | local [baseline-local.txt](logs/baseline-local.txt) | clean; 611 passed + 1 skipped (no DSN); 5 passed; draft PASS |
| Two-worker tests (sessions, admission bound, recovery across workers) | in the identity run | PASS |

CI at `15b53b4`: `ci` push run [50805713435](https://github.com/Patgart/AEGIS/actions/runs/50805713435) and pull-request runs 50805718547/50805720344 success (backend PostgreSQL job 156790842100: 208 identity tests, mypy with K1 (108 files), draft check, migrations PASS). `deploy` push run [50805713179](https://github.com/Patgart/AEGIS/actions/runs/50805713179): 807 ok per platform (amd64 job 156790840615, arm64 job 156790840264), only the F-018 gates (`image-db.grype`, `image-proxy.grype`), so both jobs conclude failure as on every head since F-018. `postgres-major-comparison` run 50805713155 success.

Reproduce from `backend/`, as in [the I3a evidence](../README.md#4-verification), plus:

```sh
AEGIS_TEST_DIAGNOSTICS_CANARY=synthetic-canary-x uv run --no-sync pytest -v -rA identity_tests/diagnostics_probe.py --ds=apidev.identity_settings
```

The last command is expected to report 5 failures with no canary in its output.

## 6. Not run or not applicable; residual risks

- **Not run:** the `aegisctl` wrapper and its container terminal (O1); key ring reset and rotation; proxy and source policy; specialist review; load measurement of the new `FOR SHARE` lock on re-enrolment. All are excluded or not assigned.
- **Unknown result remains possible** when the database stays unreachable after an unacknowledged commit. It is reported as unknown with a check command, never as an outcome.
- **The "held" Ctrl-C** cannot stop a commit that waits for a lock. The wait is bounded by `lock_timeout` (10 s), after which the result is a known rollback.
- **`--showlocals`** would print local variables in failure reports. CI does not use it.
- **Lock order of sign-in.** The second-factor step locks the device row before `FOR SHARE` on the account, which is the reverse of recovery's order. If the two collide, PostgreSQL's deadlock detection aborts one side. If that is the recovery, it is a known rollback (`database-error`); if it is the sign-in, the sign-in is refused. No unsafe state results. This was not changed here because it is outside F-052 to F-054.
