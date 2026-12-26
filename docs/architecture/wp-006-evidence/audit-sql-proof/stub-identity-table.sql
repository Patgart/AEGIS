-- SPDX-License-Identifier: AGPL-3.0-only
-- Stub of identity_securityevent with the seven columns of backend/identity/models.py (SecurityEvent).
-- Limitation: not produced by the real Django migrations (no database was available for them here).
CREATE TABLE identity_securityevent (
    id uuid PRIMARY KEY,
    occurred_at timestamptz NOT NULL,
    actor varchar(64) NOT NULL,
    action varchar(64) NOT NULL,
    target varchar(64) NOT NULL DEFAULT '',
    outcome varchar(16) NOT NULL,
    client_address inet,
    request_id varchar(64) NOT NULL DEFAULT ''
);
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_app') THEN CREATE ROLE aegis_app NOLOGIN; END IF;
END $$;
CREATE TABLE wp006_change (id int PRIMARY KEY, value int NOT NULL);
INSERT INTO wp006_change VALUES (1, 1);
