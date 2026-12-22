<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-006 disposable least-privilege SQL proof (DEC-030, COORD-20261222-PO-010)

This is a proof on throwaway databases only:

- The roles are `p6_owner`, `p6_app`, `p6_host`, `p6_maint` and `p6_other`; the databases are
  `p6_proof` and `p6_restore`. All are created and dropped by the script.
- Both databases are migrated with the **real** identity migrations, so they have the real
  event table, constraints and identity sequence.
- No application role, product setting or schema of AEGIS is changed. The new event actions
  and columns stay proposals.

| File | Purpose |
|---|---|
| `controls.sql` | The proposed controls; see below |
| `rollback.sql` | Removes the guard and the function, and restores the former application privileges; rows untouched |
| `run.sh` | Migrates, applies the controls, checks, dumps and restores, rolls back and re-applies |

`controls.sql` contains:

- the grant matrix;
- an insert guard, owned by the owner role and run with invoker rights;
- a `SECURITY DEFINER` retention function, owned by the `NOLOGIN` maintenance role.

To run it (from `backend/`, with the K1 environment):

```
K1_ENV=/tmp/idk1 bash ../docs/architecture/wp-006-evidence/sql-proof/run.sh <postgres container>
```

## Results ([sql-proof.txt](logs/sql-proof.txt), PostgreSQL 18.7): 40 checks PASS

**Control: before the controls.** The application role updates and deletes an event, which is
G3 as it is today.

**Grant matrix after the controls:**

| Role | Privileges |
|---|---|
| app | `SELECT`, `INSERT` |
| host | `SELECT`, `INSERT` |
| maint | `SELECT`, `DELETE` |
| other | none |

The app has no `UPDATE` on the sequence, so it cannot call `setval`. The matrix is identical
after restore.

**Attempts by the application:**

- `UPDATE`, `DELETE`, `TRUNCATE` and `setval` are refused (42501).
- An insert with an explicit `id` is refused. The guard compares the id with `currval`, so
  nobody can place an event after the newest marker by choosing its id.
- A forged `keyring-reset-completed` or `host-recovery-completed` is refused. These are
  host-only actions; `p6_host` writes them.
- **Residual (DEC-030):** the application can still insert a second `enrolment-completed`.
  Enrolment completion is written by the application itself, so `INSERT` alone cannot stop
  forged enrolment evidence. R15 rule E2 turns two events into `ambiguous`, which binds
  nobody. Historic trust still needs separate verification before the migration.

**Retention function:**

- It is `SECURITY DEFINER`, owned by `p6_maint`, with `search_path = pg_catalog, pg_temp`.
- There is no `PUBLIC` execute: the app and `p6_other` are refused. `p6_maint` cannot log in,
  and `p6_host` has no direct `DELETE`.
- A cutoff inside 90 days is refused.
- On synthetic history it removed exactly 4 rows: 2 older reset markers and 2 old sign-in
  failures. It kept:
  - **both** enrolment-completed events, so the ambiguity stays visible and is never turned
    into a grant;
  - the newest marker;
  - the open attempt's event;
  - recent events.

**Dump and restore** (`pg_dump`/`pg_restore` 18.7, the same major as the server):

- rows are identical;
- grants, the function's properties and ACL, and the guard are preserved;
- forged writes are still refused;
- the sequence continues after the old maximum id;
- retention keeps the same pins.

**Rollback and re-apply:**

- Rows are untouched by both.
- The former application privileges come back, and the functions are gone.
- Re-applying the controls gives the same matrix.

## Limits and decisions

- The guard's host-only list and the role names are the proposal's. In the product, the host
  commands would connect as a separate host role (O1), which is not built.
- A retention summary event (`audit-retention-applied`) needs a new action (schema), so the
  function returns the count only.
- Personal fields: the function keeps pinned events whole. Minimising `client_address` on
  pinned events older than 90 days is a further option for the PO (DEC-030 "minimise retained
  personal fields").
