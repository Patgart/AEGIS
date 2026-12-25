#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# Disposable F-047 probe (COORD-20261220-PO-009): the actual Django migration graph for the
# proposed identity apps, on PostgreSQL with the product's principal split (db-init roles:
# aegis_migrator owns schema "aegis", aegis_app gets DML through default privileges).
# Cases: fresh install; upgrade from the current baseline (aegis.ops only); dump and restore
# of the upgraded database. Not product code; synthetic, disposable databases only.
# Usage (from backend/): run.sh <postgres container name>
set -euo pipefail
PG=$1
here=$(cd "$(dirname "$0")" && pwd)
export PYTHONPATH="src:$here" DJANGO_SETTINGS_MODULE=probe_settings
psql_su(){ docker exec -i "$PG" psql -v ON_ERROR_STOP=1 -qAtX -U postgres "$@"; }
dj(){ uv run -q --locked django-admin "$@"; }
fails=0
check(){ if [ "$2" = "$3" ]; then echo "PASS $1"; else echo "FAIL $1: got [$2] want [$3]"; fails=$((fails + 1)); fi; }

psql_su -d postgres <<'SQL'
DROP DATABASE IF EXISTS probe_fresh; DROP DATABASE IF EXISTS probe_upgrade; DROP DATABASE IF EXISTS probe_restore;
DROP ROLE IF EXISTS aegis_app; DROP ROLE IF EXISTS aegis_migrator;
CREATE ROLE aegis_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'probe-only';
CREATE ROLE aegis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD 'probe-only';
ALTER ROLE aegis_migrator SET search_path = aegis;
ALTER ROLE aegis_app SET search_path = aegis;
SQL
for db in probe_fresh probe_upgrade probe_restore; do
  psql_su -d postgres -c "CREATE DATABASE $db"
  psql_su -d "$db" <<'SQL'
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA aegis AUTHORIZATION aegis_migrator;
GRANT USAGE ON SCHEMA aegis TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO aegis_app;
SQL
done

echo "== migration plan (identity stage, fresh database)"
PROBE_STAGE=identity PROBE_DB=probe_fresh dj showmigrations --plan -v 2 | tee /tmp/wp004-plan.txt
echo "== makemigrations --check (committed migration matches the models)"
PROBE_STAGE=identity PROBE_DB=probe_fresh dj makemigrations --check --dry-run identity && echo "PASS no missing migration" || { echo "FAIL missing migration"; fails=$((fails + 1)); }
echo "== migration files the image would ship (release manifest names, as aegis.ops.state.artifact_migrations sees them)"
PROBE_STAGE=identity PROBE_DB=probe_fresh uv run -q --locked python -c '
import django; django.setup()
from django.db.migrations.loader import MigrationLoader
print("\n".join(sorted(f"{a}.{n}" for a, n in MigrationLoader(None, ignore_no_migrations=True).disk_migrations)))' | tee /tmp/wp004-manifest.txt
check "manifest names (count)" "$(wc -l < /tmp/wp004-manifest.txt)" "$(grep -c '^\[' /tmp/wp004-plan.txt)"

echo "== fresh install"
PROBE_STAGE=identity PROBE_DB=probe_fresh dj migrate --noinput | tail -3
check "fresh: unapplied" "$(PROBE_STAGE=identity PROBE_DB=probe_fresh dj showmigrations --plan | grep -c '^\[ \]' || true)" "0"

echo "== upgrade from the baseline (aegis.ops only, as today)"
PROBE_STAGE=baseline PROBE_DB=probe_upgrade dj migrate --noinput | tail -2
check "baseline: nothing recorded (no migrations, no django_migrations table)" "$(psql_su -d probe_upgrade -c "SELECT coalesce(to_regclass('aegis.django_migrations')::text, 'absent')")" "absent"
PROBE_STAGE=identity PROBE_DB=probe_upgrade dj migrate --noinput | tail -3
check "upgrade: applied = plan" "$(psql_su -d probe_upgrade -c 'SELECT count(*) FROM aegis.django_migrations')" "$(wc -l < /tmp/wp004-manifest.txt)"

echo "== ownership and privileges after upgrade"
check "tables not owned by aegis_migrator" "$(psql_su -d probe_upgrade -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'aegis' AND tableowner <> 'aegis_migrator'")" "0"
check "tables without app DML" "$(psql_su -d probe_upgrade -c "SELECT count(*) FROM (SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' OFFSET 0) t WHERE NOT has_table_privilege('aegis_app', 'aegis.' || tablename, 'SELECT,INSERT,UPDATE,DELETE')")" "0"
check "tables where app has DDL-like rights (TRUNCATE/REFERENCES/TRIGGER)" "$(psql_su -d probe_upgrade -c "SELECT count(*) FROM (SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' OFFSET 0) t WHERE has_table_privilege('aegis_app', 'aegis.' || tablename, 'TRUNCATE,REFERENCES,TRIGGER')")" "0"
check "no tables outside schema aegis" "$(psql_su -d probe_upgrade -c "SELECT count(*) FROM pg_tables WHERE tableowner = 'aegis_migrator' AND schemaname <> 'aegis'")" "0"
psql_su -d probe_upgrade -c "SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' ORDER BY 1" | tr '\n' ' '; echo

echo "== dump and restore of the upgraded database"
docker exec "$PG" pg_dump -U postgres -Fc -n aegis -f /tmp/probe.dump probe_upgrade
docker exec "$PG" pg_restore -U postgres -d probe_restore --clean --if-exists -n aegis /tmp/probe.dump 2>/dev/null || true
check "restore: unapplied" "$(PROBE_STAGE=identity PROBE_DB=probe_restore dj showmigrations --plan | grep -c '^\[ \]' || true)" "0"
check "restore: same applied set" "$(psql_su -d probe_restore -c "SELECT count(*) || ':' || md5(string_agg(app || '.' || name, '|')) FROM (SELECT app, name FROM aegis.django_migrations ORDER BY 1, 2) s")" "$(psql_su -d probe_upgrade -c "SELECT count(*) || ':' || md5(string_agg(app || '.' || name, '|')) FROM (SELECT app, name FROM aegis.django_migrations ORDER BY 1, 2) s")"
check "restore: app DML kept" "$(psql_su -d probe_restore -c "SELECT count(*) FROM (SELECT tablename FROM pg_tables WHERE schemaname = 'aegis' OFFSET 0) t WHERE NOT has_table_privilege('aegis_app', 'aegis.' || tablename, 'SELECT,INSERT,UPDATE,DELETE')")" "0"

for db in probe_fresh probe_upgrade probe_restore; do psql_su -d postgres -c "DROP DATABASE $db"; done
psql_su -d postgres -c "DROP ROLE aegis_app" -c "DROP ROLE aegis_migrator"
echo "migration graph probe: $([ $fails -eq 0 ] && echo PASS || echo "FAIL ($fails)")"
[ $fails -eq 0 ]
