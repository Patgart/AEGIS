#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - database principals (F-010). Runs once, on first
# initialisation, as the bootstrap superuser through the container-local socket.
#   aegis_bootstrap  superuser created by the image; local socket only, never used by AEGIS code
#   aegis_migrator   owns schema "aegis"; the only principal that may change the schema
#   aegis_app        runtime: USAGE on the schema plus SELECT/INSERT/UPDATE/DELETE on tables
# The database container receives only SCRAM-SHA-256 verifiers for the two login roles, never
# their passwords.
set -euo pipefail
mig=$(cat /run/secrets/db_migrator_verifier)
app=$(cat /run/secrets/db_app_verifier)
for v in "$mig" "$app"; do
  [[ "$v" =~ ^SCRAM-SHA-256\$[0-9]+:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+$ ]] || { echo "invalid SCRAM verifier" >&2; exit 1; }
done
psql -v ON_ERROR_STOP=1 -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v mig="$mig" -v app="$app" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE aegis_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'mig';
CREATE ROLE aegis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'app';
ALTER ROLE aegis_migrator SET search_path = aegis;
ALTER ROLE aegis_app SET search_path = aegis;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO aegis_migrator, aegis_app;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA aegis AUTHORIZATION aegis_migrator;
REVOKE ALL ON SCHEMA aegis FROM PUBLIC;
GRANT USAGE ON SCHEMA aegis TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO aegis_app;
SQL
# Client authentication: the bootstrap superuser only over the container-local socket (the socket
# directory is a private tmpfs); the two service roles only with SCRAM from the database network.
cat > "$PGDATA/pg_hba.conf" <<'HBA'
# TYPE  DATABASE  USER                      ADDRESS   METHOD
local   all       all                                 trust
host    all       aegis_migrator,aegis_app  samenet   scram-sha-256
host    all       all                       all       reject
HBA
