# SPDX-License-Identifier: AGPL-3.0-only
# ruff: noqa: E501 - the SQL body is a string literal, reviewed as SQL
# WP-006 identity.0006 (DEC-096, PO-048): the one audit action list, the detail column, and the
# database guard of identity_securityevent. Additive: the check only widens, so the previous release
# keeps writing. The model operations keep Django's state equal to the database (PO-048 item 2).
# The SQL is idempotent and fails closed when aegis_audit_maint is missing (F-135).

from django.db import migrations, models

AUDIT_SQL = r"""
-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-006 (identity.0006, DEC-096): guard, grants, kind binding, detail bound, retention. The action
-- check and the detail column are in the Django model and migration operations (models stay equal).
-- Run by aegis_migrator. Requires the installer-created role aegis_audit_maint (F-135, no login).
-- Proven in docs/architecture/wp-006-evidence/audit-sql-proof.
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

    -- Binding of each action to the kinds that may write it (DEC-096, F-109, F-134). One list:
    -- the product's actions plus the WP-005, WP-007 and WP-006 names of DEC-096.
    EXECUTE format($f$
        CREATE OR REPLACE FUNCTION %1$I.audit_kind_allowed(a text, k text) RETURNS boolean
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog AS $$
        SELECT CASE
            WHEN k = 'anonymous' THEN a IN ('sign-in-failed','sign-in-failure-streak',
                'enrolment-completion-refused','enrolment-completion-failed','access-refused')
            WHEN k = 'host' THEN a IN ('enrolment-token-issued','enrolment-issue-refused',
                'host-recovery-completed','host-recovery-aborted','keyring-reset-completed',
                'keyring-reset-aborted','key-rotated','identity-availability-changed',
                'identity-unavailable','administrator-repaired')
            WHEN k = 'system' THEN a IN ('audit-retention-applied','credential-job-summary','job-cancelled')
            WHEN k IN ('user','service_account') THEN a IN ('enrolment-completed','sign-in-password-verified',
                'sign-in-completed','recovery-code-used','totp-enrolled','session-signed-out','session-expired',
                'session-revoked','role-created','role-changed','binding-added','binding-removed',
                'group-membership-changed','service-account-created','service-account-deactivated',
                'token-issued','token-revoked','destination-added','destination-changed','destination-removed',
                'destination-internal-authorised','credential-bound','credential-revoked','schedule-changed',
                'audit-exported','job-cancelled','access-refused')
            ELSE false END
        $$$f$, s);

    -- Detail (DEC-096): a JSON object of at most 2 KiB. Allowed keys per action: open item.
    EXECUTE format('ALTER TABLE %I.identity_securityevent DROP CONSTRAINT IF EXISTS identity_event_detail_bounded', s);
    EXECUTE format($c$ALTER TABLE %I.identity_securityevent ADD CONSTRAINT identity_event_detail_bounded
        CHECK (detail IS NULL OR (jsonb_typeof(detail) = 'object' AND octet_length(detail::text) <= 2048))$c$, s);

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
                IF NEW.action IN ('key-rotated','identity-availability-changed','audit-retention-applied','audit-exported','administrator-repaired') THEN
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
                        ),
                    )
                ),
                name="identity_event_action_bounded",
            ),
        ),
        migrations.RunSQL(AUDIT_SQL, reverse_sql=migrations.RunSQL.noop),
    ]
