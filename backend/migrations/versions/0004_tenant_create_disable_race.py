"""Serialize tenant creation with account disabling (WP-003 follow-up, PO-005).

``tenant_create`` now checks that the nominated first administrator is active while
holding a share lock on its account row. ``account_set_disabled`` takes an exclusive
row lock on the target before its last-active-admin checks. Either the tenant commits
first and the disable sees the new admin membership, or the disable commits first and
tenant creation is refused, so no tenant can start with only a disabled administrator.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _schema() -> str:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings.db_schema


def upgrade() -> None:
    s = _schema()
    op.execute(f"""
CREATE OR REPLACE FUNCTION "{s}".tenant_create(
    p_actor uuid, p_id uuid, p_name text, p_admin uuid)
  RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    -- Check the first administrator at the write boundary, holding its row lock until
    -- commit so account_set_disabled (which takes FOR UPDATE) cannot interleave.
    PERFORM 1 FROM accounts WHERE id = p_admin AND disabled_at IS NULL FOR SHARE;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'refused: the first tenant admin must be an active account'
        USING ERRCODE = 'P0001', HINT = 'inactive_account';
    END IF;
    PERFORM set_config('aegis.tenant_id', p_id::text, true);
    INSERT INTO tenants (id, name) VALUES (p_id, p_name);
    INSERT INTO memberships (tenant_id, account_id, role) VALUES (p_id, p_admin, 'tenant_admin');
  END $$;

CREATE OR REPLACE FUNCTION "{s}".account_set_disabled(
    p_actor uuid, p_login text, p_disabled boolean)
  RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE
    target uuid; target_is_instance_admin boolean; t uuid; locked uuid[] := ARRAY[]::uuid[];
    saved_account text := coalesce(current_setting('aegis.account_id', true), '');
    saved_tenant text := coalesce(current_setting('aegis.tenant_id', true), '');
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    SELECT id, is_instance_admin INTO target, target_is_instance_admin
      FROM accounts WHERE login = p_login;
    IF target IS NULL THEN RETURN NULL; END IF;
    IF p_disabled THEN
      -- Lock order: instance admins, then tenants by id. Membership changes take only
      -- one tenant lock, so no cycle is possible.
      PERFORM pg_advisory_xact_lock(hashtextextended('aegis.instance_admins', 0));
      -- Row lock on the target account, shared with tenant_create: a concurrent tenant
      -- creation that nominates this account either commits first (and is seen by the
      -- membership checks below) or waits and then sees the account disabled.
      SELECT is_instance_admin INTO target_is_instance_admin
        FROM accounts WHERE id = target FOR UPDATE;
      IF target_is_instance_admin AND NOT EXISTS (
           SELECT 1 FROM accounts WHERE is_instance_admin AND disabled_at IS NULL AND id <> target)
      THEN
        RAISE EXCEPTION 'refused: % is the last active instance administrator', p_login
          USING ERRCODE = 'P0001', HINT = 'last_active_admin';
      END IF;
      -- The target's own memberships (policy memberships_own). Re-read after locking: a
      -- concurrent promotion may have made the target an admin of another tenant. A late
      -- out-of-order lock can only cause a detected deadlock, never a silent violation.
      PERFORM set_config('aegis.account_id', target::text, true);
      LOOP
        FOR t IN SELECT tenant_id FROM memberships
                 WHERE account_id = target AND role = 'tenant_admin'
                   AND tenant_id <> ALL (locked) ORDER BY tenant_id LOOP
          PERFORM lock_tenant_memberships(t);
          locked := locked || t;
        END LOOP;
        EXIT WHEN NOT EXISTS (
          SELECT 1 FROM memberships WHERE account_id = target AND role = 'tenant_admin'
            AND tenant_id <> ALL (locked));
      END LOOP;
      -- Per tenant (policy memberships_tenant): is another active admin left?
      FOREACH t IN ARRAY locked LOOP
        PERFORM set_config('aegis.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM memberships WHERE tenant_id = t AND account_id = target
                     AND role = 'tenant_admin')
           AND NOT EXISTS (
             SELECT 1 FROM memberships o JOIN accounts a ON a.id = o.account_id
             WHERE o.tenant_id = t AND o.role = 'tenant_admin'
               AND o.account_id <> target AND a.disabled_at IS NULL)
        THEN
          RAISE EXCEPTION 'refused: % is the last active tenant admin of tenant %', p_login, t
            USING ERRCODE = 'P0001', HINT = 'last_active_admin';
        END IF;
      END LOOP;
      PERFORM set_config('aegis.account_id', saved_account, true);
      PERFORM set_config('aegis.tenant_id', saved_tenant, true);
    END IF;
    UPDATE accounts SET disabled_at = CASE WHEN p_disabled THEN now() END WHERE id = target;
    IF p_disabled THEN
      UPDATE sessions SET revoked_at = now() WHERE account_id = target AND revoked_at IS NULL;
    END IF;
    RETURN target;
  END $$;
