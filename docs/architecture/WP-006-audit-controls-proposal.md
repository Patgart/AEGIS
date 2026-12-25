<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-006 — Audit controls proposal (COORD-20261222-PO-007)

| Field | Value |
|---|---|
| Status | **Proposal** (DEV, 2026-12-22). Design only: no schema, storage, cryptography, key design, dependency or implementation is approved or built. |
| Assignment | [COORD-20261222-PO-007](../../project/AGENT_COORDINATION.md#coord-20261222-po-007--independent-design-and-inventory-work), WP-006 part |
| Inputs | [Audit inventory](WP-006-audit-inventory.md) (DEV-056, gaps G1–G8), DEC-030 PO disposition of P1–P4 (2026-12-22), ADR-034 D10, ADR-018 item 9 (DEC-030-e), F-062 |
| Requirements | ADM-019, ADM-021, NFR-011, SEC-001/002/003 |

## 1. Starting point (verified)

- **The event table.** One table, `identity_securityevent`, has seven columns: `occurred_at`,
  `actor`, `action`, `target`, `outcome`, `client_address` and `request_id`. It holds 19
  actions, 18 of which have a producer ([generated inventory](wp-006-evidence/inventory.md)).
- **Write modes.** Success events are written in the transaction of the change they record.
  Since F-062 this includes `sign-in-password-verified`. Refusal and failure events are best
  effort (F-048).
- **The application role can alter events.** `aegis_app` has full DML on the table:
  `migrations-pg.sh` asserts DML on every identity table (G3).
- **No deletion exists.** The 90-day retention has no job (G5).
- **References versus row assertions.** The inventory checker now separates them. Rows are
  verified field by field only for `sign-in-password-verified`, `sign-in-completed`,
  `sign-in-failed` and `session-signed-out` (`test_signin_audit.py`). The other 14 produced
  actions have only test references ([check log](wp-006-evidence/logs/check-inventory.txt)).

## 2. Extension or replacement (P4)

| | Extend `identity_securityevent` additively | Replace it by a new audit store |
|---|---|---|
| History | Kept in place; reset marker (ADR-034 D10) and R15 evidence keep their ids | Must be copied; ids change unless preserved explicitly; marker and R15 readers must switch at the same time |
| Schema change | New nullable columns plus a constraint set, one reversible migration; old rows keep `actor` text | New tables, a copy migration, a compatibility view or dual write during the switch |
| Rollback | Drop the new columns or constraints (data written into them is lost, history intact) | Copy back or keep both tables; risk of split history |
| Restricted alteration | Same table: needs the grant change of §3 (G3) | New table can start with the right grants; old table still needs them until dropped |
| Restore | One table in the dump as today | Both tables during the transition; restore of an older dump must be detected |
| Recommendation | **Preferred** (DEC-030 P4: additive evolution preserving history and reset references) | Only if a later decision needs a different storage engine or a separate database |

Proposed additive columns:

- `actor_kind` (`user`, `service_account`, `host`, `anonymous`, `system`) and `actor_id`
  (stable identifier, see P2);
- `subject_kind` and `subject_id` (the affected principal or object, instead of free text in
  `target` for new producers);
- `sequence` (a monotonic `bigserial`, equal to `id` for old rows);
- an optional `retention_class`.

`target` stays for existing producers. No token material, username, password, code or user
agent, as today.

## 3. Controls per gap

### G3: restricted alteration and least privilege

- Revoke `UPDATE`, `DELETE` and `TRUNCATE` on the event table from `aegis_app`, and keep
  `INSERT` and `SELECT`. With row-level security deferred (DEC-030-g), a column-level grant is
  enough: the application never updates events today. The inventory checker proves the code
  has no update or delete.
- Add a separate owner-only maintenance role (`aegis_audit_maint`, `NOLOGIN`, used by the
  host retention command through `SET ROLE` under the installer's maintenance identity). It is
  the only role allowed to delete, and only through a `SECURITY DEFINER` function that applies
  the retention rule of §3 G5. Direct `DELETE` is not granted.
- Migrations run as the owner, as today (WP-002 principals).
- **Tests:** as `aegis_app`, an `UPDATE`, `DELETE` and `TRUNCATE` on the table each fail with
  `insufficient_privilege`, and `INSERT` works. A retention call as `aegis_app` fails. A
  retention call through the maintenance role deletes only eligible rows. The
  migration-evidence script asserts the grants after upgrade and after restore.
- **Not proposed here:** hash chaining or signatures (the cryptography and key design belongs
  to DEC-031, not approved). The proposal must not depend on them.

### G4 and P1: operator attribution

- Host actions keep the actor kind `host` (P1).
- `actor_id` records the trusted local invoker. That is the kernel's audit login uid
  (`/proc/self/loginuid`, set at login and not changeable by an unprivileged process), as
  `uid:<n>`, or the installer's own identity where `aegisctl` runs a recorded installer step.
- An unset login uid (`4294967295`) or an unreadable one is recorded explicitly as
  `uid:unknown`. A shared account stays its uid; the operator documentation says so.
- No environment variable (`SUDO_USER`, `USER`, `LOGNAME`) is used. These are
  self-asserted (P1).
- **Tests:** synthetic `/proc` values through an injected reader: known uid; unset; unreadable;
  an environment variable set to a different name, which is ignored.

### P2 and P3: principal format

- `actor_kind` plus a stable `actor_id`: an account UUID; a service-account UUID; `uid:<n>` or
  `installer:<installation id>` for the host; empty for `anonymous` (P2). No token prefix or
  digest.
- `anonymous` stays the actor before authentication. A failed sign-in never names an account
  as actor; the account may appear as subject (`account:<id>`), as today (P3).
- **Tests:** WP-005 service-account and user principals with the same UUID value in different
  kinds stay distinct. A failed sign-in row has `actor_kind = anonymous`.

### G1: unavailable identity and denied reads

- Do not log one event per 503 or per 403 `source-not-allowed`.
- Record **state transitions**: identity becomes unavailable or available, with the readiness
  reason class (key ring, relay configuration), as one `system` event per transition and
  process. Counts go to bounded metrics.
- Denied data reads follow DEC-030-e: metrics plus sampled, sanitised events (at most N per
  principal and minute; N to be fixed with the WP-008 metrics).
- `identity-unavailable` then gets a producer (the readiness transition), or is removed from
  the enumeration in the same migration.
- **Tests:** two consecutive unavailable requests give one transition event. Recovery of the
  ring gives one `available` event. The sampling limit holds under a burst.

### G5: retention, retention marker, access and export

- **Retention job.** A host command, later a scheduled job under WP-008, deletes events older
  than 90 days in bounded batches through the maintenance function (§3 G3).
- **Pinned events.** The job never deletes:
  - the newest `keyring-reset-completed` event (ADR-034 D10);
  - the single `enrolment-completed` event (R15 evidence, WP-005 §8.1);
  - events referenced by an open recovery or reset attempt.
- **Summary event.** Each run records one `system` event `audit-retention-applied` with counts
  per action class.
- **Access.** `audit.view` (WP-005, organisation scope only) for reading; export with the same
  exclusions and a row limit, audited as `audit-exported`.
- **Restore tests**, on real `pg_dump`/`pg_restore` with matching client versions, as in
  `test_keyring_reset_restore.py`:
  - a dump taken before and restored after a retention run keeps the pinned events, and the
    reset guard and the R15 rule give the same answers;
  - a retention run on a restored older dump never deletes the marker;
  - grants are restored as designed (G3);
  - the `sequence` column continues after restore (no reuse of ids).

### G6: WP-005 producers

- Every role, binding, membership, group, service-account and token lifecycle change, refusals
  included, writes an event in the same transaction as the change (success) or best effort
  (refusal), as DEC-030-e and ADR-018 item 9 require.
- Subject is the affected principal or object; no token secret or digest is recorded.
- **Tests:** one row assertion per action with all columns, like `test_signin_audit.py`. A
  refused change leaves the state unchanged and writes exactly one refusal event. An injected
  audit failure on a success rolls the change back (F-062 pattern).

### G7: installer producers

- Extend the inventory checker to parse `aegisctl` (`deploy/`) for journal writes and
  `aegis_ops` inserts, with the same claim and verification structure as for the identity
  producers.
- Installer journal lines that record security-relevant host actions (update, recovery
  wrapper, reset wrapper at O1) gain the P1 actor fields.

## 4. Failure semantics

| Event class | Write | If the audit write fails |
|---|---|---|
| Success of a state change (identity, WP-005 administration, tokens) | Same transaction as the change | The change is rolled back; the request fails closed (503 `identity-unavailable` for sign-in, F-062; a generic 503 problem for administration) |
| Refusal or failure | Best effort (savepoint) | The original outcome stands; a bounded log line names the error class only (F-048) |
| Read denials | Metrics plus sampled events | Metrics only |
| Retention | Maintenance function, one summary event in the same transaction | Nothing deleted |
| Host actions | Same transaction as the host change | The host command reports `not changed` |

## 5. How tests prove assertions (not references)

- The inventory checker keeps two columns: "Tests referencing the event" (a file that queries
  events mentions the action) and "Row assertion (verified)" (a named test function that
  mentions the action, compares with `==`, and reads rows through a helper selecting all seven
  columns).
- A false row-assertion claim is caught. There are three controls in the log: a reference-only
  test, a function without the action, and a missing function.
- Exit criterion for WP-006 implementation: every produced action has a verified row assertion.
  Today 4 of 18 have one; the other 14 are listed in the check output.

## 5a. Disposable SQL proof (COORD-20261222-PO-010)

DEC-030 approved the direction for G3 and retention. [sql-proof](wp-006-evidence/sql-proof/README.md)
tests it on throwaway databases migrated with the real identity migrations: 40 checks PASS.
It covers:

- the grant matrix;
- refusals of update, delete, truncate, `setval` and explicit ids;
- host-only actions protected by an insert guard;
- the residual forged-enrolment insert, which stays ambiguous and binds nobody;
- the retention function's properties and pins;
- dump and restore;
- rollback and re-apply.

## 6. Open decisions (for the PO)

1. The additive columns of §2, and whether `target` is frozen for new producers.
2. The grant change of G3 (revoking `UPDATE`/`DELETE`/`TRUNCATE` from `aegis_app`), and the
   maintenance role and function. This is a WP-002 principal change and needs review with the
   installer.
3. The login-uid source for P1, and the wording for shared or unknown operators.
4. The pinned-event list and the retention summary event.
5. The sampling limit for denied reads (with WP-008 metrics).
6. Whether `identity-unavailable` gets the transition producer or is removed.

## 7. Not done

No migration, grant change, role, function, retention job, metric, export or new producer was
built. Only the inventory checker and its generated table changed: references versus verified
row assertions.
