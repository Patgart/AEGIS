-- SPDX-License-Identifier: AGPL-3.0-only
-- Product-shaped roles and schema for the WP-006 draft proof (mirrors deploy/bundle/db-init/10-aegis-roles.sh).
-- Run as the bootstrap superuser on a fresh cluster. Passwords are omitted: the proof uses local trust.
-- aegis_audit_maint is created here as the INSTALLER step identity.0006 requires (F-135, PO-048: no login); db-init creates it the same way.
DO $r$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_migrator') THEN
    CREATE ROLE aegis_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_app') THEN
    CREATE ROLE aegis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_audit_maint') THEN
    CREATE ROLE aegis_audit_maint NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
END $r$;
ALTER ROLE aegis_migrator SET search_path = aegis;
ALTER ROLE aegis_app SET search_path = aegis;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
DROP SCHEMA IF EXISTS aegis CASCADE;
CREATE SCHEMA aegis AUTHORIZATION aegis_migrator;
REVOKE ALL ON SCHEMA aegis FROM PUBLIC;
GRANT USAGE ON SCHEMA aegis TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO aegis_app;
