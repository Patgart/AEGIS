#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# DISPOSABLE WP-002 DEPLOYMENT PROBE - database principals (F-010). Runs once, on first
# initialisation, as the bootstrap superuser through the container-local socket.
#   aegis_bootstrap  superuser created by the image; local socket only, never used by AEGIS code
#   aegis_migrator   owns schema "aegis"; the only principal that may change the schema
#   aegis_app        runtime: USAGE on the schema plus SELECT/INSERT/UPDATE/DELETE on tables
#   aegis_ops        installer-owned schema: installation identity, update markers, recovery
#                    attestations; written only by aegis_bootstrap, readable by aegis_app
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
-- Installer-owned records (F-014). Written only by the installer as aegis_bootstrap; the runtime
-- role may read them so the release gate can check which installation and update it sees.
CREATE SCHEMA aegis_ops AUTHORIZATION aegis_bootstrap;
REVOKE ALL ON SCHEMA aegis_ops FROM PUBLIC;
CREATE TABLE aegis_ops.installation (installation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(), singleton boolean NOT NULL DEFAULT true UNIQUE CHECK (singleton));
INSERT INTO aegis_ops.installation DEFAULT VALUES;
CREATE TABLE aegis_ops.update_marker (update_id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE aegis_ops.recovery (update_id uuid NOT NULL, dump_sha256 text NOT NULL,
  restored_at timestamptz NOT NULL DEFAULT clock_timestamp());
GRANT USAGE ON SCHEMA aegis_ops TO aegis_app;
GRANT SELECT ON ALL TABLES IN SCHEMA aegis_ops TO aegis_app;
SQL
# Client authentication: the bootstrap superuser only over the container-local socket (the socket
# directory is a private tmpfs); the two service roles only with SCRAM from the database network.
cat > "$PGDATA/pg_hba.conf" <<'HBA'
# TYPE  DATABASE  USER                      ADDRESS   METHOD
local   all       all                                 trust
host    all       aegis_migrator,aegis_app  samenet   scram-sha-256
host    all       all                       all       reject
HBA
