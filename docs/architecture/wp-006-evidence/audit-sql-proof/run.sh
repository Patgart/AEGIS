#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-006 draft audit migration proof (DEC-030 P4, F-109, F-110, F-112, F-130).
# Runs on a DISPOSABLE database that the REAL Django migrations already migrated:
#   cd backend && AEGIS_DB_USER=postgres AEGIS_DB_PASSWORD_FILE=<file> AEGIS_DB_HOST=<host> \
#     AEGIS_DB_PORT=<port> AEGIS_DB_NAME=<db> AEGIS_SECRET_KEY_FILE=<file> .venv/bin/python manage.py migrate
# Usage: run.sh "<libpq conninfo of that database>"
set -uo pipefail
conn="$1"
here="$(cd "$(dirname "$0")" && pwd)"
mig="$here/../../../../backend/audit/sql/0001_extend_identity_securityevent.sql"
p() { psql -X -q -v ON_ERROR_STOP=1 "$conn" "$@"; }
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS $1"; }
bad() { fail=$((fail+1)); echo "FAIL $1"; }
refused() { # name, sql run as aegis_app
  if p -c "SET ROLE aegis_app; $2" >/dev/null 2>&1; then bad "$1 (accepted)"; else ok "$1"; fi; }
accepted() {
  if p -c "SET ROLE aegis_app; $2" >/dev/null 2>&1; then ok "$1"; else bad "$1 (refused)"; fi; }

p -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aegis_app') THEN CREATE ROLE aegis_app NOLOGIN; END IF; END \$\$;" \
  || { echo "FAIL role setup"; exit 1; }
p -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aegis_audit_maint') THEN CREATE ROLE aegis_audit_maint NOLOGIN; END IF; END \$\$;"
p -c "GRANT USAGE ON SCHEMA public TO aegis_app, aegis_audit_maint;" >/dev/null 2>&1
p -c "GRANT SELECT, INSERT ON identity_securityevent TO aegis_app;" >/dev/null   # product grants as a baseline
p -c "TRUNCATE identity_securityevent;"
p -c "INSERT INTO identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES
  (now() - interval '200 days', '00000000-0000-4000-8000-000000000001', 'session-revoked', '', 'success', ''),
  (now() - interval '200 days', 'host', 'enrolment-completed', '', 'success', ''),
  (now() - interval '200 days', 'host', 'keyring-reset-completed', '', 'success', ''),
  (now() - interval '150 days', 'host', 'keyring-reset-completed', '', 'success', ''),
  (now() - interval '1 days', 'anonymous', 'sign-in-failed', '', 'failed', '');"

p -f "$mig" >/dev/null 2>&1 && ok "migration applies to the real table" || { bad "migration applies"; echo "SUMMARY pass=$pass fail=$fail"; exit 1; }
p -f "$mig" >/dev/null 2>&1 && ok "migration re-applies (idempotent)" || bad "migration re-applies"

defs="$(p -Atc "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname='identity_event_action_bounded'")"
case "$defs" in *audit-retention-applied*) ok "action constraint lists WP-006 actions";; *) bad "action constraint";; esac

# Table grants (G3)
refused "app UPDATE refused" "UPDATE identity_securityevent SET outcome='refused';"
refused "app DELETE refused" "DELETE FROM identity_securityevent;"
refused "app TRUNCATE refused" "TRUNCATE identity_securityevent;"

# Guard (F-109)
refused "app audit-retention-applied refused" "INSERT INTO identity_securityevent (occurred_at, actor, actor_kind, action, outcome, target, request_id) VALUES (now(),'retention','system','audit-retention-applied','success','','');"
refused "app system actor refused" "INSERT INTO identity_securityevent (occurred_at, actor, actor_kind, action, outcome, target, request_id) VALUES (now(),'retention','system','role-changed','success','','');"
refused "app host actor for role-changed refused (F-109, actor NULL kind)" "INSERT INTO identity_securityevent (occurred_at, actor, action, outcome, target, request_id) VALUES (now(),'host','role-changed','success','','');"
refused "app unknown actor text refused" "INSERT INTO identity_securityevent (occurred_at, actor, action, outcome, target, request_id) VALUES (now(),'alice','role-changed','success','','');"
accepted "app user-level insert accepted (kind derived)" "INSERT INTO identity_securityevent (occurred_at, actor, action, outcome, target, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000002','role-changed','success','','');"
kind="$(p -Atc "SELECT actor_kind FROM identity_securityevent WHERE actor='00000000-0000-4000-8000-000000000002' ORDER BY id DESC LIMIT 1")"
[ "$kind" = user ] && ok "derived actor_kind is user" || bad "derived actor_kind ($kind)"
p -c "SET ROLE aegis_app; INSERT INTO identity_securityevent (occurred_at, actor, action, outcome, target, request_id) VALUES ('2001-01-01','00000000-0000-4000-8000-000000000003','token-issued','success','','');" >/dev/null 2>&1
stamp="$(p -Atc "SELECT occurred_at > now() - interval '1 minute' FROM identity_securityevent WHERE actor='00000000-0000-4000-8000-000000000003'")"
[ "$stamp" = t ] && ok "app cannot choose the event time (database clock)" || bad "app time ($stamp)"

