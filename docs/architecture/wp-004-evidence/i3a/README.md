# WP-004 I3a: internal host emergency recovery (DEV-047)

| Field | Value |
|---|---|
| Assignment | [COORD-20261221-PO-006](../../../../project/AGENT_COORDINATION.md#coord-20261221-po-006--wp-004-internal-host-recovery): I3a, a development-only host command and service for existing-account recovery and new-administrator recovery when no account is usable (ADR-034 D9/D10; design AC-42 to AC-44, AC-48, AC-49) |
| Base | PO commit `75758f8` merged as `99b9faf` |
| Tested revision | `a3579df755cc2b9bd380e100fe42a9eaba3dc51ef464c0c51fb78345ba8ece15` (diff: `git diff 99b9faf a3579df`, 9 files). `ffad928` was the first tested revision; `a3579df` adds only a test timing fix (section 4). |
| Scope | Internal package `backend/identity` and its tests, `migrations-pg.sh`, one CI step rename and `K1_ENV`. No product setting, runtime dependency, lockfile, product route, image, installer, `aegisctl` or contract change. K1 stays in the separate hash-locked test environment. |
| Schema change for PO review | **Yes, one: `identity.0003_host_recovery_events`** (section 2). |
| Status | Ready for PO review. Not accepted. |

## 1. What was built

**Service `identity/recovery.py`** (no request, proxy, client address or admission involved):

- `prepare(username, new_admin=False, display_name=None)` checks the target and loads the K1 ring before anything is asked or shown.
  - Existing account: it must exist and be active (`unknown-account`, `account-inactive`).
  - New administrator: enrolment must be completed (`setup-open`), no account may be usable (`usable-admin-exists`), and the username must be valid and free (`invalid-username`, `username-taken`). An account is **usable** when it is active, not marked `needs_reenrolment`, and has an active TOTP device.
  - No ring, or a corrupt one: `key-ring-unavailable`.
  - It generates a new 160-bit TOTP secret and ten recovery codes in memory. Their fields are excluded from `repr`.
- `set_password(p, first, second)`: the two entries must match (`password-mismatch`), and the D3 policy applies (12 to 256 characters and the Django validators; otherwise `password-policy`).
- `verify_code(p, code)`: a current code from the new secret, ±1 step. The step is kept and becomes the device's `last_step`, so the confirmation code cannot be used again to sign in.
- `commit(p)` runs **one transaction**:
  1. It locks the account `FOR UPDATE` and refuses with `account-changed` if `credential_version` differs from the one read in `prepare`. For a new administrator it locks the enrolment state row and repeats every `prepare` check under that lock.
  2. It replaces the password hash, clears `needs_reenrolment` and `failed_streak`, and increments `credential_version`.
  3. It deletes every TOTP device, including any pending re-enrolment device, and creates one active device sealed with the current K1 key.
  4. It replaces the recovery-code digests.
  5. It deletes every session registry row together with its Django session, and every pending second-factor context of the account.
  6. It records `host-recovery-completed` with actor `host`, target `<account id>:sessions=<n>` and outcome `changed`.

  Any exception rolls back all six steps. A key ring failure maps to `key-ring-unavailable`. Database and audit failures map to `database-error`. `KeyboardInterrupt` propagates after the rollback.
- `abort(reason)` records `host-recovery-aborted`, on a best-effort basis, with only the bounded reason class as target. Any reason outside the fixed list is recorded as `database-error`.

**Host command `python -m identity.recover <username> [--new-admin] [--display-name NAME]`** (`identity/recover.py`):

- It refuses unless stdin and stdout are terminals (`no-terminal`).
- It asks for the password twice with `getpass` (echo off), then shows the secret and the `otpauth://` URI once and accepts up to three code attempts.
- It shows the ten codes once and asks the operator to store them and press Enter. Only then does it commit.
- Ctrl-C or Ctrl-D at any prompt gives `interrupted`.
- It prints `outcome: changed (sessions revoked: N)` and exits 0, or prints `outcome: not changed (<reason>)` and exits 1.
- Nothing secret is taken from argv or the environment. Like `identity.enrol`, the command is development-only: settings `apidev.identity_settings`, ring directory `AEGIS_IDENTITY_KEYRING_DIR`.
- The wording differs from design §8 step 4 ("outcome: recovered; sessions revoked at commit: N"). The wording for operators is set with O1.

## 2. Schema change: `identity.0003_host_recovery_events` (PO decision needed)

The D9 and D10 event names `host-recovery-completed` and `host-recovery-aborted` were not in the I2 event-action set. The database enforces that set with the check constraint `identity_event_action_bounded`, so recording either event needs a schema change.

- **What 0003 does:** it widens the enumeration by two values. It removes the check constraint, updates the field choices, and adds the constraint back with the larger set. It creates no table or column and is expand-safe. With it, the planned first identity release lists **18** migrations.
- **Reversal:** 0003 can be reversed while no host-recovery event exists (shown in `migrations-pg.sh`). Once such an event exists, PostgreSQL refuses to re-add the narrower constraint. This is the same property `0002` has for I2 events.
- **Why not done differently:** the D10 event names were already approved. Alternatives were recording an existing action (misleading), or folding the values into `0002` (that changes a migration the PO reviewed). Both are worse.
- The PO asked for schema changes to be submitted for review first. The change is implemented on the branch only, and nothing is integrated, so it can be withdrawn or reshaped. The options are listed in section 7.

## 3. Acceptance mapping (PO-006 cases)

All tests use synthetic data: PostgreSQL 18.7 (the Compose pin), a real K1 ring in private files (directory 0700, files 0600), and `cryptography` 51.0.1 from the hash-locked K1 environment.

| PO-006 case / AC | Test (in `backend/identity_tests/`) | Result |
|---|---|---|
| Success, existing account; old password, TOTP and recovery codes refused; new ones work; one-time new code (AC-42, AC-48) | `test_recovery.py::test_recovery_replaces_everything_and_revokes_every_session`: two live sessions and one pending context. After the commit the sessions answer 401 and their Django rows are gone (checked by key). The context is refused. Old password: 401. Old TOTP and old recovery code: refused. The new password plus a new TOTP code signs in. A new recovery code works once and is then refused. `credential_version` +1. One event `sessions=2`. | PASS |
| Replay | `test_the_confirmation_code_cannot_be_replayed_at_sign_in` (the confirmation step is stored as `last_step`) | PASS |
| No admission, proxy or client-address dependency | `test_recovery_needs_no_admission_slot_and_no_client_address`: address, account and overflow budgets spent; recovery still completes and leaves the admission rows unchanged | PASS |
| New administrator only when none is usable (AC-49) | `test_new_admin_only_when_no_account_is_usable`, `test_new_admin_is_refused_while_setup_is_open`, `test_new_admin_rechecks_under_the_lock` (an account becomes usable between `prepare` and `commit`: refused) | PASS |
| Abort changes nothing (wrong code, password mismatch or policy, unknown account, missing ring, corrupt marker) (AC-43) | `test_aborted_recovery_changes_nothing[...]`, six cases: snapshot of account, devices, codes, sessions, contexts and events unchanged, apart from one `host-recovery-aborted` with the reason class | PASS |
| Database or audit failure, and interruption inside the transaction | `test_failure_inside_the_transaction_rolls_everything_back[audit, database, interrupt]`: the failure is injected after every write but before the commit; nothing changes, and the sessions still work | PASS |
| Stale second run | `test_a_second_run_on_a_changed_account_is_refused` (`account-changed`) | PASS |
| Bounded abort event | `test_abort_reason_is_bounded_and_the_event_failure_is_contained` | PASS |
| Concurrent sign-in (D5/D9 in-flight rule) | `test_sign_in_holding_the_credential_check_is_revoked_by_the_later_commit`: a sign-in holds `FOR SHARE`, recovery waits, then revokes the new session at its commit. `test_sign_in_that_verified_before_the_commit_cannot_finish_after_it`: the context is refused. | PASS |
| Concurrent re-enrolment | `test_reenrolment_in_progress_is_cancelled_by_recovery`: the pending device is deleted, the confirmation answers 401, and the new device is the only device | PASS |
| Stale context refused across workers | `test_workers.py::test_host_recovery_revokes_sessions_and_contexts_on_every_worker`: gunicorn with two workers; a session and a pending context created through both; after recovery each worker answers 401 for the session and refuses the context | PASS |
| No secrets in logs, events or stored plaintext (AC-44) | `test_recovery_secrets_appear_nowhere`: password, secret (base32 and raw), URI and the ten codes are absent from captured logs (DEBUG), every identity and session table as text, and `repr` | PASS |
| Pseudo-terminal: no echo, nothing in argv or environment (AC-42, AC-44) | `test_recovery_terminal.py`: `pty.fork` and `execve` of `python -m identity.recover`, sampling `/proc/<pid>/cmdline` and `environ` while the command waits at each prompt. Cases: existing account (secret read from the transcript, code computed, the ten codes checked against the stored digests), new administrator, five early endings (mismatch, three wrong codes, Ctrl-C at the password, Ctrl-D at the code, Ctrl-C before the commit: all `not changed` and database unchanged), missing ring (no prompt shown), no terminal | 9 PASS |
| Migration, reversal and recovery as `aegis_app` | `migrations-pg.sh` (now needs `K1_ENV`): plan 18, fresh install, baseline → I1 → I2 → I3a, 0003 reversed (a host-recovery action is then refused by the constraint) and re-applied with events kept, recovery committed as `aegis_app` with a real ring (`credential_version` 2, new password, one event), dump and restore | 40 PASS |
| Retest of I1/I2, isolation, contract parity | full identity suite (186), backend pytest without database (product isolation test included), schema parity (revision 5), revision 6 draft check | PASS |

## 4. Verification

| Check | Where | Result |
|---|---|---|
| Identity tests (186 = 155 of DEV-046 + 21 service + 9 terminal + 1 two-worker) | local, PostgreSQL 18.7, Python 3.14.6, K1 environment: [identity-tests-local.txt](logs/identity-tests-local.txt); CI: [ci-backend-postgres.txt](logs/ci-backend-postgres.txt) | 186 passed (both) |
| `migrations-pg.sh` | local [migrations-pg-local.txt](logs/migrations-pg-local.txt), plan [planned-manifest.json](logs/planned-manifest.json); CI (same extract) | 40 PASS, summary "PASS (I1, I2 and I3a)" (both) |
| ruff, format (106 files), mypy (product and K1 environments, 105 files), backend pytest without database, schema parity, `uv lock --check`, fresh `k1-env.sh`, revision 6 draft check | local [baseline-local.txt](logs/baseline-local.txt); CI | clean; 611 passed + 1 skipped (no DSN); 5 passed; draft check PASS |

**Window-boundary flake and fix.** At `ffad928` the push `ci` run 50787614627 was green, but the pull-request `ci` run 50787622618 (job 156729555700) failed one I2 test, `test_workers.py::test_two_workers_share_sessions_revocation_and_the_admission_bound`, with 18 started verifications instead of 10 ([excerpt](logs/ci-pr-window-flake.txt)). Its server started at 11:14:55 UTC, and the 40-request attack crossed the aligned window boundary at 11:15:00, so the second window legitimately allowed more starts. That is the designed behaviour (D6 aligned 15-minute windows), not an admission defect. Commit `a3579df` makes the test wait for the next window when fewer than 30 seconds remain; nothing else changed. Identity tests were re-run locally (186 passed) and in all CI runs below.

CI at the tested revision `a3579df`:

- `ci` push run [50792334813](https://github.com/Patgart/AEGIS/actions/runs/50792334813) and pull-request runs 50792340976 and 50792344475: success. The backend PostgreSQL job of the push run (156745600401) ran the draft check (PASS), the identity tests (186 passed), mypy with K1 (105 files) and `migrations-pg.sh` (40 PASS).
- All eight `ci` jobs succeeded (backend checks, secret scan, frontend checks, K1 probe and K1 runtime image probe on amd64 and arm64).
- `deploy` push run [50792334708](https://github.com/Patgart/AEGIS/actions/runs/50792334708): 807 ok per platform (amd64 job 156745598462, arm64 job 156745598962); the pull-request deploy runs 50792340948 and 50792344419 show the same. The only mismatches are the F-018 official-image gates in `90-sbom-and-scan` (`image-db.grype`, `image-proxy.grype`), so both jobs conclude failure, as on every head since F-018. This increment changes no image input.
- `postgres-major-comparison` push run [50792334693](https://github.com/Patgart/AEGIS/actions/runs/50792334693): success on both platforms.
- At `ffad928`: ci 50787614627 success, deploy 50787614642 807 ok per platform with only the F-018 gates, PG19 50787614776 success.

**How to reproduce** (from `backend/`, uv 0.13.15, a disposable PostgreSQL 18.7 container):

```sh
bash identity_tests/k1-env.sh /tmp/idk1
export UV_PROJECT_ENVIRONMENT=/tmp/idk1 AEGIS_TEST_PG_DSN='host=127.0.0.1 port=<port> user=postgres password=<synthetic> dbname=postgres'
uv run --no-sync pytest -v -p no:cacheprovider identity_tests --ds=apidev.identity_settings
K1_ENV=/tmp/idk1 PG_PORT=<port> bash identity_tests/migrations-pg.sh <pg container>
```

Do not run two identity test runs at the same time: they share the test database.

## 5. Not run or not applicable

- **`aegisctl identity recover`, the one-off container and terminal attachment (O1):** excluded by PO-006. The command runs on the development host only.
- **Shell history:** no shell is involved. The password is never in argv, which the pseudo-terminal test checks. History is relevant only with the `aegisctl` wrapper (O1).
- **Key ring reset and rotation, relay and admin source policy repair (rest of I3 and O1):** excluded. A missing or corrupt ring is covered only as an abort.
- **Caddy, proxy, deployment suite sections 39, 67 and 71:** not applicable (no route, no image change).
- **Specialist security review and load measurement:** not done.

No test was skipped or failed at the tested revision `a3579df`, apart from the single backend test that is skipped without a DSN, as in every earlier run.

## 6. Residual risks

- Recovery displays the TOTP secret and codes on the operator's terminal. Terminal scrollback and screen recording are outside the application's control; operator documentation (O1) must say so.
- `abort` is best-effort. If the database is unreachable, no aborted event is recorded. The terminal outcome line is then the only trace.
- A concurrent sign-in holding `FOR SHARE` delays the recovery commit for as long as it holds the lock (bounded by the request).
- 0003 is one-way once a host-recovery event exists (section 2).

## 7. Decisions needed from the PO

1. **Approve `identity.0003_host_recovery_events`** (event-action enumeration +2, expand-safe, 18 planned migrations). The alternatives are a different shape (for example, folding it into a single identity migration before the first release), or withholding recovery events until WP-006.
2. **Reversal property:** accept that 0003 cannot be reversed once a host-recovery event exists (same as 0002).
3. **Outcome wording:** keep `outcome: changed (sessions revoked: N)` for the internal command and set the operator wording with O1, or align it now with design §8.
