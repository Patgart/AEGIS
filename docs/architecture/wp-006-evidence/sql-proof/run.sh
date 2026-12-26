#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-006 disposable least-privilege SQL proof (DEC-030, COORD-20261222-PO-010).
# Creates throwaway roles p6_* and databases p6_proof / p6_restore in the given disposable
# PostgreSQL container, migrates them with the REAL identity migrations, applies controls.sql
# and checks: grant matrix, forged-evidence attempts, sequence protection, retention with
# duplicate enrolment evidence and open attempts, dump/restore and rollback. Synthetic rows.
# Changes no application role outside these disposable databases.
#   from backend/:  K1_ENV=/tmp/idk1 bash ../docs/architecture/wp-006-evidence/sql-proof/run.sh <container>
set -u
PG=${1:?container}
HERE="$(cd "$(dirname "$0")" && pwd)"
: "${K1_ENV:?set K1_ENV to the K1 test environment}"
PORT=${PG_PORT:-55433}
export UV_PROJECT_ENVIRONMENT=$K1_ENV PYTHONPATH=src:. AEGIS_DB_HOST=127.0.0.1 AEGIS_DB_PORT=$PORT
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
printf 'proof-only' > "$work/pw"; export AEGIS_DB_PASSWORD_FILE=$work/pw
export AEGIS_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')
su(){ docker exec -i "$PG" psql -v ON_ERROR_STOP=1 -qAtX -U postgres "$@"; }
# as <role> <db> <sql>: prints the result, or "ERROR <sqlstate>" (VERBOSITY sqlstate)
as(){ docker exec -i "$PG" psql -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate -qAtX -U "$1" -d "$2" -c "$3" 2>&1 \
      | sed -E 's/^(psql:.*)?ERROR: +([0-9A-Z]{5}).*/ERROR \2/' | tail -1; }
fails=0
check(){ if [ "$2" = "$3" ]; then echo "PASS $1"; else echo "FAIL $1: got [$2] want [$3]"; fails=$((fails+1)); fi; }
E=aegis.identity_securityevent
ins(){ echo "INSERT INTO $E (occurred_at, actor, action, target, outcome, request_id) VALUES ($1)"; }

su -d postgres <<'SQL'
DROP DATABASE IF EXISTS p6_proof; DROP DATABASE IF EXISTS p6_restore;
DROP ROLE IF EXISTS p6_app; DROP ROLE IF EXISTS p6_host; DROP ROLE IF EXISTS p6_other;
DROP ROLE IF EXISTS p6_maint; DROP ROLE IF EXISTS p6_owner;
CREATE ROLE p6_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'proof-only';
CREATE ROLE p6_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'proof-only';
CREATE ROLE p6_host LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'proof-only';
CREATE ROLE p6_other LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'proof-only';
CREATE ROLE p6_maint NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
ALTER ROLE p6_owner SET search_path = aegis; ALTER ROLE p6_app SET search_path = aegis;
ALTER ROLE p6_host SET search_path = aegis; ALTER ROLE p6_other SET search_path = aegis;
CREATE DATABASE p6_proof;
SQL
su -d p6_proof <<'SQL'
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA aegis AUTHORIZATION p6_owner;
GRANT USAGE ON SCHEMA aegis TO p6_app, p6_other;
ALTER DEFAULT PRIVILEGES FOR ROLE p6_owner IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO p6_app;
ALTER DEFAULT PRIVILEGES FOR ROLE p6_owner IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO p6_app;
SQL
echo "== real identity migrations into p6_proof (as the owner role)"
DJANGO_SETTINGS_MODULE=apidev.identity_settings AEGIS_DB_NAME=p6_proof AEGIS_DB_USER=p6_owner \
  uv run -q --no-sync django-admin migrate --noinput | tail -1