# Maintenance role and retention (F-110)
refused "app retention refused (no EXECUTE)" "SELECT audit_apply_retention();"
p -c "SET ROLE aegis_audit_maint; DELETE FROM identity_securityevent;" >/dev/null 2>&1 && bad "maint direct DELETE refused" || ok "maint direct DELETE refused"

# Real transaction rollback (F-112): change table only for this check
p -c "CREATE TABLE IF NOT EXISTS wp006_change (id int PRIMARY KEY, value int NOT NULL); INSERT INTO wp006_change VALUES (1,1) ON CONFLICT (id) DO UPDATE SET value=1; GRANT SELECT, UPDATE ON wp006_change TO aegis_app;" >/dev/null
tx="$(mktemp)"
cat > "$tx" <<SQL
BEGIN;
UPDATE wp006_change SET value = 2 WHERE id = 1;
SET ROLE aegis_app;
INSERT INTO identity_securityevent (occurred_at, actor, action, outcome, target, request_id) VALUES (now(),'host','key-rotated','success','','');
COMMIT;
SQL
psql -X -q "$conn" -f "$tx" >/dev/null 2>&1
[ "$(p -Atc "SELECT value FROM wp006_change WHERE id=1")" = 1 ] && ok "refused audit write rolls back the change (real transaction)" || bad "rollback"
cat > "$tx" <<SQL
BEGIN;
UPDATE wp006_change SET value = 3 WHERE id = 1;
INSERT INTO identity_securityevent (occurred_at, actor, action, outcome, target, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000004','role-changed','success','','');
COMMIT;
SQL
psql -X -q "$conn" -f "$tx" >/dev/null 2>&1
[ "$(p -Atc "SELECT value FROM wp006_change WHERE id=1")" = 3 ] && ok "success commits change and audit row together" || bad "commit path"
rm -f "$tx"

# Retention run through the maintenance role
pre_pinned_open="$(p -Atc "SELECT id FROM identity_securityevent WHERE action='session-revoked' AND occurred_at < now()-interval '90 days' LIMIT 1")"
p -c "SET ROLE aegis_audit_maint; SELECT audit_apply_retention(ARRAY[${pre_pinned_open:-0}]::bigint[]);" >/dev/null && ok "retention runs through maintenance EXECUTE" || bad "retention run"
enrol="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE action='enrolment-completed'")"
newest="$(p -Atc "SELECT max(id) FROM identity_securityevent WHERE action='keyring-reset-completed'")"
resets="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE action='keyring-reset-completed'")"
open_kept="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE id=${pre_pinned_open:-0}")"
old_unpinned="$(p -Atc "SELECT count(*) FROM identity_securityevent WHERE occurred_at < now()-interval '90 days' AND action NOT IN ('enrolment-completed','keyring-reset-completed') AND id <> ${pre_pinned_open:-0}")"
summary="$(p -Atc "SELECT target FROM identity_securityevent WHERE action='audit-retention-applied' ORDER BY id DESC LIMIT 1")"
echo "enrolment=$enrol resets=$resets newest_reset_id=$newest open_kept=$open_kept old_unpinned=$old_unpinned summary=$summary"
[ "$enrol" = 1 ] && ok "enrolment-completed pinned" || bad "enrolment pin"
[ "$resets" = 1 ] && ok "newest reset (highest id) kept, older removed" || bad "reset pin"
[ "$open_kept" = 1 ] && ok "open attempt reference pinned" || bad "open reference"
[ "$old_unpinned" = 0 ] && ok "unpinned old rows deleted" || bad "old rows left"
case "$summary" in deleted=*,pinned=*) ok "counts-only summary written";; *) bad "summary ($summary)";; esac

echo "SUMMARY pass=$pass fail=$fail"
[ "$fail" = 0 ]
