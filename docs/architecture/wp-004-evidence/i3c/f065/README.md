<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# F-065: a loss declaration that fails part-way (COORD-20261222-PO-012)

**Finding.** `_record_loss` renamed the pending transaction record to
`.<ring>.lost-<attempt>.xid` before the parent sync and before the replacement's staging.
A later failure was reported as `outcome: not changed`, and the repeated
`--declare-lost <attempt>` was refused with `not-pending`. A run without the declaration
would also have started an undeclared reset.

## Correction (`backend/identity/keyring_reset.py`, `keyring_reset_cmd.py`)

**Declaration state.** For the newest marker's attempt it is read from disk:

| State | Files on disk |
|---|---|
| `pending` | only `.<ring>.reset-<attempt>.xid` |
| `declared` | only `.<ring>.lost-<attempt>.xid` |
| neither | no record |
| both, or a record that is not a regular file | refused with `ambiguous-state` |

**Outcomes.** The filesystem and the credentials are reported separately. A failure after
the rename and before the replacement's commit gives exit 4:

```
outcome: declaration recorded, credentials not changed (<reason>; stage declare-sync|stage|commit)
declared lost: <attempt> (record kept as .<ring>.lost-<attempt>.xid[, not yet synced])
Repeat the same command to continue: --declare-lost <attempt>
```

`keyring-reset-aborted` is still written, because the database did not change. A failed
rename (the record is still pending) stays `not changed`.

**Restart.** It is always the same command, `--declare-lost <attempt>`, from any process:

- **pending** (the rename failed, or a crash undid an unsynced rename): the run records the
  declaration again.
- **declared, no replacement marker:** the run continues exactly one replacement, without a
  second rename, and reports `(declaration recorded by an earlier run)`.
  - A run without the declaration is refused with `declared-lost` (exit 4) and starts no reset.
  - A run that names another attempt is refused with `not-pending` (exit 4).
- **The replacement committed:** recognised because the previous completed event is the
  declared attempt and its lost record exists. The command only resumes that replacement
  (`activated`, `activation confirmed`, `already complete`). It never commits a third reset.
- **A declared attempt whose ring reads back with its own key** (restored by hand): refused
  with `ambiguous-state`. The operator decides.

**DEC-029 (PO-011).** Before the confirmation prompt, `--declare-lost` shows:

- the attempt;
- the name of the kept record;
- that the replacement revokes every credential again;
- that the ring now in place is retired for the backup review.

The lost record is kept through the replacement. The record has no automatic removal, and
explicit audited disposal is not implemented: it needs a retention rule (open, see Limits).

## Evidence

| Check | Result |
|---|---|
| [declaration-tests.txt](logs/declaration-tests.txt): `identity_tests/test_keyring_reset_declaration.py` (11) and `test_keyring_reset_pending.py` (18) | 29 passed. Details below the table |
| [mutations.txt](logs/mutations.txt): `i3c/reset/mutations.sh` | 26/26 caught |
| [suites.txt](logs/suites.txt) | identity suite: 458 passed, including the real paired and mismatched dump/restore. `migrations-pg.sh`: 62 PASS, 0 FAIL |

**Declaration tests.** Every failure is injected in a real command process on a
pseudo-terminal, and every repetition runs in a fresh process.

- **Error injections**, each giving exit 4 with the exact three lines:
  - an OSError right after the rename (before its sync);
  - an OSError after the staging;
  - an exception inside the replacement's transaction (after the transaction record, and
    before the commit; rolled back).
- **SIGKILL injections:**
  - after the rename, kept or undone (record renamed back, as a crash that lost the unsynced
    rename);
  - after its sync;
  - after the staging;
  - before the commit;
  - after the replacement's commit (only resumed).
- **Checked after every injection:**
  - the lost record is byte-identical to the transaction record;
  - one marker, and one `credential_version` step (no second revocation);
  - a plain run and a run naming another attempt are refused and change no file;
  - the same command performs exactly one replacement: 2 markers, +2 versions, the ring
    reads back, the declared ring is retired, no staging is left;
  - a further repeat, with or without the declaration, reports `already complete` and changes
    no file;
  - host recovery works.

**New mutations.** Each is caught:

| Mutation | Change |
|---|---|
| M21 | a plain run resets after a declaration |
| M22 | the declaration is reported as `not changed` |
| M23 | the repeat is refused |
| M24 | an unsynced rename is not reported |
| M25 | the repeat after the replacement is not recognised |
| M26 | the lost record is not kept |

M19/M20 were re-anchored to the new code.

## Limits

- Exit 4 is a new exit code of the isolated command. It is listed for PO review with the
  output lines above.
- Disposal of `.lost-*.xid` and `.retired-*` needs a PO retention rule; I3c only keeps them.
- Isolated profile only. There is no operator wiring (O1).