echo "== before the controls: the application may alter history (G3 as today)"
su -d p6_proof -c "$(ins "now() - interval '200 days', 'host', 'host-recovery-completed', 'x:sessions=0', 'success', 'seed'")"
check "today: app UPDATE of an event" "$(as p6_app p6_proof "UPDATE $E SET actor = 'forged' WHERE request_id = 'seed'")" ""
check "today: app DELETE of an event" "$(as p6_app p6_proof "DELETE FROM $E WHERE request_id = 'seed'")" ""

echo "== apply controls.sql"
su -d p6_proof < "$HERE/controls.sql"

grants(){ su -d "$1" -c "SELECT r, string_agg(p, ',' ORDER BY p) FROM (SELECT r, p FROM unnest(ARRAY['p6_app','p6_host','p6_maint','p6_other']) r, unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) p WHERE has_table_privilege(r, '$E', p)) t GROUP BY r ORDER BY r"; }
matrix(){ check "grant matrix ($1)" "$(grants "$1" | tr '\n' ' ')" "p6_app|INSERT,SELECT p6_host|INSERT,SELECT p6_maint|DELETE,SELECT "; }
matrix p6_proof
check "sequence: app has no UPDATE (no setval)" "$(su -d p6_proof -c "SELECT has_sequence_privilege('p6_app', 'aegis.identity_securityevent_id_seq', 'UPDATE')")" "f"

echo "== attempts by the application after the controls"
check "app UPDATE refused" "$(as p6_app p6_proof "UPDATE $E SET actor = 'forged'")" "ERROR 42501"
check "app DELETE refused" "$(as p6_app p6_proof "DELETE FROM $E")" "ERROR 42501"
check "app TRUNCATE refused" "$(as p6_app p6_proof "TRUNCATE $E")" "ERROR 42501"
check "app setval refused" "$(as p6_app p6_proof "SELECT setval('aegis.identity_securityevent_id_seq', 1000000)")" "ERROR 42501"
check "app ordinary INSERT allowed" "$(as p6_app p6_proof "$(ins "now(), 'anonymous', 'sign-in-failed', 'account:x', 'refused', 'r1'") RETURNING action")" "sign-in-failed"
check "app INSERT with an explicit id refused" "$(as p6_app p6_proof "INSERT INTO $E (id, occurred_at, actor, action, target, outcome, request_id) VALUES (999999, now(), 'anonymous', 'sign-in-failed', '', 'refused', 'r2')")" "ERROR 42501"
check "forged reset marker by app refused" "$(as p6_app p6_proof "$(ins "now(), 'host', 'keyring-reset-completed', 'k=0000000000000000:a=0:s=0', 'success', 'kr1-$(printf 'f%.0s' {1..32})'")")" "ERROR 42501"
check "forged host recovery by app refused" "$(as p6_app p6_proof "$(ins "now(), 'host', 'host-recovery-completed', 'x:sessions=0', 'success', 'forged'")")" "ERROR 42501"
check "host role writes the reset marker" "$(as p6_host p6_proof "$(ins "now() - interval '300 days', 'host', 'keyring-reset-completed', 'k=1111111111111111:a=1:s=0', 'success', 'kr1-$(printf '1%.0s' {1..32})'") RETURNING action")" "keyring-reset-completed"
# DEC-030 residual: enrolment evidence is written by the application, so INSERT can forge it.
check "app INSERT of a second enrolment-completed (residual, DEC-030)" "$(as p6_app p6_proof "$(ins "now() - interval '400 days', '00000000-0000-0000-0000-000000000002', 'enrolment-completed', 'token-version:1', 'success', ''") RETURNING action")" "enrolment-completed"

