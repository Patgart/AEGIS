-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 DRAFT migration (DEC-030 P4: extend identity_securityevent additively; no new table).
-- Isolated: not part of any product migration. Proven on disposable PostgreSQL only
-- (docs/architecture/wp-006-evidence/audit-sql-proof). Names are proposals for PO review.
--
-- Assumes the seven columns of identity_securityevent as in backend/identity/models.py.
-- The migration owner runs this file (WP-002 principals).

ALTER TABLE identity_securityevent
    ADD COLUMN IF NOT EXISTS sequence bigint GENERATED ALWAYS AS IDENTITY,
    ADD COLUMN IF NOT EXISTS actor_kind text,
    ADD COLUMN IF NOT EXISTS actor_id text NOT NULL DEFAULT '';

ALTER TABLE identity_securityevent
    ADD CONSTRAINT audit_actor_kind_known
        CHECK (actor_kind IS NULL OR actor_kind IN ('user','service_account','host','anonymous','system')) NOT VALID,
    ADD CONSTRAINT audit_anonymous_has_no_id
        CHECK (actor_kind IS DISTINCT FROM 'anonymous' OR actor_id = '') NOT VALID;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_audit_maint') THEN
        CREATE ROLE aegis_audit_maint NOLOGIN;
    END IF;
END $$;

-- The application role appends and reads only.
REVOKE UPDATE, DELETE, TRUNCATE ON identity_securityevent FROM aegis_app;
GRANT SELECT, INSERT ON identity_securityevent TO aegis_app;

-- Insert guard (F-109): the application role may not write host-only actions or claim host/system actors.
CREATE OR REPLACE FUNCTION audit_insert_guard() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public, pg_temp
AS $$
BEGIN
    IF current_user = 'aegis_app' THEN
        IF NEW.action IN ('key-rotated','keyring-reset-completed','enrolment-completed',
                          'audit-retention-applied','identity-availability-changed') THEN
            RAISE EXCEPTION 'audit guard: host-only action refused for application role'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF NEW.actor_kind IN ('host','system') THEN
            RAISE EXCEPTION 'audit guard: host or system actor refused for application role'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS audit_insert_guard ON identity_securityevent;
CREATE TRIGGER audit_insert_guard BEFORE INSERT ON identity_securityevent
    FOR EACH ROW EXECUTE FUNCTION audit_insert_guard();

-- Retention (F-110): owned by the migration owner, so the maintenance role gets EXECUTE only and no
-- direct DELETE. Refuses a future reference time. Pins, then one counts-only summary in the same call.
CREATE OR REPLACE FUNCTION audit_apply_retention(p_now timestamptz, p_open_refs bigint[] DEFAULT '{}')
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp
AS $$
DECLARE
    v_cutoff timestamptz := p_now - interval '90 days';
    v_reset bigint;
    v_deleted bigint;
    v_pinned bigint;
    v_summary bigint;
BEGIN
    IF p_now > now() + interval '5 minutes' THEN
        RAISE EXCEPTION 'audit retention: reference time is in the future'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    SELECT max(sequence) INTO v_reset FROM identity_securityevent WHERE action = 'keyring-reset-completed';

    SELECT count(*) INTO v_pinned FROM identity_securityevent e
    WHERE e.occurred_at < v_cutoff
      AND (e.action = 'enrolment-completed' OR e.sequence = v_reset OR e.sequence = ANY (p_open_refs));

    WITH doomed AS (
        DELETE FROM identity_securityevent e
        WHERE e.occurred_at < v_cutoff
          AND e.action <> 'enrolment-completed'
          AND e.sequence IS DISTINCT FROM v_reset
          AND NOT (e.sequence = ANY (p_open_refs))
        RETURNING 1
    )
    SELECT count(*) INTO v_deleted FROM doomed;

    INSERT INTO identity_securityevent (id, occurred_at, actor, actor_kind, actor_id, action, outcome, target)
    VALUES (gen_random_uuid(), p_now, 'system', 'system', 'retention', 'audit-retention-applied', 'success',
            format('deleted=%s,pinned=%s', v_deleted, v_pinned))
    RETURNING sequence INTO v_summary;

    RETURN v_summary;
END
$$;

REVOKE ALL ON FUNCTION audit_apply_retention(timestamptz, bigint[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit_apply_retention(timestamptz, bigint[]) TO aegis_audit_maint;
