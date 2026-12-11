#!/usr/bin/env bash
# Runs once, on first initialization of an empty data volume, via the official
# PostgreSQL image entrypoint. Reads role passwords from Docker secrets.
set -euo pipefail

require_secret() {
  if [[ ! -s "$1" ]]; then
    echo "aegis-initdb: required secret file $1 is missing or empty" >&2
    exit 1
  fi
}

require_secret /run/secrets/aegis_db_migrator_password
require_secret /run/secrets/aegis_db_runtime_password
require_secret /run/secrets/aegis_db_worker_password

psql --no-psqlrc -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v db_name="$POSTGRES_DB" \
  -v migrator_role="${AEGIS_DB_MIGRATOR_ROLE:-aegis_migrator}" \
  -v runtime_role="${AEGIS_DB_RUNTIME_ROLE:-aegis_runtime}" \
  -v worker_role="${AEGIS_DB_WORKER_ROLE:-aegis_worker}" \
  -v migrator_password_file=/run/secrets/aegis_db_migrator_password \
  -v runtime_password_file=/run/secrets/aegis_db_runtime_password \
  -v worker_password_file=/run/secrets/aegis_db_worker_password \
  -f /docker-entrypoint-initdb.d/provision-roles.psql

echo "aegis-initdb: provisioned migrator, runtime and worker roles"
