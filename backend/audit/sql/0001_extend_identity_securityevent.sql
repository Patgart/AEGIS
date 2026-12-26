-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 DRAFT migration (DEC-030 P4: additive change to the real identity_securityevent). Isolated:
-- not part of any product migration; proven on a database migrated by the real Django migrations
-- (docs/architecture/wp-006-evidence/audit-sql-proof). For PO review (F-130).
--
-- The table is found by name, so the same file works in public (tests) and in the product schema
-- (aegis, deploy/bundle/db-init). Functions get the table's schema in their fixed search_path.
DO $mig$
DECLARE
    s text;
BEGIN
    SELECT n.nspname INTO s
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relname = 'identity_securityevent' AND c.relkind = 'r';
    IF s IS NULL THEN
        RAISE EXCEPTION 'identity_securityevent is not migrated yet';
    END IF;

    -- Additive: the actor kind. Legacy writers do not set it; the guard derives it from `actor`.
    EXECUTE format('ALTER TABLE %I.identity_securityevent ADD COLUMN IF NOT EXISTS actor_kind text', s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent DROP CONSTRAINT IF EXISTS audit_actor_kind_known$c$, s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent ADD CONSTRAINT audit_actor_kind_known
        CHECK (actor_kind IS NULL OR actor_kind IN ('user','service_account','host','anonymous','system'))$c$, s);

    -- Action and outcome: the product's constraint plus the WP-006 actions. Outcome uses the product's word.
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent DROP CONSTRAINT IF EXISTS identity_event_action_bounded$c$, s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent ADD CONSTRAINT identity_event_action_bounded
        CHECK (action IN ('enrolment-token-issued','enrolment-issue-refused','enrolment-completed',
        'enrolment-completion-refused','enrolment-completion-failed','sign-in-password-verified',
        'sign-in-completed','sign-in-failed','sign-in-failure-streak','recovery-code-used','totp-enrolled',
        'session-signed-out','session-expired','session-revoked','identity-unavailable',
        'host-recovery-completed','host-recovery-aborted','keyring-reset-completed','keyring-reset-aborted',
        'role-changed','binding-changed','group-membership-changed','service-account-changed',
        'token-issued','token-revoked','identity-availability-changed','key-rotated',
        'audit-retention-applied','audit-exported'))$c$, s);

    -- Application role: append and read only.
    EXECUTE format('REVOKE UPDATE, DELETE, TRUNCATE ON %I.identity_securityevent FROM aegis_app', s);
    EXECUTE format('GRANT SELECT, INSERT ON %I.identity_securityevent TO aegis_app', s);
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_audit_maint') THEN
        CREATE ROLE aegis_audit_maint NOLOGIN;
    END IF;

    -- Guard (F-109). Derives the actor kind for legacy writers. For aegis_app: the time is the database
    -- clock, host and system actors are refused except the two setup/reset writers the product uses today,
    -- and the maintenance-only actions are refused.
    EXECUTE format($g$
        CREATE OR REPLACE FUNCTION %1$I.audit_event_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, %1$I, pg_temp AS $$
        BEGIN
            IF NEW.actor_kind IS NULL THEN
                IF NEW.actor = 'anonymous' THEN NEW.actor_kind := 'anonymous';
                ELSIF NEW.actor = 'host' THEN NEW.actor_kind := 'host';
                ELSIF NEW.actor ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
                    NEW.actor_kind := 'user';
                ELSE
                    RAISE EXCEPTION 'audit: unknown actor' USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            IF current_user = 'aegis_app' THEN
                NEW.occurred_at := now();
                IF NEW.action IN ('key-rotated','audit-retention-applied','identity-availability-changed','audit-exported') THEN
                    RAISE EXCEPTION 'audit guard: action refused for the application role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NEW.actor_kind = 'system' THEN
                    RAISE EXCEPTION 'audit guard: system actor refused for the application role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NEW.actor_kind = 'host' AND NEW.action NOT IN ('enrolment-completed','keyring-reset-completed') THEN
                    RAISE EXCEPTION 'audit guard: host actor refused for this action'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            RETURN NEW;
        END
        $$$g$, s);
    EXECUTE format('DROP TRIGGER IF EXISTS audit_event_guard ON %I.identity_securityevent', s);
    EXECUTE format('CREATE TRIGGER audit_event_guard BEFORE INSERT ON %I.identity_securityevent
        FOR EACH ROW EXECUTE FUNCTION %I.audit_event_guard()', s, s);

    -- Retention (F-110). Owned by the migration owner; the maintenance role gets EXECUTE only.
    -- Derives time and pins in the database: the newest keyring reset is the highest id, not the
    -- physical order. Refuses nothing from the caller except the open attempt ids.
    EXECUTE format($r$
        CREATE OR REPLACE FUNCTION %1$I.audit_apply_retention(p_open_refs bigint[] DEFAULT '{}')
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, %1$I, pg_temp AS $$
        DECLARE
            v_cutoff timestamptz := now() - interval '90 days';
            v_reset bigint;
            v_deleted bigint;
            v_pinned bigint;
            v_summary bigint;
        BEGIN
            SELECT max(id) INTO v_reset FROM %1$I.identity_securityevent
            WHERE action = 'keyring-reset-completed';

            SELECT count(*) INTO v_pinned FROM %1$I.identity_securityevent e
            WHERE e.occurred_at < v_cutoff
              AND (e.action = 'enrolment-completed' OR e.id = v_reset OR e.id = ANY (p_open_refs));

            WITH doomed AS (
                DELETE FROM %1$I.identity_securityevent e
                WHERE e.occurred_at < v_cutoff
                  AND e.action <> 'enrolment-completed'
                  AND e.id IS DISTINCT FROM v_reset
                  AND NOT (e.id = ANY (p_open_refs))
                RETURNING 1
            )
            SELECT count(*) INTO v_deleted FROM doomed;

            INSERT INTO %1$I.identity_securityevent
                (occurred_at, actor, actor_kind, action, outcome, target, request_id)
            VALUES (now(), 'retention', 'system', 'audit-retention-applied', 'success',
                    format('deleted=%%s,pinned=%%s', v_deleted, v_pinned), '')
            RETURNING id INTO v_summary;

            RETURN v_summary;
        END
        $$$r$, s);
    EXECUTE format('REVOKE ALL ON FUNCTION %I.audit_apply_retention(bigint[]) FROM PUBLIC', s);
    EXECUTE format('GRANT EXECUTE ON FUNCTION %I.audit_apply_retention(bigint[]) TO aegis_audit_maint', s);
END
$mig$;
