#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-006 audit draft migration proof on a DISPOSABLE database (DEV-601/602, F-109..F-112).
# Usage: run.sh "<libpq conninfo of a fresh, empty database>"
# Superuser connection; aegis_app and aegis_audit_maint are exercised with SET ROLE.
set -uo pipefail
conn="$1"
here="$(cd "$(dirname "$0")" && pwd)"
mig="$here/../../../../backend/audit/sql/0001_extend_identity_securityevent.sql"
p() { psql -X -q -v ON_ERROR_STOP=1 "$conn" "$@"; }
pass=0; fail=0
ok()   { pass=$((pass+1)); echo "PASS $1"; }
bad()  { fail=$((fail+1)); echo "FAIL $1"; }
expect_refused() { # name, sql (run as aegis_app)
  if p -c "SET ROLE aegis_app; $2" >/dev/null 2>&1; then bad "$1 (was accepted)"; else ok "$1"; fi; }
expect_ok() {
  if p -c "SET ROLE aegis_app; $2" >/dev/null 2>&1; then ok "$1"; else bad "$1 (refused)"; fi; }

p -f "$here/stub-identity-table.sql"
p -c "INSERT INTO identity_securityevent (id, occurred_at, actor, action, outcome) VALUES
  (gen_random_uuid(), now() - interval '200 days', '00000000-0000-4000-8000-000000000001', 'role-changed', 'success'),
  (gen_random_uuid(), now() - interval '200 days', 'host', 'enrolment-completed', 'success'),
  (gen_random_uuid(), now() - interval '200 days', 'host', 'keyring-reset-completed', 'success'),
  (gen_random_uuid(), now() - interval '150 days', 'host', 'keyring-reset-completed', 'success'),
  (gen_random_uuid(), now() - interval '1 days', 'anonymous', 'sign-in-failed', 'failure');"
p -f "$mig" || { echo "FAIL migration applies"; exit 1; }
ok "migration applies to stub table"
p -c "GRANT USAGE ON SCHEMA public TO aegis_app; GRANT SELECT, INSERT ON identity_securityevent TO aegis_app; GRANT SELECT, INSERT, UPDATE ON wp006_change TO aegis_app;" >/dev/null 2>&1 || true
# Grant matrix as the migration states it (re-applied: migration's REVOKE must hold).
p -c "REVOKE UPDATE, DELETE, TRUNCATE ON identity_securityevent FROM aegis_app;" >/dev/null

expect_refused "app UPDATE refused" "UPDATE identity_securityevent SET outcome='refused';"
expect_refused "app DELETE refused" "DELETE FROM identity_securityevent;"
expect_refused "app TRUNCATE refused" "TRUNCATE identity_securityevent;"
expect_refused "app forged keyring-reset-completed refused (F-109)" "INSERT INTO identity_securityevent (id, occurred_at, actor, action, outcome) VALUES (gen_random_uuid(), now(), 'host', 'keyring-reset-completed', 'success');"
expect_refused "app forged audit-retention-applied refused (F-109)" "INSERT INTO identity_securityevent (id, occurred_at, actor, action, outcome) VALUES (gen_random_uuid(), now(), 'system', 'audit-retention-applied', 'success');"
expect_refused "app host actor refused (F-109)" "INSERT INTO identity_securityevent (id, occurred_at, actor, actor_kind, action, outcome) VALUES (gen_random_uuid(), now(), 'host', 'host', 'role-changed', 'success');"
expect_refused "app anonymous with id refused" "INSERT INTO identity_securityevent (id, occurred_at, actor, actor_kind, actor_id, action, outcome) VALUES (gen_random_uuid(), now(), 'x', 'anonymous', 'x', 'sign-in-failed', 'failure');"
expect_refused "app explicit sequence refused" "INSERT INTO identity_securityevent (id, sequence, occurred_at, actor, action, outcome) VALUES (gen_random_uuid(), 99, now(), 'x', 'role-changed', 'success');"
expect_ok "app user-level INSERT allowed" "INSERT INTO identity_securityevent (id, occurred_at, actor, actor_kind, action, outcome) VALUES (gen_random_uuid(), now(), '00000000-0000-4000-8000-000000000002', 'user', 'role-changed', 'success');"
expect_refused "app retention refused (no EXECUTE)" "SELECT audit_apply_retention(now());"

# Maintenance role: EXECUTE only, no direct delete.
p -c "SET ROLE aegis_audit_maint; DELETE FROM identity_securityevent;" >/dev/null 2>&1 && bad "maint direct DELETE refused" || ok "maint direct DELETE refused"
p -c "SET ROLE aegis_audit_maint; SELECT audit_apply_retention(now() + interval '1 day');" >/dev/null 2>&1 && bad "future reference time refused" || ok "future reference time refused"

before_total="$(p -Atc "SELECT count(*) FROM identity_securityevent")"
p -c "SET ROLE aegis_audit_maint; SELECT audit_apply_retention(now());" >/dev/null && ok "retention runs through maintenance EXECUTE" || bad "retention runs through maintenance EXECUTE"
enrol="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE action='enrolment-completed'")"
resets="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE action='keyring-reset-completed'")"
old_unpinned="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE occurred_at < now() - interval '90 days' AND action NOT IN ('enrolment-completed','keyring-reset-completed')")"
summary="$(p -Atc "SELECT target FROM identity_securityevent WHERE action='audit-retention-applied'")"
echo "rows before=$before_total enrolment=$enrol resets=$resets old_unpinned=$old_unpinned summary=$summary"
[ "$enrol" = 1 ] && ok "enrolment-completed pinned (old row kept)" || bad "enrolment pin"
[ "$resets" = 1 ] && ok "newest reset marker kept, older deleted" || bad "reset pin"
[ "$old_unpinned" = 0 ] && ok "unpinned old rows deleted" || bad "old rows left"
[ "$summary" = "deleted=2,pinned=2" ] && ok "counts-only summary written" || bad "summary counts ($summary)"

# Real transaction rollback (F-112): a change and a refused audit write in one transaction.
tx="$(mktemp)"
cat > "$tx" <<SQL
BEGIN;
UPDATE wp006_change SET value = 2 WHERE id = 1;
SET ROLE aegis_app;
INSERT INTO identity_securityevent (id, occurred_at, actor, action, outcome) VALUES (gen_random_uuid(), now(), 'host', 'key-rotated', 'success');
COMMIT;
SQL
psql -X -q "$conn" -f "$tx" >/dev/null 2>&1
v="$(p -Atc "SELECT value FROM wp006_change WHERE id=1")"
[ "$v" = 1 ] && ok "refused audit write rolls back the change in a real transaction" || bad "rollback (value=$v)"
cat > "$tx" <<SQL
BEGIN;
UPDATE wp006_change SET value = 3 WHERE id = 1;
INSERT INTO identity_securityevent (id, occurred_at, actor, actor_kind, action, outcome) VALUES (gen_random_uuid(), now(), '00000000-0000-4000-8000-000000000003', 'user', 'role-changed', 'success');
COMMIT;
SQL
psql -X -q "$conn" -f "$tx" >/dev/null 2>&1
v="$(p -Atc "SELECT value FROM wp006_change WHERE id=1")"
[ "$v" = 3 ] && ok "success writes change and audit row together" || bad "commit path (value=$v)"
rm -f "$tx"
echo "SUMMARY pass=$pass fail=$fail"
[ "$fail" = 0 ]
