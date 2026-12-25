# WP-004 I3c: key ring reset and recovery guard (DEV-054)

Assignment: COORD-20261222-PO-002 (second commit), decision DEC-029 (I3c). Internal and
development-only: the identity package is outside the product image and the product URLs.
Rules: [ADR-034 D9 "I3c implemented"](../../../../adr/ADR-034-local-identity-enrolment-and-sessions.md)
and D10 (marker retention). Synthetic keys and data only.

## What was built

| Part | File |
|---|---|
| Reset service (assess, prepare, stage, commit, activate, reconcile, abort) | `backend/identity/keyring_reset.py` |
| Host terminal command, `--check <attempt>.<xid>` | `backend/identity/keyring_reset_cmd.py` |
| Recovery guard `keyring-reset-incomplete` (prepare and inside the commit) | `backend/identity/recovery.py` |
| Event actions `keyring-reset-completed` / `keyring-reset-aborted` | `backend/identity/models.py`, `backend/identity/migrations/0004_keyring_reset_events.py` |
| Tests on the real code (35) | `backend/identity_tests/test_keyring_reset.py` |
| Real `pg_dump`/`pg_restore` inside the server's container (5) | `backend/identity_tests/test_keyring_reset_restore.py` |
| Migration evidence (19 migrations, 62 checks) | `backend/identity_tests/migrations-pg.sh` |
| Mutation controls (12 here; 16 since F-060/F-061; 20 since PO-009) | `mutations.sh` (this folder) |

Command outcomes and exit codes: 0 reset, activated or already complete; 1 not changed
(`keyring-reset-aborted` with the reason class); 2 usage; 3 unknown (`--check` first);
5 committed but not activated or not confirmed (run again; the output names the stage, F-061,
see [corrections](../corrections/README.md); an unreadable ring stays pending until it reads
back or the operator runs `--declare-lost <attempt>`, see [pending](../pending/README.md)).

## PO-002 proof map

| Required | Test (in `test_keyring_reset.py` unless noted) |
|---|---|
| K1 usable ring refused, nothing changes | `test_k1_usable_ring_is_refused_and_nothing_changes` |
| K2 missing ring: fail closed, reset, no way in, host recovery | `test_k2_missing_ring_fails_closed_then_reset_and_host_recovery` |
| K3 interruption at every point, restart, resume | `test_k3_interruption_fails_closed_and_resume_completes[staged, xid-recorded, before-commit, committed, retired]`, `test_k3_interruption_after_activation_needs_nothing_more` |
| K4 unknown commit, reconciliation | `test_k4_unknown_commit_is_reconciled_then_resumed_once`, `test_k4_commit_not_applied_reconciles_as_not_changed_and_retry_starts_over` |
| K5 mismatched ring, quarantine | `test_k5_mismatched_ring_fails_closed_and_is_quarantined_by_the_reset` (retired ring 0700, still present after recovery) |
| K7 concurrent sign-in, lock order | `test_k7_*` (3) |
| **K8 refuses with no writes** | `test_k8_recovery_between_commit_and_activation_is_refused_with_no_writes`, `test_k8_guard_is_rechecked_inside_the_recovery_transaction`, `test_k8_recovery_prepared_before_the_reset_is_refused_at_commit` (all compare a full snapshot before and after) |
| K9 stale worker | `test_k9_stale_worker_with_the_old_ring_cannot_sign_in` |
| K10 second run | `test_k10_second_run_after_completion_changes_nothing` |
| Invalid staging | `test_invalid_staging_is_refused_without_further_change[truncated, group-readable, extra-file, other-key, symlink]` |
| Wrong active key | `test_wrong_active_key_is_refused_by_reset_and_recovery` |
| Overlapping resets and recovery | `test_overlapping_resets_are_refused` (file lock, advisory lock), K7, K8 |
| Clock skew | `test_marker_order_is_insertion_order_not_wall_clock` |
| Audit retention | `test_marker_removed_while_activation_is_pending_is_refused`, `test_staging_of_an_older_committed_reset_is_refused` |
| fsync and rename failures | `test_fsync_failure_before_the_commit_is_a_known_no_change[file, directory]`, `test_rename_failure_at_activation_is_reported_and_resumed_once` |
| No duplicate invalidation | `assert_reset_state` in K2, K3, K4 and the rename test: exactly one marker and exactly one `credential_version` step per account after a resume |
| Exclusive maintenance, confirmation, terminal | `test_another_client_connection_refuses_the_reset`, `test_wrong_confirmation_is_refused`, `test_terminal_command_resets_and_ctrl_c_changes_nothing` |
| Paired and mismatched real dump/restore, matching client | `test_keyring_reset_restore.py`: client = server major (18), paired restore undoes a reset, old database with new ring and new database with old ring both fail closed until a reset, restore taken between commit and activation |
| Migration graph 19, fresh and upgrade, rollback boundary | `migrations-pg.sh` ([log](logs/migrations-pg.txt)) |

The DEV-053 discovery probe stays as evidence; its K8 scenario now asserts the real guard
(it previously demonstrated the unguarded behaviour) ([log](logs/discovery-probe.txt)).

## Logs

- [reset-tests.txt](logs/reset-tests.txt): 40 passed, with the K2/K3 status sets
  (after a reset, the correct password still opens a second-factor context, 200, but no
  factor exists: every second step is refused and no session is created).
- [mutations.txt](logs/mutations.txt): 12 of 12 mutations caught.
- [migrations-pg.txt](logs/migrations-pg.txt): 62 checks PASS.
- [discovery-probe.txt](logs/discovery-probe.txt): probe 20/20, 6 of 6 mutations caught.
- [identity-suite.txt](logs/identity-suite.txt): full identity suite, 389 passed.

## Reproduce (from `backend/`)

```sh
bash identity_tests/k1-env.sh /tmp/idk1
export UV_PROJECT_ENVIRONMENT=/tmp/idk1 AEGIS_TEST_PG_DSN="host=127.0.0.1 port=<port> user=postgres password=<pw> dbname=postgres"
AEGIS_TEST_PG_CONTAINER=<pg container> uv run --no-sync pytest -v identity_tests/test_keyring_reset.py identity_tests/test_keyring_reset_restore.py --ds=apidev.identity_settings
bash ../docs/architecture/wp-004-evidence/i3c/reset/mutations.sh
K1_ENV=/tmp/idk1 PG_PORT=<port> bash identity_tests/migrations-pg.sh <pg container>
```

## Limits (not verified here)

- The `aegisctl identity keyring reset` wrapper, root-owned key creation for UID 10001,
  container bind mounts and installer integration (O1).
- Maintenance is checked as "no other client connection to this database"; the stop of web
  and worker containers itself belongs to O1.
- Power loss is modelled as interruption at named points (`hook`) and injected `fsync`/`rename`
  errors, not as a real crash of the file system.
- No event deletion exists yet; the retention rule (never delete the newest
  `keyring-reset-completed` event) binds whoever implements it (ADR-034 D10).
