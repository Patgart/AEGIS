# WP-006 integration plan (revision 2, PO-048 and DEC-096)

Status: DEV plan for the first integration (revision 2 after PO-053: F-172 actors worker, scheduler and retention; F-173 items). Authorised by COORD-20261226-PO-048 and DEC-096 (governance 4763435). This revision replaces the earlier plan text in full; no older section applies. Base: WP-004 `46be153` (revision 6 lock). Earlier shared-file review was made against `5cbc557`; the 46be153 diff in shared files is listed in section 3 and must be reviewed by the PO at integration.

## 1. Scope of the first integration (DEC-096)

In: the identity migration `identity.0006_audit_extend`, the no-login maintenance role `aegis_audit_maint`, the role check of that role, and the retention command. Not in: the data key lifecycle of ADR-036 (it follows with its first user, WP-007 credentials), producer wiring of WP-005, WP-007 and WP-008 (each stream integrates its own producers), the export API, the outbound audit table (`outbound_audit_event`, WP-007, stays in isolation).

## 2. Action list (single source, DEC-096)

- The one list is `identity.models.EventAction`. `identity.0006` binds it in the database check (`identity_event_action_bounded`) through Django operations, so `makemigrations --check` stays clean (PO-048 item 2). `backend/audit/events.py` mirrors it; tests check that both match and that every action has a kind binding in `0006`.
- A refusal is the same action with outcome `refused`. Opposite changes keep separate actions (`role-created`/`role-changed`, `binding-added`/`binding-removed`, `service-account-created`/`service-account-deactivated`, `destination-added`/`destination-changed`/`destination-removed`).
- Removed from the draft: `binding-changed` and `service-account-changed` (no product writer; the WP-005 code uses dotted names, so the mapping is the DEC-096 list, not a guess).
- WP-005 names in `backend/authz/store.py` (18 dotted names) and WP-007 names in `backend/outbound_admin/` (9) are mapped to the DEC-096 names by the owning stream at its integration. Until then, a name that is not in the list is refused by the guard. Mapping table: section 8.
- `detail`: optional JSON object, at most 2 KiB, checked by the database (type and size). Allowed keys per action: open item (section 9).

## 3. Exact shared files and owners

| File | Change | Owner at integration |
|---|---|---|
| `backend/identity/models.py` | `EventAction` extended with the DEC-096 names; `detail` JSONField | WP-006 (PO-048 allows this file) |
| `backend/identity/migrations/0006_audit_extend.py` (new) | Django operations (constraint, choices, detail field) plus `RunSQL` of the audit guard (`AUDIT_SQL`) | WP-006 |
| `backend/src/aegis/release_manifest.json` | Add `identity.0006_audit_extend` to both lists | WP-004 identity owner (manifest entries) |
| `deploy/bundle/db-init/10-aegis-roles.sh` | Create `aegis_audit_maint` NOLOGIN on fresh install; grant CONNECT | Installer (PO-048 section 0a) |
| `deploy/bundle/aegisctl` | Upgrade path creates `aegis_audit_maint` if missing, before `migrate_locked`; `audit retention` subcommand | Installer |
| `backend/src/aegis/ops/management/commands/role_check.py` | Probes for `aegis_audit_maint` (no login, no table privilege, EXECUTE on retention only) | WP-004 ops |
| `backend/identity/tests` that delete or change events (`test_keyring_reset.py`, `test_recovery_outcomes.py`) | Run as a role that may do it; grants unchanged | WP-004 identity owner |

| `deploy/tests/fixtures/app/aegis_fixture/manifests/*.json` (13 files) | `identity.0006_audit_extend` added after `identity.0005` in `migrations` and `expand_safe`; nothing else | Deploy suite fixtures that follow from identity.0006 (PO-058) |

Counts and expectations change only where the real run shows them. No check is removed or loosened. The evidence must include a real upgrade from the product before identity.0006, not only between fixture releases.

From `46be153` (not yet reviewed by WP-006): the revision 6 lock changed `backend/contracts/` and identity tests. WP-006 does not change contracts or `uv.lock`.

Not touched: `backend/src/aegis/settings.py`, contracts, `uv.lock`, frontend, WP-005/WP-007/WP-008 code.

## 4. Migration order and safety while the old release runs

- Order: installer creates roles (`aegis_audit_maint` included) → WP-004 identity migrations up to `0005` → `identity.0006` → WP-005 and later migrations.
- `0006` is additive. The check constraint only widens (the old release writes only old names, which remain accepted). The detail column is nullable. The guard applies only to new rows. The previous release therefore keeps writing while `0006` is in place.
- The SQL fails closed when `aegis_audit_maint` is missing (F-135) and is idempotent (proof re-applies it).
- Reverse of `0006`: no reverse SQL. Rollback uses the dump (section 6).

