#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-006 draft migration checks (PO-023). Arguments: <admin conninfo> <app conninfo> <migrator conninfo>.
# Called by prove.sh after the real migrations ran as aegis_migrator into schema aegis.
set -uo pipefail
admin="$1"; app="$2"; migrator="$3"
here="$(cd "$(dirname "$0")" && pwd)"
mig="$(mktemp)"
# The SQL is the AUDIT_SQL literal of identity.0006 (DEC-096), extracted without importing Django.
python3 -c 'import ast,sys
src=open(sys.argv[1]).read(); t=ast.parse(src)
v=[n.value.value for n in t.body if isinstance(n,ast.Assign) and any(getattr(x,"id","")=="AUDIT_SQL" for x in n.targets)]
sys.stdout.write(v[0])' "$here/../../../../backend/identity/migrations/0006_audit_extend.py" > "$mig"
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS $1"; }
bad() { fail=$((fail+1)); echo "FAIL $1"; }
A() { psql -X -q -v ON_ERROR_STOP=1 "$admin" "$@"; }       # superuser
P() { psql -X -q -v ON_ERROR_STOP=1 "$app" "$@"; }         # aegis_app, real login
M() { psql -X -q -v ON_ERROR_STOP=1 "$migrator" "$@"; }    # aegis_migrator
refused()  { if P -c "$2" >/dev/null 2>&1; then bad "$1 (accepted)"; else ok "$1"; fi; }
accepted() { if P -c "$2" >/dev/null 2>&1; then ok "$1"; else bad "$1 (refused)"; fi; }

# identity.0006 already ran through manage.py migrate in prove.sh (as aegis_migrator). Check it, then
# re-apply its SQL once more to show it is idempotent.
[ "$(A -Atc "SELECT count(*) FROM aegis.django_migrations WHERE app='identity' AND name='0006_audit_extend'")" = 1 ] && ok "identity.0006 recorded as applied" || { bad "identity.0006 recorded"; echo "SUMMARY pass=$pass fail=$fail"; exit 1; }
M -f "$mig" >/dev/null 2>&1 && ok "identity.0006 SQL re-applies (idempotent)" || bad "identity.0006 SQL re-applies"

# Seed the product-shaped history as the superuser (rows that exist before the draft).
A -c "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES
  (now() - interval '200 days', '00000000-0000-4000-8000-000000000001', 'session-revoked', '', 'success', ''),
  (now() - interval '200 days', '00000000-0000-4000-8000-000000000005', 'enrolment-completed', '', 'success', ''),
  (now() - interval '200 days', 'host', 'keyring-reset-completed', '', 'success', ''),
  (now() - interval '150 days', 'host', 'keyring-reset-completed', '', 'success', ''),
  (now() - interval '1 days', 'anonymous', 'sign-in-failed', '', 'failed', '');" && ok "product-shaped history seeded"

# Grants (G3): aegis_app appends and reads only.
refused "app UPDATE refused" "UPDATE aegis.identity_securityevent SET outcome='refused';"
refused "app DELETE refused" "DELETE FROM aegis.identity_securityevent;"
refused "app TRUNCATE refused" "TRUNCATE aegis.identity_securityevent;"

# Product writers (F-134): exactly the actor and action pairs the product writes today must be accepted.
accepted "product pair: enrolment-token-issued by host" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','enrolment-token-issued','token-version:1','success','');"
accepted "product pair: enrolment-issue-refused by host" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','enrolment-issue-refused','','refused','');"
accepted "product pair: enrolment-completion-refused by anonymous" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'anonymous','enrolment-completion-refused','','refused','');"
accepted "product pair: sign-in-failed by anonymous" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'anonymous','sign-in-failed','account:x','failed','');"
accepted "product pair: sign-in-completed by account" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000002','sign-in-completed','','success','');"
accepted "product pair: host-recovery-completed by host" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','host-recovery-completed','','success','');"
accepted "product pair: keyring-reset-aborted by host" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','keyring-reset-aborted','','failed','');"

