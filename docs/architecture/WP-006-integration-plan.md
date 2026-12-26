# WP-006 integration plan (documents only)

Status: DEV proposal, stream WP-006, DEV-607. Written after PO-034 (COORD-20261226-PO-034). Nothing here is integrated or activated. This plan changes no product code, no migration that runs in a product database, no contract, no deploy file and no frontend file. The audit draft (`backend/audit/sql/0001_extend_identity_securityevent.sql`) and the key lifecycle ADR (accepted, `WP-006-key-lifecycle-adr.md`) are the inputs. Integration needs its own PO assignment.

## 0. Basis: WP-004 head 5cbc557 (PO-037 request)

Read against WP-004 head `5cbc557c033020fdc6c4646f1652ef9d158c034d0ef64773839824f4c2f59006` (DEV-103; WP-004 accepted, DEC-095). Facts checked in that tree:

- Last identity migration: `backend/identity/migrations/0005_digest_session_store.py`. Earlier: `0001` to `0004` (0004 creates the keyring-reset events). The product release manifest `backend/src/aegis/release_manifest.json` lists `identity.0004_keyring_reset_events` and `identity.0005_digest_session_store`. The audit draft is not a Django migration; it is a SQL file under `backend/audit/sql/` and must be added to the manifest or to a Django migration of its own before it can run in a release. Choice for the PO: a Django migration `identity.0006_audit_extend` that executes the SQL file (keeps the release gate and `migrate_locked` in charge), recommended.
- Roles in `deploy/bundle/db-init/10-aegis-roles.sh`: `aegis_migrator`, `aegis_app`, plus `aegis_bootstrap` and schema `aegis_ops`. `aegis_audit_maint` does not exist there. Default privileges for `aegis_app` (`ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator ... GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES` and sequences `USAGE, SELECT`) apply to new tables. The audit migration must revoke table privileges from `aegis_app` on `identity_securityevent` (it does) and the guard's `nextval` needs sequence usage, which those defaults already give.
- `backend/src/aegis/ops/management/commands/role_check.py` probes role privileges. It must learn `aegis_audit_maint` (expected: no table access, `EXECUTE` on the retention function only).

## 0a. Exact shared files WP-006 must change at integration

Stream-owned, no conflict: `backend/audit/**`, `backend/audit_tests/**`, `docs/architecture/WP-006-*`, `docs/architecture/wp-006-evidence/**`, `project/status/streams/WP-006.md`.

Shared (each needs the integration slot and PO approval):

| File | Change | Why |
|---|---|---|
| `backend/identity/migrations/0006_audit_extend.py` (new, owner: WP-004 identity owner accepts the file; WP-006 writes it) | Runs the audit SQL inside the identity migration chain | Draft is extend-not-replace (DEC-030 P4); release gate sees it |
| `backend/src/aegis/release_manifest.json` | Add `identity.0006_audit_extend` to both lists | Release gate and migration status |
| `deploy/bundle/db-init/10-aegis-roles.sh` (owner: installer, integration) | Create `aegis_audit_maint` on fresh install (NOLOGIN, USAGE on `aegis`, no table privileges) | F-135; the migration refuses without it |
| `deploy/bundle/aegisctl` (owner: installer, integration) | Upgrade path creates `aegis_audit_maint` if missing; new `audit retention` subcommand runs `audit_apply_retention` as that role | Upgrade and retention (PO-039) |
| `backend/src/aegis/ops/management/commands/role_check.py` (owner: WP-004 ops) | Add probes for `aegis_audit_maint` | Installer self-check |
| `backend/pyproject.toml` | Already has `audit`, `audit_tests` in mypy; no further change | Done in this stream |
| `.github/workflows/ci.yml` | WP-006 steps already present; move to the integration gate list | Shared CI |
| `deploy/bundle/compose.yaml` (owner: installer) | Only if a host timer is needed; the plan does not require one | Retention runs (item 4) |
| `backend/identity/models.py` | No change planned: the draft adds columns in the database only | Keeps WP-004 model unchanged |

Not touched by WP-006: `backend/identity/` code (beyond the migration file), `backend/src/aegis/settings.py`, contracts, `uv.lock`, frontend.

## 0a2. Upgrade, rollback and the numbered migration (PO-039)

