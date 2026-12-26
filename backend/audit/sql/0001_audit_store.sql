-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 audit store proposal (DEV-601). Isolated: not applied by any product migration.
-- Proven only on disposable databases (wp-006-evidence/sql-proof). Names are proposals.

CREATE TABLE IF NOT EXISTS audit_event (
    sequence        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at     timestamptz NOT NULL,
    actor_kind      text NOT NULL CHECK (actor_kind IN ('user','service_account','host','anonymous','system')),
    actor_id        text NOT NULL DEFAULT '',
    action          text NOT NULL,
    outcome         text NOT NULL CHECK (outcome IN ('success','refused','failure')),
    subject         text NOT NULL DEFAULT '' CHECK (subject = '' OR subject ~ '^[a-z-]+:[A-Za-z0-9._:-]{1,80}$'),
    client_address  inet,
    request_id      text NOT NULL DEFAULT '' CHECK (char_length(request_id) <= 64),
    CONSTRAINT audit_event_anonymous_has_no_id CHECK (actor_kind <> 'anonymous' OR actor_id = ''),
    CONSTRAINT audit_event_failed_signin_anonymous CHECK (action <> 'sign-in-failed' OR actor_kind = 'anonymous')
);

-- Maintenance role: no login, owns only the retention function.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_audit_maint') THEN
        CREATE ROLE aegis_audit_maint NOLOGIN;
    END IF;
END $$;

-- Application role: append and read only. Explicit id, sequence reuse and history edits are refused.
REVOKE ALL ON audit_event FROM PUBLIC;
GRANT INSERT, SELECT ON audit_event TO aegis_app;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_event FROM aegis_app;
-- The maintenance role needs DELETE only through the retention function it owns.
GRANT INSERT, SELECT, DELETE ON audit_event TO aegis_audit_maint;

-- Retention: deletes eligible rows only, keeps pins, writes one counts-only summary row.
-- Pins: newest keyring-reset-completed, every enrolment-completed, and rows referenced by open attempts
-- (open_refs is passed by the installer after reconciliation).
CREATE OR REPLACE FUNCTION audit_apply_retention(p_now timestamptz, p_open_refs bigint[] DEFAULT '{}')
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_cutoff timestamptz := p_now - interval '90 days';
    v_reset bigint;
    v_deleted bigint;
    v_summary bigint;
BEGIN
    SELECT max(sequence) INTO v_reset FROM audit_event WHERE action = 'keyring-reset-completed';

    WITH doomed AS (
        DELETE FROM audit_event e
        WHERE e.occurred_at < v_cutoff
          AND e.action <> 'enrolment-completed'
          AND e.sequence IS DISTINCT FROM v_reset
          AND NOT (e.sequence = ANY (p_open_refs))
        RETURNING 1
    )
    SELECT count(*) INTO v_deleted FROM doomed;

    INSERT INTO audit_event (occurred_at, actor_kind, actor_id, action, outcome, subject)
    VALUES (p_now, 'system', 'retention', 'audit-retention-applied', 'success', '')
    RETURNING sequence INTO v_summary;

    RETURN v_summary;
END
$$;

ALTER FUNCTION audit_apply_retention(timestamptz, bigint[]) OWNER TO aegis_audit_maint;
REVOKE ALL ON FUNCTION audit_apply_retention(timestamptz, bigint[]) FROM PUBLIC;
-- Only the installer's maintenance identity runs retention (SET ROLE aegis_audit_maint). aegis_app may not.
GRANT EXECUTE ON FUNCTION audit_apply_retention(timestamptz, bigint[]) TO aegis_audit_maint;
