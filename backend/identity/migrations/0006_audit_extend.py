# SPDX-License-Identifier: AGPL-3.0-only
# ruff: noqa: E501 - the SQL body is a string literal, reviewed as SQL
# WP-006 identity.0006 (DEC-096, DEC-098, PO-048, PO-053): the one audit action list, detail and
# actor_kind columns, and the database guard of identity_securityevent. Additive: the check only widens,
# so the previous release keeps writing. The model operations keep Django's state equal to the database.
# Irreversible (PO-053 F-173): the guard and trigger have no reverse; restore uses the dump.

from django.db import migrations, models

AUDIT_SQL = r"""

-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 (identity.0006, DEC-096, PO-053): guard, grants, kind binding, detail keys, retention.
-- The action check, the detail and actor_kind columns are Django operations in this migration, so
-- the model and the database stay equal. Irreversible by design (PO-053 F-173): no reverse SQL.
-- Requires the installer-created role aegis_audit_maint (F-135; NOLOGIN, PO-048).
DO $mig$
DECLARE
    s text;
BEGIN
    SELECT n.nspname INTO s
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.oid = to_regclass('identity_securityevent');
    IF s IS NULL THEN
        RAISE EXCEPTION 'identity_securityevent is not visible in the current schema';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_audit_maint') THEN
        RAISE EXCEPTION 'role aegis_audit_maint must be created by the installer (F-135)';
    END IF;

    EXECUTE format($c$ALTER TABLE %I.identity_securityevent DROP CONSTRAINT IF EXISTS audit_actor_kind_known$c$, s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent ADD CONSTRAINT audit_actor_kind_known
        CHECK (actor_kind IS NULL OR actor_kind IN ('user','host','anonymous','retention','worker','scheduler'))$c$, s);

    -- Grants: the application role appends and reads. UPDATE and DELETE are revoked (product defaults).
    EXECUTE format('REVOKE ALL ON %I.identity_securityevent FROM aegis_app', s);
    EXECUTE format('GRANT SELECT, INSERT ON %I.identity_securityevent TO aegis_app', s);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO aegis_audit_maint', s);

    -- Kind of an actor, derived from the actor text. Writers cannot choose it (F-109, F-172).
    EXECUTE format($f$
        CREATE OR REPLACE FUNCTION %1$I.audit_actor_kind(a text) RETURNS text
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
        SELECT CASE
            WHEN a = 'anonymous' THEN 'anonymous'
            WHEN a = 'host' THEN 'host'
            WHEN a = 'retention' THEN 'retention'
            WHEN a = 'worker' THEN 'worker'
            WHEN a = 'scheduler' THEN 'scheduler'
            WHEN a ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN 'user'
            ELSE NULL END
        $$$f$, s);

    -- Binding of each action to the kinds that may write it (DEC-096). Refusals are outcome rows.
    EXECUTE format($f$
        CREATE OR REPLACE FUNCTION %1$I.audit_kind_allowed(a text, k text) RETURNS boolean
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
        SELECT CASE
            WHEN k = 'anonymous' THEN a IN ('sign-in-failed','sign-in-failure-streak',
                'enrolment-completion-refused','enrolment-completion-failed','access-refused')
            WHEN k = 'host' THEN a IN ('enrolment-token-issued','enrolment-issue-refused',
                'host-recovery-completed','host-recovery-aborted','keyring-reset-completed',
                'keyring-reset-aborted','key-rotated','identity-availability-changed',
                'identity-unavailable','administrator-repaired','repair-disposition-recorded')
            WHEN k = 'retention' THEN a = 'audit-retention-applied'
            WHEN k = 'worker' THEN a IN ('credential-job-summary','job-cancelled')
            WHEN k = 'scheduler' THEN a = 'schedule-changed'
            WHEN k = 'user' THEN a IN ('enrolment-completed','sign-in-password-verified',
                'sign-in-completed','recovery-code-used','totp-enrolled','session-signed-out','session-expired',
                'session-revoked','role-created','role-changed','binding-added','binding-removed',
                'group-membership-changed','domain-group-created','service-account-created',
                'service-account-deactivated','token-issued','token-revoked','destination-added',
                'destination-changed','destination-removed','destination-internal-authorised',
                'credential-bound','credential-revoked','schedule-changed','audit-exported',
                'job-cancelled','access-refused','credential-value-set')
            ELSE false END
        $$$f$, s);

    -- Allowed detail keys per action (PO-053: belongs to this integration). No key outside the list.
    -- Actions not listed carry no detail at all. Values are identifiers, counts or closed codes.
    EXECUTE format($f$
        CREATE OR REPLACE FUNCTION %1$I.audit_detail_keys(a text) RETURNS text[]
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
        SELECT CASE
            WHEN a IN ('role-created','role-changed','administrator-repaired') THEN ARRAY['role']
            WHEN a IN ('binding-added','binding-removed') THEN ARRAY['binding','role']
            WHEN a = 'group-membership-changed' THEN ARRAY['group','change']
            WHEN a = 'domain-group-created' THEN ARRAY['group']
            WHEN a IN ('service-account-created','service-account-deactivated') THEN ARRAY['service_account']
            WHEN a IN ('token-issued','token-revoked') THEN ARRAY['token']
            WHEN a IN ('destination-added','destination-changed','destination-removed') THEN ARRAY['destination']
            WHEN a = 'destination-internal-authorised' THEN ARRAY['destination','scope']
            WHEN a IN ('credential-bound','credential-revoked') THEN ARRAY['credential','connector']
            WHEN a = 'credential-job-summary' THEN ARRAY['credential','connector','succeeded','failed','unavailable']
            WHEN a = 'job-cancelled' THEN ARRAY['job']
            WHEN a = 'schedule-changed' THEN ARRAY['schedule']
            WHEN a IN ('key-rotated','keyring-reset-completed','keyring-reset-aborted') THEN ARRAY['key_id']
            WHEN a = 'identity-availability-changed' THEN ARRAY['state']
            WHEN a = 'access-refused' THEN ARRAY['reason']
            WHEN a = 'audit-retention-applied' THEN ARRAY['deleted','pinned']
            WHEN a = 'audit-exported' THEN ARRAY['export_id','rows']
            WHEN a = 'repair-disposition-recorded' THEN ARRAY['disposition']
            WHEN a = 'credential-value-set' THEN ARRAY['credential','connector']
            ELSE ARRAY[]::text[] END
        $$$f$, s);

    -- Guard. Kind derived; pair must be bound; access-refused is a refusal; detail is a bounded object
    -- with allowed keys only. The application role may not write the maintenance, key and retention
    -- actions, nor the retention actor; its event time is the database clock.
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
            IF NEW.action = 'access-refused' AND NEW.outcome <> 'refused' THEN
                RAISE EXCEPTION 'audit guard: access-refused has outcome refused only'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.detail IS NOT NULL THEN
                IF jsonb_typeof(NEW.detail) <> 'object' OR octet_length(NEW.detail::text) > 2048 THEN
                    RAISE EXCEPTION 'audit guard: detail must be an object of at most 2 KiB'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF EXISTS (SELECT 1 FROM jsonb_object_keys(NEW.detail) AS k
                           WHERE k <> ALL (%1$I.audit_detail_keys(NEW.action))) THEN
                    RAISE EXCEPTION 'audit guard: detail key not allowed for this action'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            IF current_user = 'aegis_app' THEN
                NEW.occurred_at := now();
                -- F-136: the application role cannot choose the id (a client value could outrank later markers).
                NEW.id := nextval(pg_get_serial_sequence(format('%%I.%%I', TG_TABLE_SCHEMA, TG_TABLE_NAME), 'id')::regclass);
                IF NEW.action IN ('key-rotated','identity-availability-changed','audit-retention-applied','audit-exported') THEN
                    RAISE EXCEPTION 'audit guard: action refused for the application role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                IF NEW.actor_kind = 'retention' THEN
                    RAISE EXCEPTION 'audit guard: retention actor refused for the application role'
                        USING ERRCODE = 'insufficient_privilege';
                END IF;
                -- F-109 residual: host actions, administrator-repaired included (PO-053), stay writable here.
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
                (occurred_at, actor, action, outcome, target, request_id, detail)
            VALUES (now(), 'retention', 'audit-retention-applied', 'success',
                    format('deleted=%%s,pinned=%%s', v_deleted, v_pinned), '',
                    jsonb_build_object('deleted', v_deleted, 'pinned', v_pinned))
            RETURNING id INTO v_summary;

            RETURN v_summary;
        END
        $$$r$, s);
    EXECUTE format('REVOKE ALL ON FUNCTION %I.audit_apply_retention(bigint[]) FROM PUBLIC', s);
    EXECUTE format('GRANT EXECUTE ON FUNCTION %I.audit_apply_retention(bigint[]) TO aegis_audit_maint', s);
END
$mig$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0005_digest_session_store"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="securityevent",
            name="identity_event_action_bounded",
        ),
        migrations.AddField(
            model_name="securityevent",
            name="actor_kind",
            field=models.CharField(blank=True, max_length=16, null=True),
        ),
        migrations.AddField(
            model_name="securityevent",
            name="detail",
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="securityevent",
            name="action",
            field=models.CharField(
                choices=[
                    ("enrolment-token-issued", "Enrolment Token Issued"),
                    ("enrolment-issue-refused", "Enrolment Issue Refused"),
                    ("enrolment-completed", "Enrolment Completed"),
                    ("enrolment-completion-refused", "Enrolment Completion Refused"),
                    ("enrolment-completion-failed", "Enrolment Completion Failed"),
                    ("sign-in-password-verified", "Sign In Password Verified"),
                    ("sign-in-completed", "Sign In Completed"),
                    ("sign-in-failed", "Sign In Failed"),
                    ("sign-in-failure-streak", "Sign In Failure Streak"),
                    ("recovery-code-used", "Recovery Code Used"),
                    ("totp-enrolled", "Totp Enrolled"),
                    ("session-signed-out", "Session Signed Out"),
                    ("session-expired", "Session Expired"),
                    ("session-revoked", "Session Revoked"),
                    ("identity-unavailable", "Identity Unavailable"),
                    ("host-recovery-completed", "Host Recovery Completed"),
                    ("host-recovery-aborted", "Host Recovery Aborted"),
                    ("keyring-reset-completed", "Keyring Reset Completed"),
                    ("keyring-reset-aborted", "Keyring Reset Aborted"),
                    ("role-created", "Role Created"),
                    ("role-changed", "Role Changed"),
                    ("binding-added", "Binding Added"),
                    ("binding-removed", "Binding Removed"),
                    ("group-membership-changed", "Group Membership Changed"),
                    ("service-account-created", "Service Account Created"),
                    ("service-account-deactivated", "Service Account Deactivated"),
                    ("token-issued", "Token Issued"),
                    ("token-revoked", "Token Revoked"),
                    ("administrator-repaired", "Administrator Repaired"),
                    ("access-refused", "Access Refused"),
                    ("destination-added", "Destination Added"),
                    ("destination-changed", "Destination Changed"),
                    ("destination-removed", "Destination Removed"),
                    (
                        "destination-internal-authorised",
                        "Destination Internal Authorised",
                    ),
                    ("credential-bound", "Credential Bound"),
                    ("credential-revoked", "Credential Revoked"),
                    ("credential-job-summary", "Credential Job Summary"),
                    ("job-cancelled", "Job Cancelled"),
                    ("schedule-changed", "Schedule Changed"),
                    ("key-rotated", "Key Rotated"),
                    ("audit-retention-applied", "Audit Retention Applied"),
                    ("audit-exported", "Audit Exported"),
                    ("identity-availability-changed", "Identity Availability Changed"),
                    ("domain-group-created", "Domain Group Created"),
                    ("repair-disposition-recorded", "Repair Disposition Recorded"),
                    ("credential-value-set", "Credential Value Set"),
                ],
                max_length=64,
            ),
        ),
        migrations.AddConstraint(
            model_name="securityevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "action__in",
                        (
                            "enrolment-token-issued",
                            "enrolment-issue-refused",
                            "enrolment-completed",
                            "enrolment-completion-refused",
                            "enrolment-completion-failed",
                            "sign-in-password-verified",
                            "sign-in-completed",
                            "sign-in-failed",
                            "sign-in-failure-streak",
                            "recovery-code-used",
                            "totp-enrolled",
                            "session-signed-out",
                            "session-expired",
                            "session-revoked",
                            "identity-unavailable",
                            "host-recovery-completed",
                            "host-recovery-aborted",
                            "keyring-reset-completed",
                            "keyring-reset-aborted",
                            "role-created",
                            "role-changed",
                            "binding-added",
                            "binding-removed",
                            "group-membership-changed",
                            "service-account-created",
                            "service-account-deactivated",
                            "token-issued",
                            "token-revoked",
                            "administrator-repaired",
                            "access-refused",
                            "destination-added",
                            "destination-changed",
                            "destination-removed",
                            "destination-internal-authorised",
                            "credential-bound",
                            "credential-revoked",
                            "credential-job-summary",
                            "job-cancelled",
                            "schedule-changed",
                            "key-rotated",
                            "audit-retention-applied",
                            "audit-exported",
                            "identity-availability-changed",
                            "domain-group-created",
                            "repair-disposition-recorded",
                            "credential-value-set",
                        ),
                    )
                ),
                name="identity_event_action_bounded",
            ),
        ),
        migrations.RunSQL(AUDIT_SQL),
    ]
