#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# WP-006 draft proof, product-shaped (PO-023 F-134, F-135, F-112). Needs a FRESH cluster (roles are global).
# Usage: prove.sh <host> <port> <database>        (run from anywhere; uses backend/ for manage.py)
set -euo pipefail
host="$1"; port="$2"; db="$3"
here="$(cd "$(dirname "$0")" && pwd)"
backend="$here/../../../../backend"
admin="host=$host port=$port user=postgres dbname=postgres"
# Clean up what this proof created, so that later steps in the same job (which may also use these
# role names) see no leftovers. Roles are cluster-wide; they are dropped only after the database.
# Roles that existed before this proof are never touched; only the ones it creates are dropped.
pre_roles="$(psql -X -Atq "$admin" -c "SELECT string_agg(rolname, ',') FROM pg_roles WHERE rolname IN ('aegis_app','aegis_migrator','aegis_audit_maint')")"
cleanup() {
  psql -X -q "$admin" -c "DROP DATABASE IF EXISTS $db" >/dev/null 2>&1 || true
  for r in aegis_app aegis_migrator aegis_audit_maint; do
    case ",$pre_roles," in *",$r,"*) ;; *) psql -X -q "$admin" -c "DROP ROLE IF EXISTS $r" >/dev/null 2>&1 || true ;; esac
  done
}
trap cleanup EXIT
psql -X -q -v ON_ERROR_STOP=1 "$admin" -c "DROP DATABASE IF EXISTS $db"
psql -X -q -v ON_ERROR_STOP=1 "$admin" -c "CREATE DATABASE $db"
psql -X -q -v ON_ERROR_STOP=1 "host=$host port=$port user=postgres dbname=$db" -f "$here/bootstrap.sql"
# The product's migrations, run by the migrator role into schema aegis.
secret="$(mktemp)"; dbpw="$(mktemp)"
trap 'rm -f "$secret" "$dbpw"; cleanup' EXIT
python3 -c "import secrets,string;print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(64)))" > "$secret"
printf '%s' 'proof-only-password-not-a-secret' > "$dbpw"
(cd "$backend" && DJANGO_SETTINGS_MODULE=aegis.settings AEGIS_DB_USER=aegis_migrator AEGIS_DB_PASSWORD_FILE="$dbpw" \
  AEGIS_DB_HOST="$host" AEGIS_DB_PORT="$port" AEGIS_DB_NAME="$db" AEGIS_SECRET_KEY_FILE="$secret" \
  ${PROVE_PYTHON:-python} manage.py migrate --noinput >/dev/null)
# The draft, as the migrator, then the checks as the application role.
"$here/run.sh" "host=$host port=$port user=postgres dbname=$db" "host=$host port=$port user=aegis_app dbname=$db" \
  "host=$host port=$port user=aegis_migrator dbname=$db"