## 5. Upgrade and fresh install

- Fresh install: `db-init` creates `aegis_audit_maint` (section 3).
- Upgrade from the previous product: `aegisctl update` calls `ensure_audit_role` (idempotent CREATE ROLE aegis_audit_maint NOLOGIN when missing) inside the locked update, before the migrate job. `aegisctl install` does the same before its migrate job. Not yet run against a real installation (deploy suite, section 10).

## 6. Return to 0.1.0.dev0

That release has no identity tables. The return path is the existing restore: the dump that `aegisctl` takes before an update, restored into the previous release. The audit table is not in that dump and is not needed by it. After a restore, `restore_ring` (section 7) issues a new key; restored usage counts are never used.

## 7. Keys in the first integration

- ADR-036 is Accepted (PO-034). The ring model `backend/audit/datakeys.py` includes `restore_plan` (the ring must equal the custody record, F-137) and `restore_ring` (counts cleared, all keys retired, new key unknown to ring, custody and archive).
- No key bytes and no encryption code are in this integration. The data key lifecycle is integrated with WP-007 credentials.
- pg_dump restore fixture: agreed with WP-009 (WP-006 builds it, WP-009 uses it). Location `docs/architecture/wp-006-evidence/restore/` and `backend/audit_tests/`. Interface: `restore/fixture.sh make <dir>` writes the dump, `state/identity-custody.json` (format `aegis-identity-custody/1`), keyring files named `<key_id>.key` (16 lowercase hex characters of SHA-256 over the raw key) and a manifest `aegis-backup/1` (kind, set_id, members with path/size/SHA-256, release, database, keyring with active_id/live_ids/historical, encryption, created). `restore/fixture.sh restore <dir>` runs the four outcomes. Not built yet.

## 8. Retention (aegisctl) and mapping

- `aegisctl audit retention` runs `audit_apply_retention(ARRAY[]::bigint[])` after `SET ROLE aegis_audit_maint` over the local superuser socket (`aegis_bootstrap`, as the other database steps). `aegis_audit_maint` has no login. It refuses during an open update and while the database is down. The operator starts it; no timer is installed. Open: `aegisctl status` does not yet report the last run, and open references are not yet read from the product (the pinned markers and the open-reset rule of the function still apply).
- The retention function keeps `enrolment-completed` and every `keyring-reset-completed` row, keeps open references, and writes one `audit-retention-applied` row.

Mapping of the names of other streams: WP-005 (18 dotted names in `backend/authz/store.py`) and WP-007 (9 in `backend/outbound_admin/`) each map to a DEC-096 name at their integration; the mapping table is part of their integration evidence. This plan does not map them, because it has not read their names into a table yet.

## 9. Open items

- Allowed `detail` keys per action: implemented in identity.0006 (audit_detail_keys); the key lists are a proposal for the PO to confirm at review.
- aegisctl upgrade step and retention subcommand: not built in this revision.
- F-109 residual, option (b), open for the WP-010 gate: the application role can still write host-kind events through the binding. The proof checks that it cannot write `key-rotated`, `audit-retention-applied`, `audit-exported`, `identity-availability-changed` or `administrator-repaired`. Option (a), a separate host writer role, stays a candidate.
- pg_dump restore fixture and proof (section 7): not built yet.
- Producer wiring for WP-005, WP-007, WP-008: each stream at its own integration.

## 10. Evidence for acceptance (PO-048) and status

| Evidence | Status |
|---|---|
| Fresh install and upgrade from the previous product, both platforms | Not run. Needs CI and the aegisctl upgrade step. |
| Interrupted upgrade before and after the role step | Not run. Needs the aegisctl step. |
| Sign-in, recovery, key ring reset with the new guard | Identity suite on the migrated database, PostgreSQL 16 local: 599 passed, 11 environmental failures (container variable, pty). |
| Retention command with pinned rows | Function proven in SQL (run.sh, 50 checks); the aegisctl command is written, not run. |
| Restore from a dump | Not run. Fixture not built (section 7). |
| Role check of the audit rows | Matrix rows added (read, append, update, maintenance role, retention); the command runs in the deploy suite, not run here. |
| Identity tests on PostgreSQL 18 | CI job runs it; local PostgreSQL 16 run in section 11. |
| Full matrix on the exact head | CI at the pushed head. |