- **Numbered migration `identity.0006_audit_extend`:** additive while the old release runs. The old release writes only its own action names, which the new check still accepts (superset). The new guard refuses pairs the old release never writes, so no old write is refused. Dropping `identity_securityevent` columns is not done. The migration fails closed when `aegis_audit_maint` is missing (F-135) and is idempotent.
- **Upgrade:** `aegisctl` creates `aegis_audit_maint` when missing, before `migrate_locked` runs `0006`. The step is recorded in `aegis_ops` like the other installer steps.
- **Return to `0.1.0.dev0`:** that release has no identity tables, so the existing restore path (the pre-upgrade `pg_dump` taken before `0006`) is the only return. The audit table does not exist in that dump and is not needed by it. Keys: the custody record and archive are kept as in D8 (restore_ring issues a new key after a restore).
- **Single action list:** the action list in `backend/audit/events.py` (`Action`) and the SQL binding in `audit_kind_allowed` are the one source. Refusals are recorded in the outcome column (`refused`), not as separate action names. The WP-005 and WP-007 names are mapped below.

## 0b. Ordering against WP-005 (roles and service accounts)

WP-005 adds role and binding writers. It needs `0006` applied first. WP-005 must not ship migrations that write `role-changed` before `0006` is in the manifest, or the guard refuses them.

## 1. Migration order with WP-004 and WP-005

- The audit draft extends `identity_securityevent`, which WP-004 creates through the identity migrations. It must therefore run after the last WP-004 identity migration that creates or alters that table, and before any WP-005 migration that writes role, binding, group, service-account or token events.
- The draft refuses to run when `aegis_audit_maint` does not exist (F-135). The migration owner is `aegis_migrator`, which cannot create roles, so the installer creates the role first.
- Proposed order in one installation: (1) installer creates roles `aegis_migrator`, `aegis_app`, `aegis_ops`, `aegis_bootstrap` and `aegis_audit_maint` (as today, plus the new role); (2) WP-004 identity migrations; (3) WP-006 audit migration `0001`; (4) WP-005 migrations, which may now write the WP-006 action names; (5) WP-007 and WP-008 producers and inventory checks.
- The migration is idempotent (re-applies cleanly, proof run.sh checks this). Its grants are `SELECT, INSERT` for `aegis_app`; `UPDATE`, `DELETE` and `TRUNCATE` stay refused.
- Ordering risk to be tested at integration: WP-004 migration tests that assume the exact action list. The action list in `identity_event_action_bounded` changes in this migration; WP-004 tests pinned to the old list must be updated by the owner of that test, not silently.

## 2. Installer creates `aegis_audit_maint`

- The installer (deploy/bundle/db-init, outside this stream) creates `aegis_audit_maint` with `NOLOGIN`, no table privileges, and `USAGE` on schema `aegis` granted by the migration. It is the only role with `EXECUTE` on `audit_apply_retention`.
- The role is created before any migration runs, in the same step as the other product roles, and is idempotent on upgrade.
- Installer change is a PO item for integration. It is not made in this stream.

## 3. Audit producers that WP-005, WP-007 and WP-008 need

Producer rules (from the reference model `backend/audit/`):
- Actor text is `host` for host commands, `anonymous` for pre-authentication events, `retention` for the maintenance summary, and an account UUID for signed-in actions. The kind is derived in the database and cannot be chosen by the writer.
- The binding table (`audit_kind_allowed`) is the authority. A producer that writes a pair not in the table is refused and must fail closed.

Per stream:
- **WP-005 (roles and service accounts):** `role-changed`, `binding-changed`, `group-membership-changed`, `service-account-changed`, `token-issued`, `token-revoked` by the account actor, written in the same transaction as the change (WriteMode same-transaction, as in `store.py`). A failed audit write rolls back the change.
- **WP-007 (outbound network and connectors):** no action is defined yet. Proposal: outbound failures use existing `failed` outcomes under a new action only after the PO binds it in the table. Until then WP-007 writes nothing new.
- **WP-008 (worker and health):** `identity-availability-changed` (host) and `key-rotated` (host installer only). Best-effort write mode is acceptable for availability events; `key-rotated` is same-transaction.
- **Identity (WP-004):** existing product writers continue unchanged; the draft binds exactly their pairs (F-134).

## 4. Retention runs

- `audit_apply_retention(p_open_refs)` deletes rows older than 90 days except open references, and never deletes `enrolment-completed` or any `keyring-reset-completed` marker. It writes one `audit-retention-applied` summary row with counts.
- Who runs it: the maintenance role, from a scheduled host job owned by the installer. Open references are passed by the caller from the open-work list of the product (for example an unfinished reset).
- Test at integration: a run with a clock far in the future must keep the reset markers and the pins; the summary row must be the only new row.
- Retention and export are not the same action. `audit-exported` is refused for the application role and is written only through the maintenance path. The export API is not built in this stream.

## 5. Key custody in install, backup, restore and upgrade

