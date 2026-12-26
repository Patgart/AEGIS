-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 DRAFT migration (DEC-030 P4: additive change to the real identity_securityevent). Isolated:
-- not part of any product migration. Run by aegis_migrator after the installer has created the roles
-- (deploy/bundle/db-init creates aegis_migrator and aegis_app; the installer must create
-- aegis_audit_maint, F-135). Proven in docs/architecture/wp-006-evidence/audit-sql-proof (PO-023).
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
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_audit_maint') THEN
        RAISE EXCEPTION 'role aegis_audit_maint must be created by the installer (F-135)';
    END IF;

    EXECUTE format('ALTER TABLE %I.identity_securityevent ADD COLUMN IF NOT EXISTS actor_kind text', s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent DROP CONSTRAINT IF EXISTS audit_actor_kind_known$c$, s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent ADD CONSTRAINT audit_actor_kind_known
        CHECK (actor_kind IS NULL OR actor_kind IN ('user','service_account','host','anonymous','system'))$c$, s);

    -- Action list: the product's list plus the WP-006 actions. Outcome words are unchanged.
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

    -- Grants (G3). Product defaults give aegis_app UPDATE and DELETE; they are revoked here.
    EXECUTE format('REVOKE ALL ON %I.identity_securityevent FROM aegis_app', s);
    EXECUTE format('GRANT SELECT, INSERT ON %I.identity_securityevent TO aegis_app', s);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO aegis_audit_maint', s);

    -- Kind of an actor, derived from the actor text. Writers cannot choose it (F-109).
    EXECUTE format($f$
        CREATE OR REPLACE FUNCTION %1$I.audit_actor_kind(a text) RETURNS text
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
        SELECT CASE
            WHEN a = 'anonymous' THEN 'anonymous'
            WHEN a = 'host' THEN 'host'
            WHEN a = 'retention' THEN 'system'
            WHEN a ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN 'user'
            ELSE NULL END
        $$$f$, s);

    -- Binding of each action to the kinds that may write it (F-109, F-134). Pairs are the product's
    -- writers today, plus the WP-006 actions. Host pairs are the product's host-command writers; the
    -- application role runs them too until a separate writer role exists (open, PO-023 item 4).
    EXECUTE format($f$
        CREATE OR REPLACE FUNCTION %1$I.audit_kind_allowed(a text, k text) RETURNS boolean
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
        SELECT CASE
            WHEN k = 'anonymous' THEN a IN ('sign-in-failed','sign-in-failure-streak',
                'enrolment-completion-refused','enrolment-completion-failed')
            WHEN k = 'host' THEN a IN ('enrolment-token-issued','enrolment-issue-refused',
                'host-recovery-completed','host-recovery-aborted','keyring-reset-completed',
                'keyring-reset-aborted','key-rotated','identity-availability-changed')
            WHEN k = 'system' THEN a = 'audit-retention-applied'
            WHEN k IN ('user','service_account') THEN a IN ('enrolment-completed','sign-in-password-verified',
                'sign-in-completed','recovery-code-used','totp-enrolled','session-expired','session-revoked',
                'session-signed-out','role-changed','binding-changed','group-membership-changed',
                'service-account-changed','token-issued','token-revoked','audit-exported')
            ELSE false END
        $$$f$, s);

    -- Guard. The kind is always derived. The pair must be allowed for any role. The application role
    -- additionally may not write the maintenance and key actions, and its event time is the database clock.
    EXECUTE format($g$
        CREATE OR REPLACE FUNCTION %1$I.audit_event_guard() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, %1$I, pg_temp AS $$
        BEGIN
            NEW.actor_kind := %1$I.audit_actor_kind(NEW.actor);
            IF NEW.actor_kind IS NULL THEN
                RAISE EXCEPTION 'audit: unknown actor' USING ERRCODE = 'check_violation';
            END IF;
            IF NOT %1$I.audit_kind_allowed(NEW.action, NEW.actor_kind) THEN
                RAISE EXCEPTION 'audit guard: actor kind %% may not write this action', NEW.actor_kind
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF current_user = 'aegis_app' THEN
                NEW.occurred_at := now();
                -- F-136: the application role cannot choose the id. A supplied value could outrank later
                -- markers (the newest reset marker is the highest id), so the id comes from the sequence.
                NEW.id := nextval(pg_get_serial_sequence(format('%%I.%%I', TG_TABLE_SCHEMA, TG_TABLE_NAME), 'id')::regclass);
                IF NEW.action IN ('key-rotated','identity-availability-changed','audit-retention-applied','audit-exported') THEN
                    RAISE EXCEPTION 'audit guard: action refused for the application role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            RETURN NEW;
        END
        $$$g$, s);
    EXECUTE format('DROP TRIGGER IF EXISTS audit_event_guard ON %I.identity_securityevent', s);
    EXECUTE format('CREATE TRIGGER audit_event_guard BEFORE INSERT ON %I.identity_securityevent
        FOR EACH ROW EXECUTE FUNCTION %I.audit_event_guard()', s, s);

    -- Retention. Owned by the migration owner; the maintenance role gets EXECUTE only. Time and pins are
    -- derived in the database. Reset markers are never deleted (all of them, not only the newest).
    EXECUTE format($r$
        CREATE OR REPLACE FUNCTION %1$I.audit_apply_retention(p_open_refs bigint[] DEFAULT '{}')
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, %1$I, pg_temp AS $$
        DECLARE
            v_cutoff timestamptz := now() - interval '90 days';
            v_deleted bigint;
            v_pinned bigint;
            v_summary bigint;
        BEGIN
            SELECT count(*) INTO v_pinned FROM %1$I.identity_securityevent e
            WHERE e.occurred_at < v_cutoff
              AND (e.action IN ('enrolment-completed','keyring-reset-completed') OR e.id = ANY (p_open_refs));

            WITH doomed AS (
                DELETE FROM %1$I.identity_securityevent e
                WHERE e.occurred_at < v_cutoff
                  AND e.action NOT IN ('enrolment-completed','keyring-reset-completed')
                  AND NOT (e.id = ANY (p_open_refs))
                RETURNING 1
            )
            SELECT count(*) INTO v_deleted FROM doomed;

            INSERT INTO %1$I.identity_securityevent
                (occurred_at, actor, action, outcome, target, request_id)
            VALUES (now(), 'retention', 'audit-retention-applied', 'success',
                    format('deleted=%%s,pinned=%%s', v_deleted, v_pinned), '')
            RETURNING id INTO v_summary;

            RETURN v_summary;
        END
        $$$r$, s);
    EXECUTE format('REVOKE ALL ON FUNCTION %I.audit_apply_retention(bigint[]) FROM PUBLIC', s);
    EXECUTE format('GRANT EXECUTE ON FUNCTION %I.audit_apply_retention(bigint[]) TO aegis_audit_maint', s);
END
$mig$;
