-- SPDX-License-Identifier: AGPL-3.0-only
-- Product-shaped roles and schema for the WP-006 draft proof (mirrors deploy/bundle/db-init/10-aegis-roles.sh).
-- Run as the bootstrap superuser on a fresh cluster. Passwords are omitted: the proof uses local trust.
-- aegis_audit_maint is created here as the INSTALLER step the draft requires (F-135); deploy/ is not changed.
CREATE ROLE aegis_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE aegis_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE aegis_migrator SET search_path = aegis;
ALTER ROLE aegis_app SET search_path = aegis;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA aegis AUTHORIZATION aegis_migrator;
REVOKE ALL ON SCHEMA aegis FROM PUBLIC;
GRANT USAGE ON SCHEMA aegis TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app;
ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO aegis_app;
CREATE ROLE aegis_audit_maint NOLOGIN;
