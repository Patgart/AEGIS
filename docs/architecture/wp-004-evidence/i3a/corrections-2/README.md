# WP-004 I3a corrections 2: F-053 and F-055 (DEV-049)

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-008](../../../../../project/AGENT_COORDINATION.md#coord-20261221-po-008--wp-004-recovery-outcomes-and-locking): Changes Requested on [DEV-048](../corrections/README.md). F-052 and F-054 closed; migration evidence accepted. Correct F-053 (Medium) and F-055 (Medium) in the isolated profile, with tests and the ADR-034 and design §8 corrections. DEC-029 (PO-008 part): an opaque, non-secret per-attempt reference in the existing bounded event metadata and the internal check command; positive commit evidence for that attempt and a settled transaction before a rollback is reported; unknown stays a valid outcome; account-first locking for recovery and second-factor completion. |
| Reviewed revision | DEV-048, tested `15b53b43e23c…`, submitted `14184cf30c40…`. PO commits `0f2805e` (PO-008) and `90642c3` (PO-009) merged as `cecf272`. |
| Tested revision | `9e2abc18e0e711f7461921cec229a8749e6dc83d863d4daf361f4343e773491d`. Exact source diff `git diff cecf272 9e2abc1` (8 files, all under `backend/`): `identity/recover.py`, `identity/recovery.py`, `identity/signin.py`, `identity_tests/diagnostics_probe.py` (the probe's `Prepared` gained the new `attempt` argument), `identity_tests/test_recovery.py`, `identity_tests/test_recovery_terminal.py`, new `identity_tests/test_lock_order.py` and `identity_tests/test_recovery_outcomes.py`. |
| Submitted diff | Tested revision plus documentation, evidence, status and coordination only. `git diff 9e2abc1 <submitted head>` contains no file under `backend/`. |
| Scope | No schema change (no migration: the attempt reference uses the existing `request_id` column of `identity_securityevent`, `max_length` 64), no dependency or lockfile change, no product setting, route, image, installer, `aegisctl`, contract, key ring reset, relay or source policy change. K1 stays in the separate hash-locked test environment. |
| Status | Ready for PO recheck. Not accepted. |

## 1. F-053: the outcome of exactly this attempt, or unknown

**Defect (PO-008).** DEV-048's `reconcile` read the account and the latest completion event with ordinary snapshots. While a commit was still unresolved it saw the old version and reported "not changed", and the command then recorded a false `host-recovery-aborted`. If attempt A rolled back and attempt B completed from the same starting version after A began, B's event and count confirmed A.

**Correction** (`identity/recovery.py`, `identity/recover.py`).

1. **Attempt reference.** `prepare` generates `hr1-` plus 32 random hex digits (`secrets.token_hex(16)`). It is not a secret and grants nothing; it only names the attempt. The completion event and any aborted event of the attempt carry it in `request_id`, which host recovery never used. The event `target` keeps its format (`<account id>:sessions=<N>`, or the reason class), so DEV-047/048 events stay readable and are parsed by the same code.
2. **Transaction id.** The commit runs `SELECT pg_current_xact_id()` right after `SET LOCAL lock_timeout`, before any write, and keeps the id on the prepared attempt. The printed reference is `<attempt>.<xid>.<version before>` (version 0 for a new administrator).
3. **Settled status.** `reconcile(reference, username, wait=…)` closes the old connection and polls `pg_xact_status(xid)` on a new one. That function reads the commit log, not a snapshot ([PostgreSQL 18, 9.27.6](https://www.postgresql.org/docs/18/functions-info.html)). It waits at most `SETTLE_WAIT` (30 s; polled every 0.2 s) for the transaction to settle:

| Transaction | This attempt's completion event | Result |
|---|---|---|
| committed | visible | `recovered` (count from this event). `superseded` when the account's `credential_version` is no longer `version before + 1`. |
| committed | not visible by the bound | `unknown (missing-evidence)` |
| aborted | none | `not-changed` |
| aborted | present | `unknown (inconsistent-evidence)` |
| in progress at the bound | any | `unknown (still-in-progress)` |
| status no longer kept (`NULL`) | visible / none | `recovered`/`superseded` / `unknown (status-unavailable)` |
| any | event names another account than the one checked | `unknown (other-account)` |
| database error | – | the caller reports `unknown (database unavailable: <type>)` |

4. **Command.** After an unacknowledged commit, `recover._reconcile` uses this attempt's reference. Only `recovered` prints `outcome: recovered; sessions revoked at commit: N` (exit 0). `superseded` prints `outcome: recovered, then changed again (…)` and that what this attempt showed is no longer current (exit 4). Only `not-changed` prints `outcome: not changed (database-error)` and records the aborted event with the attempt reference (exit 1). Anything else prints `outcome: unknown (<cause>; attempt reference: R)`, "Do not run recovery again yet", and `python -m identity.recover <username> --check R` (exit 3), without an event. `--check R` is read-only (no event, no write) and prints `check: recovered …` (0), `check: recovered, then changed again …` (4), `check: not changed (this attempt's transaction rolled back)` (1) or `check: unknown (<cause>)` with "Do not run recovery again yet" (3). A malformed reference is a usage error (2). Neither path gives retry advice while the result is unknown.

**Before** ([f053-before-probe.py](logs/f053-before-probe.py), run against the DEV-048 code with the `cecf272` tree; [f053-before.txt](logs/f053-before.txt)): **3 FAIL**. While A's transaction was held open, `reconcile` returned `not-changed`; the command printed `not changed` and recorded an aborted event although A then committed; after A was disconnected at its commit and B completed from the same version, A was reported `recovered`.

**After** (`identity_tests/test_recovery_outcomes.py`, 12 tests; every overlap uses separate PostgreSQL connections, one per thread, and waits observed in `pg_locks`):

| Test | Scenario | Asserted |
|---|---|---|
| `test_rolled_back_attempt_is_not_confirmed_by_an_overlapping_one` | A and B prepared from the same version; A holds the account at its commit; B waits; A's backend is terminated; B commits | A `not-changed` (CLI exit 1, one aborted event with A's reference); B `recovered` (check exit 0); A check exit 1; only B's completion event; active TOTP secret is B's |
| `test_committed_attempt_is_confirmed_and_the_overlapping_one_refused` | A commits while B waits; A's acknowledgement is lost | A `recovered` (exit 0); B `account-changed`; no aborted event; credentials are A's |
| `test_unsettled_commit_is_unknown_then_confirmed_once_committed` | A held open (delayed commit) | CLI exit 3 with the reference and check command, no "not changed"/"recovered" text; check `unknown (still-in-progress)` exit 3; nothing visible; a waiting reconcile returns `recovered` once A commits; no aborted event |
| `test_unsettled_rollback_is_unknown_then_not_changed_once_aborted` | A held open, then disconnected (delayed rollback) | `unknown (still-in-progress)` before; a waiting reconcile returns `not-changed`; state unchanged; CLI exit 1 with one aborted event for A |
| `test_new_admin_after_a_lost_acknowledgement_is_confirmed` | `--new-admin` commit with lost acknowledgement | exit 0, check version 1, the new password works, no aborted event |
| `test_committed_attempt_without_its_evidence_is_unknown` | committed, completion event removed | CLI exit 3; check `unknown (missing-evidence)` |
| `test_subsequent_change_is_reported_as_superseded` | two recoveries | first check exit 4 "then changed again … version now 3"; second exit 0 |
| `test_reference_of_another_account_is_unknown` | reference checked for another user name | exit 3 `other-account` |
| `test_unavailable_database_is_unknown_and_records_nothing[automatic, check]` | status query fails | exit 3; no event appended |
| `test_events_written_before_attempt_references_stay_readable_and_confirm_nothing` | a DEV-048-format completion and aborted event exist; A rolls back | A `not-changed`; the legacy target parses; its `request_id` stays empty |
| `test_reference_round_trip_and_bounds` | format | round trip with the largest `xid8`; attempt ≤ 64 characters; malformed values refused |

Updated tests: `test_recovery.py` (disconnect at commit → `not-changed`; lost acknowledgement and interrupt after commit → `recovered`; a later change → `superseded`), `test_recovery_terminal.py` (outcome lines and exit codes in all four fault combinations with every event naming this attempt; subprocess `--check` for recovered, a real rolled-back transaction id, and a malformed reference, read-only; new subprocess `--check` against a closed port → exit 3, no traceback). The pty Ctrl-C-during-commit test still passes.

**Residual.** If the client loses its connection before `COMMIT` is sent and the server does not notice (no TCP reset), the transaction stays in progress holding the account lock until the server drops the connection. `reconcile` then reports `unknown (still-in-progress)` and the operator checks later. It does not terminate other backends.

## 2. F-055: account first, also for the later write

**Defect (PO-008, disclosed in DEV-048).** `second_factor_step` locked the TOTP device or a recovery-code row, then the account (`FOR SHARE`); recovery locks the account (`FOR UPDATE`) and then replaces those rows. Also, two second-factor steps of one account could both hold `FOR SHARE` and then both `UPDATE … failed_streak`.

**Correction** (`identity/signin.py`, [f055-fix.patch](logs/f055-fix.patch)). In one transaction the step now (1) locks the account row with `FOR NO KEY UPDATE` and compares `credential_version` with the context, and only if current (2) locks and verifies the TOTP device or recovery-code row, then deletes the context, resets `failed_streak` (already covered by the account lock), creates the session and records events. A changed account consumes nothing. `FOR NO KEY UPDATE` conflicts with recovery's `FOR UPDATE`, re-enrolment's `FOR SHARE` (F-054) and another second-factor step; it does not conflict with the `FOR KEY SHARE` that inserting the session's foreign key takes. Admission (`admit_context`, `admit`) still runs before the transaction and holds no credential lock. Lock order everywhere: account → device/recovery codes → pending contexts and sessions.

**Tests** (`identity_tests/test_lock_order.py`, 7 tests; separate connections, waits observed in `pg_locks`, every join bounded to 30 s, outcomes compared by type name):

| Test | Order | Asserted |
|---|---|---|
| `test_second_factor_holding_its_factor_then_recovery_both_finish[totp, recovery-code]` | sign-in has verified its factor, then recovery starts | recovery waits; both finish (`Verified`, `Result`); recovery revokes that session (count 1); no stale session; recovered device and codes intact |
| `test_recovery_holding_its_commit_then_second_factor_is_refused[totp, recovery-code]` | recovery holds its transaction, then sign-in starts | sign-in waits, then `InvalidCredentialsError`; nothing consumed; recovered state |
| `test_two_sign_ins_with_the_same_factor_consume_it_once[totp, recovery-code]` | two contexts, same code | one `Verified`, one `InvalidCredentialsError`; one session; a recovery code used once |
| `test_two_sign_ins_with_different_recovery_codes_both_finish` | two contexts, different codes, both past the account check | second waits; both `Verified`; two sessions; two codes used; `failed_streak` 0 |

| Run | Result |
|---|---|
| Before: DEV-048 `signin.py` with the same test file ([f055-before.txt](logs/f055-before.txt); the helper parameter was renamed afterwards for ruff F811, no behaviour change) | **3 FAIL, 4 PASS**. Recovery refused with `RecoveryAbortedError` (both factors) and the second sign-in got an unhandled `OperationalError`; PostgreSQL logged three `deadlock detected` errors ([f055-before-pglog.txt](logs/f055-before-pglog.txt)). |
| After ([f055-after.txt](logs/f055-after.txt), and in the full run) | 7 PASS |

The existing I2 sign-in, admission, worker and F-054 re-enrolment tests pass unchanged with the new order.

## 3. Verification

Environment: DEV container, Docker 29, PostgreSQL 18.7 (Compose pin, container `wp004pg`), Python 3.14.6, uv 0.13.15, K1 environment from `identity_tests/k1-env.sh` with a real synthetic ring. All at `9e2abc1`.

| Check | Command (from `backend/`) | Result |
|---|---|---|
| Identity tests | `AEGIS_TEST_PG_DSN=… UV_PROJECT_ENVIRONMENT=<k1 env> uv run --no-sync pytest -v -p no:cacheprovider identity_tests --ds=apidev.identity_settings` | 228 passed (208 + 7 lock order + 12 outcomes + 1 terminal), 0 skipped ([identity-tests-local.txt](logs/identity-tests-local.txt)). Includes the PO-007 terminal, echo-fault, diagnostics canary, F-054, isolation and worker tests. |
| Migrations, downgrade refusal, dump/restore | `K1_ENV=<k1 env> PG_PORT=55433 bash identity_tests/migrations-pg.sh wp004pg` | 50 checks PASS ([migrations-pg-local.txt](logs/migrations-pg-local.txt)); plan still 18 migrations |
| Baseline | ruff, format, mypy (product and K1 environments, 110 files), backend pytest without database, schema parity rev 5, `uv lock --check`, fresh `k1-env.sh`, revision 6 draft check | all pass; 611 passed + 1 skipped (no DSN), 5 parity ([baseline-local.txt](logs/baseline-local.txt)) |
| CI | `ci`, `deploy`, `postgres-major-comparison` on `9e2abc1` | `ci` 50845856266 success (backend PostgreSQL job 156929773453: 228 identity tests, migrations PASS; PR runs 50845867441, 50845874045 success); `deploy` 50845856348: 807 ok per platform, only the F-018 gates (jobs 156929773684 amd64, 156929773159 arm64); `postgres-major-comparison` 50845856238 success |

**Not run / not applicable:** `aegisctl` and container terminal (O1); key ring reset, relay/source policy (excluded); load measurement of the serialised second-factor step; independent specialist review.
