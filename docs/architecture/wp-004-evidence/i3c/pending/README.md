<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-004 I3c: exact transaction records and pending activation (COORD-20261222-PO-009)

These are the findings that stayed open after COORD-20261222-PO-008, raised against DEV-057
(`bad4a74`). Like the rest of I3c, the work is internal and development-only. The rules are
in [ADR-034 D9](../../../../adr/ADR-034-local-identity-enrolment-and-sessions.md) ("Decision",
"Operator resolution", "Activation"), and the operator guidance is in design §8 step 8. Only
synthetic keys and data are used. Nothing changed in the schema (still 19 migrations), the
dependencies, the routes or O1.

## F-060: only the writer's exact bytes are a transaction id

**Defect (PO).** `XID_TEXT` accepted `123` without its LF and `123\n\n`, both as id 123. A
truncated longer id (for example `1234\n` cut to `123`) could therefore select a different,
aborted transaction. That made ambiguous material eligible for removal.

**Correction** (`backend/identity/keyring_reset.py`):

- `_write_xid` writes `f"{xid}\n"`. It checks that the reader parses those bytes back to the
  same id.
- `parse_xid_record` accepts only that exact form:
  - a decimal id without a leading zero, 1 to 20 digits, within the `xid8` range;
  - exactly one LF;
  - at most 21 bytes in total.
- `read_xid_record` reads at most 22 bytes with `O_NOFOLLOW`.
- Anything inexact refuses the whole run (`ambiguous-state`) **before** any status lookup or
  removal.

**Tests.** `test_mixed_attempts_are_refused_without_any_change` gains seven record kinds, and
each one runs in both orders next to a real aborted attempt. Each record is built from the id
of a real aborted transaction:

- no terminator;
- the prefix of a longer id;
- a double terminator;
- CRLF;
- a leading zero;
- an oversized record;
- an id beyond `xid8`.

Each case compares the following before and after the run:

- every file under the ring's parent, by mode and SHA-256;
- the credential, session and marker snapshot.

A table test (`test_only_the_exact_writer_record_is_an_id`, 15 cases) covers the parser. A
known rollback and a safe retry still pass (`test_known_rollbacks_are_removed_and_the_retry_is_safe`).

## F-061: confirming is not authorising a new loss

**Defect (PO).** `confirm_activation` removed the transaction file before the read-back.
After a read-back failure, a later run found the following:

- a marker;
- the renamed path;
- no staging;
- no record;
- a ring that still did not load.

That run chose a **new** reset, so the ordinary "run the command again" could revoke
everything a second time.

**Correction:**

- The order is now sync, **read-back**, remove record, sync. The record stays as the pending
  state until a read-back succeeds.
- `_decide` adds the action `confirm`. It applies when the newest marker's record is present,
  its staging is gone, and the ring does not read back as the marker key. Such a run only
  retries the confirmation:
  - it exits 5 at stage `read-back` again;
  - no attempt, marker, version step, file or quarantine change.
- The separate **confirmed-loss path** is `--declare-lost <attempt>`:
  - It must name exactly the pending attempt (`not-pending` otherwise), and the ring must not
    read back (`ring-usable` otherwise).
  - It moves the record to `.<ring>.lost-<attempt>.xid` as evidence, then performs one new
    reset. The output gains `declared lost: <attempt>`.
  - Limit: if that new reset then rolls back, the loss declaration stays applied, and the next
    run needs no declaration.

**Tests** (`backend/identity_tests/test_keyring_reset_pending.py`):

| Required by PO-009 | Test |
|---|---|
| Continuing unreadability across two independent command processes, then readability restored | `test_unreadable_ring_stays_pending_across_processes_then_confirms` |
| Declaration needed; a wrong attempt or no declaration changes nothing; exactly one more reset after the declaration | `test_declared_loss_is_the_only_way_to_a_new_reset` |
| A declaration without a pending activation, or with a readable ring, is refused | `test_declaration_without_a_pending_activation_changes_nothing` |
| Four post-rename stages, pre-rename failure | `test_failure_after_the_rename_is_unconfirmed_and_confirmed_once[...]` and `test_failure_before_the_rename_is_not_activated` (corrections file; read-back now ends in `activation confirmed`) |
| Restore cases | `test_keyring_reset_restore.py` (5, real `pg_dump`/`pg_restore`) |

How the process test works:

- Process 1 runs the real command on a pseudo-terminal. A driver makes the new key unreadable
  at the moment of the rename.
- Processes 2 and 3 are plain command processes, run while the ring stays unreadable. Each
  must print the same single outcome line, `outcome: committed, activation not confirmed
  (ambiguous-state; stage read-back); run the command again`, and exit 5, with no file,
  marker or version change.
- The test then restores the key from its own copy. Process 4 must print `activation
  confirmed`, and process 5 must print `already complete`.
- Throughout, the quarantined ring must stay unchanged, there must be exactly one marker and
  one version step, and host recovery must work at the end.

## Evidence

| Log | Content |
|---|---|
| [before-fix.txt](logs/before-fix.txt) | New and changed tests against the DEV-057 sources: 27 failed and 27 passed. The failures are 15 parser cases (no such function), 3 pending tests, 8 inexact-record cases (4 kinds × 2 orders: the old reader treated them as disposable) and the read-back stage. Leading zero, oversized and out-of-range records were already refused. |
| [reset-tests.txt](logs/reset-tests.txt) | Reset, corrections, pending and restore tests: 94 passed, with per-case notes. |
| [mutations.txt](logs/mutations.txt) | 20 of 20 caught. The new ones are M17 (lenient record), M18 (record removed before read-back), M19 (pending ignored) and M20 (loss without declaration). |
| [identity-suite.txt](logs/identity-suite.txt) | 447 passed, PostgreSQL required. |
| [migrations.txt](logs/migrations.txt) | `migrations-pg.sh`: PASS, 19 migrations, matching-client dump and restore. |
| [probe.txt](logs/probe.txt) | DEV-053 I3c probe: PASS. |
| [baseline.txt](logs/baseline.txt) | At `36f6938`: ruff, format, mypy in both environments, backend 611 passed and 2 skipped (no database DSN), parity, lock, k1-env and revision 6 checks. |

## Limits

- Unreadability is simulated by overwriting the key file with non-key bytes, and readability is
  restored from the test's own copy. There is no faulty storage device and no real power loss.
- O1 is not built: no `aegisctl` wrapper, containers or UID 10001.