echo "== retention function"
check "function is SECURITY DEFINER, owner p6_maint, fixed search path" "$(su -d p6_proof -c "SELECT p.prosecdef, pg_get_userbyid(p.proowner), array_to_string(p.proconfig, ';') FROM pg_proc p WHERE p.proname = 'p6_apply_retention'")" "t|p6_maint|search_path=pg_catalog, pg_temp"
check "no PUBLIC execute" "$(su -d p6_proof -c "SELECT has_function_privilege('p6_other', 'aegis.p6_apply_retention(timestamptz, text[])', 'EXECUTE')")" "f"
check "p6_other cannot run retention" "$(as p6_other p6_proof "SELECT aegis.p6_apply_retention(now() - interval '100 days', NULL)")" "ERROR 42501"
check "app cannot run retention" "$(as p6_app p6_proof "SELECT aegis.p6_apply_retention(now() - interval '100 days', NULL)")" "ERROR 42501"
docker exec "$PG" psql -U p6_maint -d p6_proof -c 'SELECT 1' 2>&1 | grep -q 'not permitted to log in' && echo "PASS p6_maint: role is not permitted to log in" || { echo "FAIL p6_maint can log in"; fails=$((fails+1)); }
check "host role has no direct DELETE" "$(as p6_host p6_proof "DELETE FROM $E")" "ERROR 42501"
check "cutoff inside 90 days refused" "$(as p6_host p6_proof "SELECT aegis.p6_apply_retention(now() - interval '30 days', NULL)")" "ERROR 22000"

OPEN="kr1-$(printf 'a%.0s' {1..32})"
su -d p6_proof <<SQL
-- synthetic history (seeded by the superuser; the guard is bypassed only for this seeding)
ALTER TABLE $E DISABLE TRIGGER p6_event_insert_guard;
$(ins "now() - interval '500 days', '00000000-0000-0000-0000-000000000001', 'enrolment-completed', 'token-version:1', 'success', ''");
$(ins "now() - interval '450 days', 'host', 'keyring-reset-completed', 'k=2222222222222222:a=1:s=0', 'success', 'kr1-$(printf '2%.0s' {1..32})'");
$(ins "now() - interval '200 days', 'host', 'keyring-reset-completed', 'k=3333333333333333:a=1:s=0', 'success', 'kr1-$(printf '3%.0s' {1..32})'");
$(ins "now() - interval '150 days', 'host', 'keyring-reset-aborted', 'database-error', 'refused', '$OPEN'");
$(ins "now() - interval '150 days', 'anonymous', 'sign-in-failed', 'account:y', 'refused', 'old'");
$(ins "now() - interval '120 days', 'anonymous', 'sign-in-failed', 'account:z', 'refused', 'old'");
$(ins "now() - interval '10 days', 'anonymous', 'sign-in-failed', 'account:z', 'refused', 'recent'");
ALTER TABLE $E ENABLE TRIGGER p6_event_insert_guard;
SQL
counts(){ su -d "$1" -c "SELECT action || ':' || count(*) FROM $E GROUP BY action ORDER BY action" | tr '\n' ' '; }
newest(){ su -d "$1" -c "SELECT request_id FROM $E WHERE action = 'keyring-reset-completed' ORDER BY id DESC LIMIT 1"; }
echo "before retention: $(counts p6_proof)"
NEWEST=$(newest p6_proof)
check "retention by the host role (cutoff 100 days)" "$(as p6_host p6_proof "SELECT aegis.p6_apply_retention(now() - interval '100 days', ARRAY['$OPEN'])")" "4"  # 2 older markers, 2 old sign-in failures
echo "after retention: $(counts p6_proof)"
check "both enrolment events kept (ambiguity stays visible, no grant)" "$(su -d p6_proof -c "SELECT count(*) FROM $E WHERE action = 'enrolment-completed'")" "2"
check "newest reset marker kept" "$(newest p6_proof)" "$NEWEST"
check "older reset markers removed" "$(su -d p6_proof -c "SELECT count(*) FROM $E WHERE action = 'keyring-reset-completed'")" "1"
check "open attempt's event kept" "$(su -d p6_proof -c "SELECT count(*) FROM $E WHERE request_id = '$OPEN'")" "1"
check "recent events kept" "$(su -d p6_proof -c "SELECT count(*) FROM $E WHERE request_id IN ('recent', 'r1')")" "2"
check "old ordinary events removed" "$(su -d p6_proof -c "SELECT count(*) FROM $E WHERE request_id = 'old'")" "0"

