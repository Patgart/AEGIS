-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 proposed audit controls (DEC-030, COORD-20261222-PO-010): DISPOSABLE PROOF ONLY.
-- Applied by run.sh to a throwaway database migrated with the real identity migrations.
-- Roles: p6_owner (migrator, owns schema and tables), p6_app (application), p6_maint
-- (NOLOGIN, owns the retention function, the only role with DELETE), p6_host (host command:
-- may write protected actions and run retention), p6_other (no grants).

-- 1. The application keeps SELECT and INSERT only (G3): no UPDATE, DELETE, TRUNCATE,
--    REFERENCES or TRIGGER on the event table, and no UPDATE (setval) on its sequence.
REVOKE ALL ON aegis.identity_securityevent FROM p6_app;
GRANT SELECT, INSERT ON aegis.identity_securityevent TO p6_app;
REVOKE ALL ON SEQUENCE aegis.identity_securityevent_id_seq FROM p6_app;
GRANT USAGE, SELECT ON SEQUENCE aegis.identity_securityevent_id_seq TO p6_app;
GRANT USAGE ON SCHEMA aegis TO p6_host, p6_maint;
GRANT SELECT, INSERT ON aegis.identity_securityevent TO p6_host;
GRANT USAGE, SELECT ON SEQUENCE aegis.identity_securityevent_id_seq TO p6_host;
GRANT SELECT, DELETE ON aegis.identity_securityevent TO p6_maint;

-- 2. Insert guard (owner-owned, invoker rights): ids only from the sequence (no explicit id,
--    so nobody can place an event "after" the newest marker by choosing its id), and the
--    host-only actions (reset marker, host recovery) only from p6_host.
CREATE FUNCTION aegis.p6_event_insert_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM currval('aegis.identity_securityevent_id_seq'::regclass) THEN
        RAISE EXCEPTION 'event id not from the sequence' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.action IN ('keyring-reset-completed', 'keyring-reset-aborted',
                      'host-recovery-completed', 'host-recovery-aborted')
       AND NOT pg_has_role(current_user, 'p6_host', 'MEMBER') THEN
        RAISE EXCEPTION 'host-only event action' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
EXCEPTION WHEN object_not_in_prerequisite_state THEN  -- currval before any nextval
    RAISE EXCEPTION 'event id not from the sequence' USING ERRCODE = 'insufficient_privilege';
END $$;
ALTER FUNCTION aegis.p6_event_insert_guard() OWNER TO p6_owner;
REVOKE ALL ON FUNCTION aegis.p6_event_insert_guard() FROM PUBLIC;
CREATE TRIGGER p6_event_insert_guard BEFORE INSERT ON aegis.identity_securityevent
    FOR EACH ROW EXECUTE FUNCTION aegis.p6_event_insert_guard();

-- 3. Retention behind a NOLOGIN role (G5): SECURITY DEFINER, fixed search path, no PUBLIC
--    execute, refuses a cutoff inside the 90-day window, never deletes pinned events:
--    every enrolment-completed event (R15 evidence, including duplicates: ambiguity must
--    stay visible), the newest reset marker, and every event of an open attempt.
CREATE FUNCTION aegis.p6_apply_retention(cutoff timestamptz, open_attempts text[])
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE removed bigint;
BEGIN
    IF cutoff IS NULL OR cutoff > now() - interval '90 days' THEN
        RAISE EXCEPTION 'retention cutoff inside the 90-day window' USING ERRCODE = 'data_exception';
    END IF;
    DELETE FROM aegis.identity_securityevent e
    WHERE e.occurred_at < cutoff
      AND e.action <> 'enrolment-completed'
      AND e.id IS DISTINCT FROM (SELECT max(id) FROM aegis.identity_securityevent
                                 WHERE action = 'keyring-reset-completed')
      AND NOT (e.request_id = ANY (coalesce(open_attempts, ARRAY[]::text[])));
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END $$;
ALTER FUNCTION aegis.p6_apply_retention(timestamptz, text[]) OWNER TO p6_maint;
REVOKE ALL ON FUNCTION aegis.p6_apply_retention(timestamptz, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION aegis.p6_apply_retention(timestamptz, text[]) TO p6_host;