- **Install:** bootstrap follows D2 (pending state, verify, custody record). The data key row `data_key_state` decides which key is active; the ring file is a checked copy that never switches (ADR-036 amendment 1).
- **Backup:** each backup manifest lists the key IDs it references (WP-009 input). A retired key is kept while any retained backup references it (D5, ADR section 4).
- **Restore:** D8 paired restore. The dump's key IDs must be in the ring, and the ring must equal the custody record (F-137). Archived keys named in custody may be returned for decryption only. After the restore `restore_ring` clears the usage counts, retires every key, and creates a new active key that is unknown to the ring, custody and archive (PO-034). Restored usage counts are never used as the bound.
- **Upgrade:** a migration that changes the key row or custody format is a separate installer step with its own record. No key bytes are written to the database; custody and archive stay host-side.
- Integration evidence needed: a real `pg_dump` restore into a disposable database, with a ring and custody fixture, showing the three restore outcomes (ok with archived key, refuse on foreign ring, refuse on missing key). This proof is not in this stream yet.

## 6. Return to the previous release

- The audit migration is additive: it adds a column (`actor_kind`), replaces the action check with a superset, changes grants, and adds a trigger and functions. Returning to the previous release needs the previous action check to accept existing rows. Because the new action list is a superset, the old check cannot be restored while rows with the new actions exist.
- Proposed rule: a return to the previous release keeps the audit table and its trigger (the old application still works with the trigger, which only refuses unknown pairs), and drops nothing. A downgrade that needs the old check is refused while any new-action row exists, and the operator decides.
- The `aegis_audit_maint` role is kept on return; it has no privileges outside the retention function.
- Test at integration: run the previous release's identity tests against the migrated database.

## 7. F-109 residual

- Product host-actor writers (`host` pairs) are written through `aegis_app` today, so the application role can write host-kind events. The binding table limits which actions, but it cannot tell a real host command from an application write with actor text `host`.
- PO-023 and PO-034 keep this open for integration. No new writer role is added in this stream.
- Options for the PO at integration (not chosen here): (a) a separate host writer role for the host commands, with its own grants; (b) accept the residual with the binding table and the integration test that the application role cannot write `key-rotated` or the other host-only actions (already in the draft and proof). Option (b) is the current state.

## 8. Open items before integration

- Installer creates `aegis_audit_maint` (item 2).
- WP-004 test pinned to the old action list (item 1).
- `pg_dump` restore proof with custody fixture (item 5).
- Producer wiring for WP-005 and WP-008 (item 3), not built.
- Export API, not built.
- Decision on the F-109 residual option (item 7).

## 9. Action vocabulary and mapping (PO-039)

One list, owned by WP-006 (`backend/audit/events.py` `Action`, bound in SQL by `audit_kind_allowed`). Refusals are rows with outcome `refused`, never separate actions.

| Action (product name) | Writer kind | WP-005 name | WP-007 name | Status |
|---|---|---|---|---|
| role-changed | user | role-changed | — | WP-005 names it; bound |
| binding-changed | user | binding-changed | — | WP-005 names it; bound |
| group-membership-changed | user | group-membership-changed | — | WP-005 names it; bound |
| service-account-changed | user | service-account-changed | — | WP-005 names it; bound |
| token-issued | user | token-issued | — | WP-005 names it; bound |
| token-revoked | user | token-revoked | — | WP-005 names it; bound |
| key-rotated | host | — | — | WP-006 installer only |
| identity-availability-changed | host | — | — | WP-008 may write it |
| audit-retention-applied | system | — | — | retention command |
| audit-exported | user | — | — | export not built |
| enrolment-completed etc. (product list) | per table | — | — | unchanged product names |

WP-007 has no audit names yet: its outbound failures are not bound. Proposal for the PO: WP-007 uses an outbound outcome set on an action it names itself, bound in a later migration, not in this one.

Name mapping rule: a WP-005 or WP-007 name that is not in this list is refused by the guard. A producer that needs a new name requests it through the plan, not by writing it.

## 10. Retention as an aegisctl command (PO-039)

`aegisctl audit retention` runs `audit_apply_retention(p_open_refs)` connected as `aegis_audit_maint`. Open references are read from the product's open-work list. The command is the only host path to retention. It is not a Django management command, so the application role cannot reach it.

## 11. Open findings for the WP-010 gate

- **F-109 residual, option (b):** the application role can write host-kind events through the binding table. The binding limits which actions, and the proof checks that the application role cannot write `key-rotated` or retention. This is recorded as an open finding for the WP-010 gate, not as an accepted risk. Option (a), a separate host writer role, stays a candidate.

## 12. Proof still to build (not in this commit)

- Numbered migration `identity.0006_audit_extend` as a Django migration that executes the SQL (to be built in isolation).
- `pg_dump` restore proof against the disposable database, with a ring and custody fixture, covering: restore with archived key, refusal on a foreign ring, refusal on a missing key, and return to `0.1.0.dev0`.
