<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 I3c corrections F-060 and F-061 (COORD-20261222-PO-006)

Findings from COORD-20261222-PO-005 against DEV-054 (`1ab71dc`). Internal and development-only,
like I3c. Rules: [ADR-034 D9](../../../../adr/ADR-034-local-identity-enrolment-and-sessions.md)
("Decision", "Operator resolution of an ambiguous attempt", "Activation"). Synthetic keys and
data only. No schema, dependency, route or O1 change.

## F-060: classify every leftover attempt before removing anything

**Defect.** `_discard_settled` handled the staging directories one by one: an attempt whose
transaction id had no status (`pg_xact_status` NULL) and no event counted as disposable and
was deleted, and a later attempt with conflicting evidence then refused the run, after the
removal (the PO's case: first attempt status `None`, second with an existing event).

**Correction** (`backend/identity/keyring_reset.py`, `_discard_settled` and
`_known_uncommitted`):

- Every other attempt is classified first, read-only, in sorted order. Removal starts only when
  all of them are known never to have committed.
- Known never committed: no `keyring-reset-completed` event for the attempt, and either no
  transaction file (the attempt stopped before its transaction's first write; the file is
  written and synced before it) or a well-formed id whose status is `aborted`.
- Everything else refuses the whole run with no change: `in progress` (`reset-in-progress`);
  a completed event, `committed` without its event, status `NULL`, an id the server refuses
  (in the future), an empty, partial or malformed transaction file, a staging path that is a
  file or a symbolic link (`ambiguous-state`); a database error (`database-error`).
- Operator resolution for an ambiguous attempt (incomplete transaction-file writes included)
  is in ADR-034 D9; nothing is deleted automatically.

## F-061: committed but unconfirmed activation

**Defect.** `activate` renamed the staging onto the ring path and then synced the parent and
removed the transaction file. A failure there was reported as `committed, not activated`
(exit 5) although the ring path had already changed.

**Correction:**

- Every failure after the commit exits 5 and names its stage (DEC-029, 2026-12-22: "keep exit 5
  … with precise stage reporting"). Before that rename (stages `validate`, `retire`, `rename`):
  `outcome: committed, not activated (<reason>; stage <stage>); run the command again`.
- From the rename on, `confirm_activation` syncs the parent, removes the attempt's transaction
  file, syncs again and reads the ring back. Any failure there (stages `sync-ring`,
  `remove-xid`, `sync-cleanup`, `read-back`) is `outcome: committed, activation not confirmed
  (<reason>; stage <stage>); run the command again` (`ResetRefusedError.unconfirmed`, `.stage`).
- The next run finds the marker key active and runs the same confirmation. It prints
  `outcome: reset <attempt> activation confirmed` if the transaction file was still there,
  otherwise `already complete`. There is no second database change, and the retired ring is
  untouched.
- Every `already complete` run now performs the confirmation as well.

## Tests (`backend/identity_tests/test_keyring_reset_corrections.py`, 22)

| Required by PO-006 | Test |
|---|---|
| Ambiguous material preserved: unknown status (real `NULL` from the server for id 3), id in the future (server error), empty file, malformed file, committed without event (a real committed transaction), each next to a real aborted attempt, **both orders** | `test_mixed_attempts_are_refused_without_any_change[<kind>-disposable-first / -ambiguous-first]` (10). The test compares every file beside and below the ring (mode and SHA-256 of contents) and the full credential, session and marker snapshot before and after the run. |
| The PO's case: no-status attempt next to an attempt with a completed event, both orders | `test_older_committed_attempt_next_to_a_disposable_one_is_refused[...]` (2) |
| Conflicting path types | `test_staging_path_that_is_not_a_directory_is_refused[file, symlink]` |
| In progress | `test_attempt_in_progress_is_refused_without_change` (an open real transaction) |
| Known rollback and safe retry | `test_known_rollbacks_are_removed_and_the_retry_is_safe` (aborted id and no transaction file; exactly one reset, recovery works), plus `test_k4_commit_not_applied_…` in `test_keyring_reset.py` |
| Operator resolution | `test_operator_resolution_of_an_ambiguous_attempt` (`--check` reports `unknown`, no event, material moved to a review directory and kept, next run resets) |
| Failure at each sync and unlink after the rename; bounded CLI output and exit; verified restart; intact quarantine; one invalidation | `test_failure_after_the_rename_is_unconfirmed_and_confirmed_once[sync-after-rename, unlink, sync-after-unlink, read-back]`. Each case runs the command's `_run`: exactly one output line naming the stage, and exit 5. The ring path holds the marker key. The retired ring is 0700 and byte-identical. Then `_run` again: exit 0 with `activation confirmed` (or `already complete` once the file had been removed), no `.reset-` files left, one marker and one version step, a third run `already complete`, and host recovery works. |
| Known pre-rename failure | `test_failure_before_the_rename_is_not_activated` (sync after the old ring was moved aside: exit 5, `not activated … stage retire`, ring path absent, recovery refused, next run `activated`) |

Against the DEV-054 sources (`keyring_reset.py`, `keyring_reset_cmd.py` from `1ab71dc`), 17 of
the 22 fail ([before-fix.txt](logs/before-fix.txt)). The 5 that pass there cover cases the old
code already handled:

- three mixed cases in which the ambiguous attempt happens to be classified first;
- the PO's event case in one of the two orders (the old result depended on the directory
  order);
- the known rollback.

## Mutation controls

`../reset/mutations.sh` now holds 16 mutations; all are caught ([mutations.txt](logs/mutations.txt)).
The new ones are:

- M13: unknown status treated as disposable.
- M14: remove while classifying (the old behaviour).
- M15: unconfirmed reported as not activated.
- M16: a re-run does not confirm.

M8 was moved to the new classification code.

## Logs

- [reset-tests.txt](logs/reset-tests.txt): corrections, reset and real dump/restore tests,
  62 passed, with the per-case notes.
- [before-fix.txt](logs/before-fix.txt): the new tests against the DEV-054 sources.
- [mutations.txt](logs/mutations.txt): 16 of 16 caught.

Full runs for DEV-057 (backend identical from `bad4a74` to the submission head):

- [identity-suite.txt](logs/identity-suite.txt): 415 passed, PostgreSQL 18 required.
- [migrations.txt](logs/migrations.txt): `migrations-pg.sh`, I1/I2/I3a/I3c PASS.
- [baseline.txt](logs/baseline.txt): ruff, format, mypy (both environments), 611 backend tests
  passed and 2 skipped (no database DSN in that run), parity, lock and contract rev6 checks.
- [probe.txt](logs/probe.txt): the DEV-053 I3c probe, PASS with its six mutations.

## Limits

- Power loss is still modelled by injected errors at named points, not by a real crash of the
  file system.
- The read-back failure is injected by replacing the loader's answer.
- O1 (`aegisctl`, container mounts) is unchanged and not built.