""")


def downgrade() -> None:
    s = _schema()
    op.execute(f"""
CREATE OR REPLACE FUNCTION "{s}".tenant_create(
    p_actor uuid, p_id uuid, p_name text, p_admin uuid)
  RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    PERFORM set_config('aegis.tenant_id', p_id::text, true);
    INSERT INTO tenants (id, name) VALUES (p_id, p_name);
    INSERT INTO memberships (tenant_id, account_id, role) VALUES (p_id, p_admin, 'tenant_admin');
  END $$;

CREATE OR REPLACE FUNCTION "{s}".account_set_disabled(
    p_actor uuid, p_login text, p_disabled boolean)
  RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE
    target uuid; target_is_instance_admin boolean; t uuid; locked uuid[] := ARRAY[]::uuid[];
    saved_account text := coalesce(current_setting('aegis.account_id', true), '');
    saved_tenant text := coalesce(current_setting('aegis.tenant_id', true), '');
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    SELECT id, is_instance_admin INTO target, target_is_instance_admin
      FROM accounts WHERE login = p_login;
    IF target IS NULL THEN RETURN NULL; END IF;
    IF p_disabled THEN
      -- Lock order: instance admins, then tenants by id. Membership changes take only
      -- one tenant lock, so no cycle is possible.
      PERFORM pg_advisory_xact_lock(hashtextextended('aegis.instance_admins', 0));
      IF target_is_instance_admin AND NOT EXISTS (
           SELECT 1 FROM accounts WHERE is_instance_admin AND disabled_at IS NULL AND id <> target)
      THEN
        RAISE EXCEPTION 'refused: % is the last active instance administrator', p_login
          USING ERRCODE = 'P0001', HINT = 'last_active_admin';
      END IF;
      -- The target's own memberships (policy memberships_own). Re-read after locking: a
      -- concurrent promotion may have made the target an admin of another tenant. A late
      -- out-of-order lock can only cause a detected deadlock, never a silent violation.
      PERFORM set_config('aegis.account_id', target::text, true);
      LOOP
        FOR t IN SELECT tenant_id FROM memberships
                 WHERE account_id = target AND role = 'tenant_admin'
                   AND tenant_id <> ALL (locked) ORDER BY tenant_id LOOP
          PERFORM lock_tenant_memberships(t);
          locked := locked || t;
        END LOOP;
        EXIT WHEN NOT EXISTS (
          SELECT 1 FROM memberships WHERE account_id = target AND role = 'tenant_admin'
            AND tenant_id <> ALL (locked));
      END LOOP;
      -- Per tenant (policy memberships_tenant): is another active admin left?
      FOREACH t IN ARRAY locked LOOP
        PERFORM set_config('aegis.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM memberships WHERE tenant_id = t AND account_id = target
                     AND role = 'tenant_admin')
           AND NOT EXISTS (
             SELECT 1 FROM memberships o JOIN accounts a ON a.id = o.account_id
             WHERE o.tenant_id = t AND o.role = 'tenant_admin'
               AND o.account_id <> target AND a.disabled_at IS NULL)
        THEN
          RAISE EXCEPTION 'refused: % is the last active tenant admin of tenant %', p_login, t
            USING ERRCODE = 'P0001', HINT = 'last_active_admin';
        END IF;
      END LOOP;
      PERFORM set_config('aegis.account_id', saved_account, true);
      PERFORM set_config('aegis.tenant_id', saved_tenant, true);
    END IF;
    UPDATE accounts SET disabled_at = CASE WHEN p_disabled THEN now() END WHERE id = target;
    IF p_disabled THEN
      UPDATE sessions SET revoked_at = now() WHERE account_id = target AND revoked_at IS NULL;
    END IF;
    RETURN target;
  END $$;
""")
