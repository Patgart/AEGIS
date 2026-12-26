#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-006 audit SQL proof on a DISPOSABLE database. Usage: run.sh <psql conninfo for a fresh db>
# Applies backend/audit/sql/0001_audit_store.sql and checks grants, guard, retention and pins.
set -euo pipefail
conn="$1"
here="$(cd "$(dirname "$0")" && pwd)"
sql="$here/../../../../backend/audit/sql/0001_audit_store.sql"
p() { psql -X -q -v ON_ERROR_STOP=1 "$conn" "$@"; }
pass=0; fail=0
check() { # check <name> <expected: ok|refused> <sql...>
  local name="$1" expect="$2"; shift 2
  if p -c "$*" >/dev/null 2>&1; then got=ok; else got=refused; fi
  if [ "$got" = "$expect" ]; then pass=$((pass+1)); echo "PASS $name"; else fail=$((fail+1)); echo "FAIL $name (expected $expect, got $got)"; fi
}
p -c "DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='aegis_app') THEN CREATE ROLE aegis_app NOLOGIN; END IF;
END \$\$;"
p -f "$sql"
p -c "TRUNCATE audit_event;"
p -c "INSERT INTO audit_event (occurred_at, actor_kind, actor_id, action, outcome) VALUES
  (now() - interval '200 days', 'user', '00000000-0000-4000-8000-000000000001', 'role-changed', 'success'),
  (now() - interval '200 days', 'host', 'uid:1000', 'enrolment-completed', 'success'),
  (now() - interval '200 days', 'host', 'uid:1000', 'keyring-reset-completed', 'success'),
  (now() - interval '150 days', 'host', 'uid:1000', 'keyring-reset-completed', 'success'),
  (now() - interval '200 days', 'user', '00000000-0000-4000-8000-000000000002', 'token-issued', 'success'),
  (now() - interval '1 days', 'anonymous', '', 'sign-in-failed', 'failure');"

# application role checks through SET ROLE in one session
check "app UPDATE refused" refused "SET ROLE aegis_app; UPDATE audit_event SET outcome='refused';"
check "app DELETE refused" refused "SET ROLE aegis_app; DELETE FROM audit_event;"
check "app TRUNCATE refused" refused "SET ROLE aegis_app; TRUNCATE audit_event;"
check "app INSERT allowed" ok "SET ROLE aegis_app; INSERT INTO audit_event (occurred_at, actor_kind, actor_id, action, outcome) VALUES (now(),'host','uid:1','enrolment-completed','success');"
check "app retention refused" refused "SET ROLE aegis_app; SELECT audit_apply_retention(now());"
check "failed sign-in with account actor refused" refused "INSERT INTO audit_event (occurred_at, actor_kind, actor_id, action, outcome) VALUES (now(),'user','00000000-0000-4000-8000-000000000009','sign-in-failed','failure');"
check "anonymous with id refused" refused "INSERT INTO audit_event (occurred_at, actor_kind, actor_id, action, outcome) VALUES (now(),'anonymous','x','sign-in-failed','failure');"
check "explicit id refused" refused "SET ROLE aegis_app; INSERT INTO audit_event (sequence, occurred_at, actor_kind, action, outcome) VALUES (1,now(),'host','x','success');"

before="$(p -Atc "SELECT count(*) FROM audit_event")"
p -c "SET ROLE aegis_audit_maint; SELECT audit_apply_retention(now());" >/dev/null
after="$(p -Atc "SELECT count(*) FROM audit_event WHERE action <> 'audit-retention-applied'")"
kept_enrol="$(p -Atc "SELECT count(*) FROM audit_event WHERE action='enrolment-completed'")"
newest_reset="$(p -Atc "SELECT count(*) FROM audit_event WHERE action='keyring-reset-completed'")"
summary="$(p -Atc "SELECT count(*) FROM audit_event WHERE action='audit-retention-applied' AND actor_id='retention'")"
old_gone="$(p -Atc "SELECT count(*) FROM audit_event WHERE occurred_at < now() - interval '90 days' AND action NOT IN ('enrolment-completed','keyring-reset-completed')")"
echo "rows before=$before non-summary after=$after enrolment=$kept_enrol resets=$newest_reset summary=$summary old_unpinned_left=$old_gone"
[ "$kept_enrol" = 2 ] && pass=$((pass+1)) && echo "PASS enrolment pinned (both kept)" || { fail=$((fail+1)); echo "FAIL enrolment pin"; }
[ "$newest_reset" = 1 ] && pass=$((pass+1)) && echo "PASS newest reset marker kept, older removed" || { fail=$((fail+1)); echo "FAIL reset pin"; }
[ "$old_gone" = 0 ] && pass=$((pass+1)) && echo "PASS unpinned old rows deleted" || { fail=$((fail+1)); echo "FAIL old rows left"; }
[ "$summary" -ge 1 ] && pass=$((pass+1)) && echo "PASS summary event written" || { fail=$((fail+1)); echo "FAIL summary"; }
echo "SUMMARY pass=$pass fail=$fail"
[ "$fail" = 0 ]
