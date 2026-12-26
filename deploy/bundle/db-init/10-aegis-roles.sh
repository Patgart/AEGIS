#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-only
# AEGIS database principals and installer-owned records (ADR-005, ADR-033). Runs once, on first
# initialisation of the data volume, as the bootstrap superuser over the container-local socket.
#   aegis_bootstrap  superuser created by the image; local socket only, used only by the
#                    host-side installer (backup, restore, update markers), never by AEGIS code
#   aegis_migrator   owns schema "aegis"; the only principal that may change the schema
#   aegis_app        runtime: USAGE on "aegis" plus SELECT/INSERT/UPDATE/DELETE on its tables
#   aegis_ops        installer-owned schema: installation identity, update markers and recovery
#                    attestations; written only by aegis_bootstrap, readable by aegis_app
# The database container receives only SCRAM-SHA-256 verifiers for the two login roles.
set -euo pipefail
mig=$(cat /run/secrets/db_migrator_verifier)
app=$(cat /run/secrets/db_app_verifier)
for v in "$mig" "$app"; do
  [[ "$v" =~ ^SCRAM-SHA-256\$[0-9]+:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+$ ]] || { echo "invalid SCRAM verifier" >&2; exit 1; }
done
psql -v ON_ERROR_STOP=1 -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v mig="$mig" -v app="$app" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE aegis_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'mig';
CREATE ROLE aegis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD :'app';
-- WP-006 (PO-048): the audit maintenance role has no login. aegisctl reaches it with SET ROLE over the
-- local superuser socket. It owns nothing and gets EXECUTE on the retention function only (identity.0006).
CREATE ROLE aegis_audit_maint NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE aegis_migrator SET search_path = aegis;
ALTER ROLE aegis_app SET search_path = aegis;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO aegis_migrator, aegis_app, aegis_audit_maint;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA aegis AUTHORIZATION aegis_migrator;
REVOKE ALL ON SCHEMA aegis FROM PUBLIC;
GRANT USAGE ON SCHEMA aegis TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO aegis_app;
CREATE SCHEMA aegis_ops AUTHORIZATION aegis_bootstrap;
REVOKE ALL ON SCHEMA aegis_ops FROM PUBLIC;
CREATE TABLE aegis_ops.installation (
  installation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  singleton boolean NOT NULL DEFAULT true UNIQUE CHECK (singleton));
INSERT INTO aegis_ops.installation DEFAULT VALUES;
-- One row per host-side update. record_sha256 is the digest of the installer's update record,
-- stored here as well as on the host; outcome stays NULL while the update is open, and at most
-- one update can be open at a time.
CREATE TABLE aegis_ops.update_marker (
  update_id uuid PRIMARY KEY,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  record_sha256 char(64),
  outcome text CHECK (outcome IN ('completed', 'previous-allowed', 'restored', 'aborted')),
  closed_at timestamptz);
CREATE UNIQUE INDEX update_marker_one_open ON aegis_ops.update_marker ((true)) WHERE outcome IS NULL;
-- Inserted by the installer into a database it has just restored from a verified backup.
CREATE TABLE aegis_ops.recovery (
  update_id uuid NOT NULL,
  dump_sha256 char(64) NOT NULL,
  record_sha256 char(64) NOT NULL,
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
