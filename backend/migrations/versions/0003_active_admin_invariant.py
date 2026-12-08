"""Active-admin invariant and bounded login lockout (WP-003 re-review, PO-003).

- ``lock_tenant_memberships(tenant)``: the single advisory-lock key used by every
  change that can reduce a tenant's administrators (API membership changes and
  account disabling), so they serialize per tenant.
- ``account_set_disabled`` refuses to disable the last *active* instance administrator
  or the last active tenant admin of any tenant. It takes the instance-admin lock, then
  the affected tenants' locks in a fixed order.
- ``login_failed`` gains a failure window: failures older than the window no longer
  count, so a lock has an explicit recovery point. Callers no longer record failures
  while a login is locked (see app/identity/service.py).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _names() -> tuple[str, str]:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings.db_schema, settings.db_runtime_role


def upgrade() -> None:
    s, rt = _names()
    op.execute(f"""
CREATE FUNCTION "{s}".lock_tenant_memberships(p_tenant uuid) RETURNS void
  LANGUAGE sql VOLATILE
  AS $$
    SELECT pg_advisory_xact_lock(hashtextextended('aegis.memberships:' || p_tenant::text, 0))
  $$;

-- memberships has FORCE ROW LEVEL SECURITY, so this definer function sees rows only
-- through the context GUCs. It saves the caller's context and restores it before
-- returning; on an exception the transaction (or savepoint) rollback restores it.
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

DROP FUNCTION "{s}".login_failed(text, text, int, int, int);
CREATE FUNCTION "{s}".login_failed(p_login text, p_source text, p_threshold int,
                                   p_base_seconds int, p_max_seconds int, p_window_seconds int)
  RETURNS timestamptz
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE n int; until timestamptz;
  BEGIN
    INSERT INTO login_attempts AS la (login, source, failures, updated_at)
      VALUES (p_login, p_source, 1, now())
      ON CONFLICT (login, source) DO UPDATE
        SET failures = CASE
              WHEN la.updated_at < now() - make_interval(secs => p_window_seconds)
                   AND (la.locked_until IS NULL OR la.locked_until <= now())
              THEN 1 ELSE la.failures + 1 END,
            locked_until = CASE WHEN la.locked_until > now() THEN la.locked_until END,
            updated_at = now()
      RETURNING failures INTO n;
    IF n >= p_threshold THEN
      until := now() + make_interval(secs => least(
        p_max_seconds, p_base_seconds * power(2, least(n - p_threshold, 20))::bigint));
      UPDATE login_attempts SET locked_until = until WHERE login = p_login AND source = p_source;
    END IF;
    RETURN until;
  END $$;
""")
    for fn in ("lock_tenant_memberships(uuid)", "login_failed(text, text, int, int, int, int)"):
        op.execute(f'REVOKE ALL ON FUNCTION "{s}".{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION "{s}".{fn} TO "{rt}"')


def downgrade() -> None:
    s, rt = _names()
    op.execute(f"""
DROP FUNCTION "{s}".login_failed(text, text, int, int, int, int);
CREATE FUNCTION "{s}".login_failed(p_login text, p_source text, p_threshold int,
                                   p_base_seconds int, p_max_seconds int)
  RETURNS timestamptz
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE n int; until timestamptz;
  BEGIN
    INSERT INTO login_attempts AS la (login, source, failures, updated_at)
      VALUES (p_login, p_source, 1, now())
      ON CONFLICT (login, source) DO UPDATE
        SET failures = la.failures + 1, updated_at = now()
      RETURNING failures INTO n;
    IF n >= p_threshold THEN
      until := now() + make_interval(secs => least(
        p_max_seconds, p_base_seconds * power(2, least(n - p_threshold, 20))::bigint));
      UPDATE login_attempts SET locked_until = until WHERE login = p_login AND source = p_source;
    END IF;
    RETURN until;
  END $$;
REVOKE ALL ON FUNCTION "{s}".login_failed(text, text, int, int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION "{s}".login_failed(text, text, int, int, int) TO "{rt}";

CREATE OR REPLACE FUNCTION "{s}".account_set_disabled(
    p_actor uuid, p_login text, p_disabled boolean)
  RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE target uuid;
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    UPDATE accounts SET disabled_at = CASE WHEN p_disabled THEN now() END
      WHERE login = p_login RETURNING id INTO target;
    IF p_disabled THEN
      UPDATE sessions SET revoked_at = now() WHERE account_id = target AND revoked_at IS NULL;
    END IF;
    RETURN target;
  END $$;
DROP FUNCTION "{s}".lock_tenant_memberships(uuid);
""")