# Binding (F-109, F-110): the pairs the product never writes are refused, whatever the writer claims.
refused "app reset marker as a user refused (F-110 case)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000003','keyring-reset-completed','','success','');"
refused "app host actor for role-changed refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','role-changed','','success','');"
refused "app anonymous sign-in-completed refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'anonymous','sign-in-completed','','success','');"
refused "app key-rotated refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','key-rotated','','success','');"
refused "app audit-retention-applied refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'retention','audit-retention-applied','','success','');"
refused "app unknown actor text refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'alice','role-changed','','success','');"
accepted "app role-changed by account accepted" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000004','role-changed','','success','');"
kind="$(A -Atc "SELECT actor_kind FROM aegis.identity_securityevent WHERE actor='00000000-0000-4000-8000-000000000004' ORDER BY id DESC LIMIT 1")"
[ "$kind" = user ] && ok "actor kind derived as user" || bad "actor kind ($kind)"
accepted "app claims actor_kind host for an account actor: derived, not trusted" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, actor_kind, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000006','host','role-changed','','success','');"
kind="$(A -Atc "SELECT actor_kind FROM aegis.identity_securityevent WHERE actor='00000000-0000-4000-8000-000000000006' ORDER BY id DESC LIMIT 1")"
[ "$kind" = user ] && ok "client-supplied actor_kind is ignored" || bad "client actor_kind honoured ($kind)"
accepted "app chooses no time (database clock)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES ('2001-01-01','00000000-0000-4000-8000-000000000007','token-issued','','success','');"
stamp="$(A -Atc "SELECT occurred_at > now() - interval '1 minute' FROM aegis.identity_securityevent WHERE actor='00000000-0000-4000-8000-000000000007'")"
[ "$stamp" = t ] && ok "event time is the database clock" || bad "event time ($stamp)"
# F-136: a client-chosen id is replaced from the sequence, so it cannot outrank later markers
accepted "app supplies a very high id (ignored)" "INSERT INTO aegis.identity_securityevent (id, occurred_at, actor, action, target, outcome, request_id) VALUES (2000000000, now(),'00000000-0000-4000-8000-000000000008','token-issued','','success','');"
hi="$(A -Atc "SELECT count(*) FROM aegis.identity_securityevent WHERE actor='00000000-0000-4000-8000-000000000008' AND id < 2000000000")"
[ "$hi" = 1 ] && ok "client-supplied id is replaced by a sequence id" || bad "client id honoured ($hi)"

# DEC-096: the one action list, the detail bound and the host-only refusal
accepted "app role-created by account (DEC-096)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'00000000-0000-4000-8000-000000000009','role-created','role:x','success','',('{\"role\":\"x\"}')::jsonb);"
accepted "app access-refused by anonymous (DEC-096)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'anonymous','access-refused','','refused','');"
accepted "app administrator-repaired accepted for host (PO-053, WP-005 repair path)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'host','administrator-repaired','','success','');"
refused "detail over 2 KiB refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'00000000-0000-4000-8000-00000000000a','role-changed','','success','',jsonb_build_object('x', repeat('a', 3000)));"
refused "detail that is not an object refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'00000000-0000-4000-8000-00000000000b','role-changed','','success','','[1]'::jsonb);"

# PO-053: worker, scheduler, retention actors; access-refused outcome; detail keys; domain group
accepted "app worker credential-job-summary (PO-053)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'worker','credential-job-summary','','success','',jsonb_build_object('succeeded',1,'failed',0));"
accepted "app scheduler schedule-changed (PO-053)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'scheduler','schedule-changed','','success','');"
refused "app worker enrolment-completed refused (kind binding)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'worker','enrolment-completed','','success','');"
refused "app retention actor refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'retention','audit-retention-applied','','success','');"
refused "access-refused with outcome success refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'anonymous','access-refused','','success','');"
accepted "access-refused with outcome refused accepted" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'anonymous','access-refused','','refused','');"
refused "detail key not allowed for the action refused" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'00000000-0000-4000-8000-00000000000c','role-changed','','success','',jsonb_build_object('password','x'));"
accepted "domain-group-created by account accepted" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'00000000-0000-4000-8000-00000000000d','domain-group-created','','success','',jsonb_build_object('group','g1'));"

# DEC-098: repair disposition (host only) and credential value set (user, value never recorded)
accepted "app repair-disposition-recorded by host (DEC-098)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'host','repair-disposition-recorded','','success','',jsonb_build_object('disposition','accepted'));"
refused "app repair-disposition-recorded by account refused (host only)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-00000000000e','repair-disposition-recorded','','success','');"
accepted "credential-value-set by account (DEC-098)" "INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id, detail) VALUES (now(),'00000000-0000-4000-8000-00000000000f','credential-value-set','','success','',jsonb_build_object('credential','c1','connector','k1'));"