echo "== dump and restore (pg_dump/pg_restore $(docker exec "$PG" pg_dump --version | awk '{print $3}') in the server's container)"
MAXID=$(su -d p6_proof -c "SELECT max(id) FROM $E")
BEFORE=$(su -d p6_proof -c "SELECT md5(string_agg(id || action || request_id || occurred_at, ',' ORDER BY id)) FROM $E")
docker exec "$PG" pg_dump -U postgres -Fc -d p6_proof -f /tmp/p6_proof.dump
su -d postgres -c "CREATE DATABASE p6_restore"
docker exec "$PG" pg_restore -U postgres -d p6_restore /tmp/p6_proof.dump && docker exec "$PG" rm -f /tmp/p6_proof.dump
matrix p6_restore
check "restore: rows identical" "$(su -d p6_restore -c "SELECT md5(string_agg(id || action || request_id || occurred_at, ',' ORDER BY id)) FROM $E")" "$BEFORE"
check "restore: function properties" "$(su -d p6_restore -c "SELECT p.prosecdef, pg_get_userbyid(p.proowner), has_function_privilege('p6_other', p.oid, 'EXECUTE'), has_function_privilege('p6_host', p.oid, 'EXECUTE') FROM pg_proc p WHERE p.proname = 'p6_apply_retention'")" "t|p6_maint|f|t"
check "restore: app UPDATE still refused" "$(as p6_app p6_restore "UPDATE $E SET actor = 'forged'")" "ERROR 42501"
check "restore: forged marker still refused" "$(as p6_app p6_restore "$(ins "now(), 'host', 'keyring-reset-completed', 'k=0000000000000000:a=0:s=0', 'success', 'kr1-$(printf 'e%.0s' {1..32})'")")" "ERROR 42501"
check "restore: sequence continues after the old maximum" "$(as p6_app p6_restore "$(ins "now(), 'anonymous', 'sign-in-failed', '', 'refused', 'after-restore'") RETURNING (id > $MAXID)")" "t"
check "restore: retention keeps the same pins" "$(as p6_host p6_restore "SELECT aegis.p6_apply_retention(now() - interval '100 days', ARRAY['$OPEN'])")" "0"

echo "== rollback (rollback.sql) and re-apply, on the restored copy"
ROWS=$(su -d p6_restore -c "SELECT md5(string_agg(id || action || request_id, ',' ORDER BY id)) FROM $E")
su -d p6_restore < "$HERE/rollback.sql"
check "rollback: rows untouched" "$(su -d p6_restore -c "SELECT md5(string_agg(id || action || request_id, ',' ORDER BY id)) FROM $E")" "$ROWS"
check "rollback: former app privileges back" "$(grants p6_restore | grep '^p6_app')" "p6_app|DELETE,INSERT,SELECT,UPDATE"
check "rollback: retention function gone" "$(su -d p6_restore -c "SELECT count(*) FROM pg_proc WHERE proname LIKE 'p6_%'")" "0"
su -d p6_restore < "$HERE/controls.sql"
matrix p6_restore
check "re-apply: rows untouched" "$(su -d p6_restore -c "SELECT md5(string_agg(id || action || request_id, ',' ORDER BY id)) FROM $E")" "$ROWS"

su -d postgres -c "DROP DATABASE p6_proof" -c "DROP DATABASE p6_restore"
su -d postgres -c "DROP ROLE p6_app" -c "DROP ROLE p6_host" -c "DROP ROLE p6_other" -c "DROP ROLE p6_maint" -c "DROP ROLE p6_owner"
[ "$fails" = 0 ] && echo "WP-006 SQL proof: PASS" || echo "WP-006 SQL proof: FAIL ($fails)"
exit "$fails"