# Maintenance role and retention (F-110, F-112)
refused "app retention refused (no EXECUTE)" "SELECT aegis.audit_apply_retention();"
A -c "SET ROLE aegis_audit_maint; DELETE FROM aegis.identity_securityevent;" >/dev/null 2>&1 && bad "maint direct DELETE refused" || ok "maint direct DELETE refused"

# Real transaction rollback (F-112): a change in another table and a refused audit write in one transaction.
A -c "CREATE TABLE IF NOT EXISTS aegis.wp006_change (id int PRIMARY KEY, value int NOT NULL); INSERT INTO aegis.wp006_change VALUES (1,1) ON CONFLICT (id) DO UPDATE SET value=1; GRANT SELECT, UPDATE ON aegis.wp006_change TO aegis_app;" >/dev/null
tx="$(mktemp)"
cat > "$tx" <<SQL
BEGIN;
UPDATE aegis.wp006_change SET value = 2 WHERE id = 1;
INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000003','keyring-reset-completed','','success','');
COMMIT;
SQL
psql -X -q "$app" -f "$tx" >/dev/null 2>&1
[ "$(A -Atc "SELECT value FROM aegis.wp006_change WHERE id=1")" = 1 ] && ok "refused audit write rolls back the change (real transaction)" || bad "rollback"
cat > "$tx" <<SQL
BEGIN;
UPDATE aegis.wp006_change SET value = 3 WHERE id = 1;
INSERT INTO aegis.identity_securityevent (occurred_at, actor, action, target, outcome, request_id) VALUES (now(),'00000000-0000-4000-8000-000000000008','role-changed','','success','');
COMMIT;
SQL
psql -X -q "$app" -f "$tx" >/dev/null 2>&1
[ "$(A -Atc "SELECT value FROM aegis.wp006_change WHERE id=1")" = 3 ] && ok "success commits change and audit row together" || bad "commit path"
rm -f "$tx"

# Retention through the maintenance role. An open attempt reference is pinned.
open_id="$(A -Atc "SELECT id FROM aegis.identity_securityevent WHERE action='session-revoked' AND occurred_at < now()-interval '90 days' LIMIT 1")"
A -c "SET ROLE aegis_audit_maint; SELECT aegis.audit_apply_retention(ARRAY[${open_id:-0}]::bigint[]);" >/dev/null && ok "retention runs through maintenance EXECUTE" || bad "retention run"
enrol="$(A -Atc "SELECT count(*) FROM aegis.identity_securityevent WHERE action='enrolment-completed'")"
resets="$(A -Atc "SELECT count(*) FROM aegis.identity_securityevent WHERE action='keyring-reset-completed'")"
open_kept="$(A -Atc "SELECT count(*) FROM aegis.identity_securityevent WHERE id=${open_id:-0}")"
old_unpinned="$(A -Atc "SELECT count(*) FROM aegis.identity_securityevent WHERE occurred_at < now()-interval '90 days' AND action NOT IN ('enrolment-completed','keyring-reset-completed') AND id <> ${open_id:-0}")"
summary="$(A -Atc "SELECT target FROM aegis.identity_securityevent WHERE action='audit-retention-applied' ORDER BY id DESC LIMIT 1")"
echo "enrolment=$enrol reset_markers=$resets open_kept=$open_kept old_unpinned=$old_unpinned summary=$summary"
[ "$enrol" = 1 ] && ok "enrolment-completed pinned" || bad "enrolment pin"
[ "$resets" = 2 ] && ok "every reset marker kept (none deleted, F-110)" || bad "reset marker deleted ($resets left)"
[ "$open_kept" = 1 ] && ok "open attempt reference pinned" || bad "open reference"
[ "$old_unpinned" = 0 ] && ok "unpinned old rows deleted" || bad "old rows left"
case "$summary" in deleted=*,pinned=*) ok "counts-only summary written";; *) bad "summary ($summary)";; esac

echo "SUMMARY pass=$pass fail=$fail"
[ "$fail" = 0 ]
