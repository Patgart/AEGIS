"""Identity and tenant boundary (WP-003, ADR-0002).

Tables: accounts, tenants, memberships, sessions, login_attempts, instance_state,
audit_events. Row-level security isolates tenant-scoped rows using transaction-local
context (``aegis.account_id``, ``aegis.tenant_id``). Credentials and sessions are
reachable by the runtime role only through SECURITY DEFINER functions.

See docs/architecture/IDENTITY_AND_TENANCY.md.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0002"
down_revision: str | None = "0001"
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
    sql = f"""
-- Context helpers: unset or reset settings read back as '' on a pooled connection,
-- so they are mapped to NULL (no row matches NULL).
CREATE FUNCTION "{s}".ctx_tenant() RETURNS uuid LANGUAGE sql STABLE
  AS $$ SELECT NULLIF(current_setting('aegis.tenant_id', true), '')::uuid $$;
CREATE FUNCTION "{s}".ctx_account() RETURNS uuid LANGUAGE sql STABLE
  AS $$ SELECT NULLIF(current_setting('aegis.account_id', true), '')::uuid $$;

CREATE TABLE "{s}".accounts (
  id uuid PRIMARY KEY,
  login text NOT NULL UNIQUE CHECK (length(login) BETWEEN 1 AND 254),
  password_hash text NOT NULL,
  is_instance_admin boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  password_changed_at timestamptz NOT NULL DEFAULT now(),
  disabled_at timestamptz
);

CREATE TABLE "{s}".tenants (
  id uuid PRIMARY KEY,
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE "{s}".memberships (
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  account_id uuid NOT NULL REFERENCES "{s}".accounts (id) ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('tenant_admin', 'viewer')),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, account_id)
);
CREATE INDEX memberships_account_idx ON "{s}".memberships (account_id);

CREATE TABLE "{s}".sessions (
  id uuid PRIMARY KEY,
  token_hash bytea NOT NULL UNIQUE,
  account_id uuid NOT NULL REFERENCES "{s}".accounts (id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz
);
CREATE INDEX sessions_account_idx ON "{s}".sessions (account_id);

CREATE TABLE "{s}".login_attempts (
  login text NOT NULL,
  source text NOT NULL,
  failures integer NOT NULL DEFAULT 0,
  locked_until timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (login, source)
);

CREATE TABLE "{s}".instance_state (
  id smallint PRIMARY KEY CHECK (id = 1),
  bootstrapped_at timestamptz NOT NULL
);

CREATE TABLE "{s}".audit_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  scope text NOT NULL CHECK (scope IN ('instance', 'tenant')),
  tenant_id uuid REFERENCES "{s}".tenants (id),
  actor_type text NOT NULL CHECK (actor_type IN ('account', 'system', 'operator_cli', 'anonymous')),
  actor_id uuid,
  action text NOT NULL CHECK (action ~ '^[a-z_]+(\\.[a-z_]+)+$'),
  resource_type text,
  resource_id text,
  outcome text NOT NULL CHECK (outcome IN ('success', 'denied', 'failed')),
  request_id text,
  details jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  CHECK ((scope = 'tenant') = (tenant_id IS NOT NULL))
);
CREATE INDEX audit_events_tenant_idx ON "{s}".audit_events (tenant_id, occurred_at DESC);

-- Row-level security --------------------------------------------------------------
ALTER TABLE "{s}".memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE "{s}".memberships FORCE ROW LEVEL SECURITY;
CREATE POLICY memberships_tenant ON "{s}".memberships
  USING (tenant_id = "{s}".ctx_tenant()) WITH CHECK (tenant_id = "{s}".ctx_tenant());
CREATE POLICY memberships_own ON "{s}".memberships FOR SELECT
  USING (account_id = "{s}".ctx_account());

ALTER TABLE "{s}".tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE "{s}".tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenants_member ON "{s}".tenants FOR SELECT
  USING (id = "{s}".ctx_tenant() OR EXISTS (
    SELECT 1 FROM "{s}".memberships m
    WHERE m.tenant_id = tenants.id AND m.account_id = "{s}".ctx_account()));
-- The definer function tenant_create (owner) inserts with its own context set.
CREATE POLICY tenants_insert ON "{s}".tenants FOR INSERT
  WITH CHECK (id = "{s}".ctx_tenant());

ALTER TABLE "{s}".audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE "{s}".audit_events FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_read_tenant ON "{s}".audit_events FOR SELECT
  USING (tenant_id = "{s}".ctx_tenant());
CREATE POLICY audit_insert ON "{s}".audit_events FOR INSERT
  WITH CHECK (tenant_id IS NULL OR tenant_id = "{s}".ctx_tenant());

-- Runtime grants: narrower than the 0001 defaults -------------------------------
REVOKE ALL ON "{s}".accounts, "{s}".tenants, "{s}".sessions, "{s}".login_attempts,
  "{s}".instance_state, "{s}".audit_events FROM "{rt}";
GRANT SELECT (id, login, is_instance_admin, disabled_at) ON "{s}".accounts TO "{rt}";
GRANT SELECT ON "{s}".tenants TO "{rt}";
GRANT INSERT, SELECT ON "{s}".audit_events TO "{rt}";
-- memberships keeps SELECT/INSERT/UPDATE/DELETE from default privileges, under RLS.

-- Privileged, narrow entry points (SECURITY DEFINER, owned by the migrator) ------
CREATE FUNCTION "{s}".auth_lookup(p_login text)
  RETURNS TABLE (account_id uuid, password_hash text, disabled boolean)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$ SELECT id, password_hash, disabled_at IS NOT NULL FROM accounts WHERE login = p_login $$;

CREATE FUNCTION "{s}".login_locked_until(p_login text, p_source text)
  RETURNS timestamptz
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$ SELECT locked_until FROM login_attempts
        WHERE login = p_login AND source = p_source AND locked_until > now() $$;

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

CREATE FUNCTION "{s}".login_succeeded(p_login text, p_source text)
  RETURNS void
  LANGUAGE sql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$ DELETE FROM login_attempts WHERE login = p_login AND source = p_source $$;

CREATE FUNCTION "{s}".session_create(p_id uuid, p_token_hash bytea, p_account uuid,
                                     p_absolute_seconds int)
  RETURNS timestamptz
  LANGUAGE sql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$ INSERT INTO sessions (id, token_hash, account_id, expires_at)
        VALUES (p_id, p_token_hash, p_account, now() + make_interval(secs => p_absolute_seconds))
        RETURNING expires_at $$;

CREATE FUNCTION "{s}".session_resolve(p_token_hash bytea, p_idle_seconds int)
  RETURNS TABLE (session_id uuid, account_id uuid, expires_at timestamptz)
  LANGUAGE sql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$ UPDATE sessions s SET last_seen_at = now()
        FROM accounts a
        WHERE s.token_hash = p_token_hash AND a.id = s.account_id
          AND s.revoked_at IS NULL AND s.expires_at > now()
          AND s.last_seen_at > now() - make_interval(secs => p_idle_seconds)
          AND a.disabled_at IS NULL
        RETURNING s.id, s.account_id, s.expires_at $$;

CREATE FUNCTION "{s}".session_revoke(p_token_hash bytea)
  RETURNS uuid
  LANGUAGE sql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$ UPDATE sessions SET revoked_at = now()
        WHERE token_hash = p_token_hash AND revoked_at IS NULL RETURNING account_id $$;

CREATE FUNCTION "{s}".bootstrap_admin(p_id uuid, p_login text, p_password_hash text)
  RETURNS boolean
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE inserted int;
  BEGIN
    INSERT INTO instance_state (id, bootstrapped_at) VALUES (1, now()) ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS inserted = ROW_COUNT;
    IF inserted = 0 THEN RETURN false; END IF;
    INSERT INTO accounts (id, login, password_hash, is_instance_admin)
      VALUES (p_id, p_login, p_password_hash, true);
    RETURN true;
  END $$;

CREATE FUNCTION "{s}"._require_instance_admin(p_actor uuid)
  RETURNS void
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  BEGIN
    IF NOT EXISTS (SELECT 1 FROM accounts WHERE id = p_actor AND is_instance_admin
                   AND disabled_at IS NULL) THEN
      RAISE EXCEPTION 'actor is not an active instance administrator'
        USING ERRCODE = 'insufficient_privilege';
    END IF;
  END $$;

CREATE FUNCTION "{s}".account_create(p_actor uuid, p_id uuid, p_login text,
                                     p_password_hash text, p_instance_admin boolean)
  RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    INSERT INTO accounts (id, login, password_hash, is_instance_admin)
      VALUES (p_id, p_login, p_password_hash, p_instance_admin);
  END $$;

CREATE FUNCTION "{s}".account_set_password(p_actor uuid, p_login text, p_password_hash text)
  RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  DECLARE target uuid;
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    UPDATE accounts SET password_hash = p_password_hash, password_changed_at = now()
      WHERE login = p_login RETURNING id INTO target;
    UPDATE sessions SET revoked_at = now() WHERE account_id = target AND revoked_at IS NULL;
    RETURN target;
  END $$;

CREATE FUNCTION "{s}".account_set_disabled(p_actor uuid, p_login text, p_disabled boolean)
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

-- Creates a tenant and its first tenant administrator. Sets tenant context inside the
-- caller's transaction (transaction-local) so the RLS insert checks pass.
CREATE FUNCTION "{s}".tenant_create(p_actor uuid, p_id uuid, p_name text, p_admin uuid)
  RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = "{s}", pg_temp
  AS $$
  BEGIN
    PERFORM _require_instance_admin(p_actor);
    PERFORM set_config('aegis.tenant_id', p_id::text, true);
    INSERT INTO tenants (id, name) VALUES (p_id, p_name);
    INSERT INTO memberships (tenant_id, account_id, role) VALUES (p_id, p_admin, 'tenant_admin');
  END $$;
"""
    op.execute(sql)
    functions = [
        "auth_lookup(text)",
        "login_locked_until(text, text)",
        "login_failed(text, text, int, int, int)",
        "login_succeeded(text, text)",
        "session_create(uuid, bytea, uuid, int)",
        "session_resolve(bytea, int)",
        "session_revoke(bytea)",
        "bootstrap_admin(uuid, text, text)",
        "_require_instance_admin(uuid)",
        "account_create(uuid, uuid, text, text, boolean)",
        "account_set_password(uuid, text, text)",
        "account_set_disabled(uuid, text, boolean)",
        "tenant_create(uuid, uuid, text, uuid)",
    ]
    for fn in functions:
        op.execute(f'REVOKE ALL ON FUNCTION "{s}".{fn} FROM PUBLIC')
        if not fn.startswith("_"):
            op.execute(f'GRANT EXECUTE ON FUNCTION "{s}".{fn} TO "{rt}"')
    for fn in ("ctx_tenant()", "ctx_account()"):
        op.execute(f'REVOKE ALL ON FUNCTION "{s}".{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION "{s}".{fn} TO "{rt}"')


def downgrade() -> None:
    s, _ = _names()
    for fn in (
        "tenant_create(uuid, uuid, text, uuid)",
        "account_set_disabled(uuid, text, boolean)",
        "account_set_password(uuid, text, text)",
        "account_create(uuid, uuid, text, text, boolean)",
        "_require_instance_admin(uuid)",
        "bootstrap_admin(uuid, text, text)",
        "session_revoke(bytea)",
        "session_resolve(bytea, int)",
        "session_create(uuid, bytea, uuid, int)",
        "login_succeeded(text, text)",
        "login_failed(text, text, int, int, int)",
        "login_locked_until(text, text)",
        "auth_lookup(text)",
    ):
        op.execute(f'DROP FUNCTION "{s}".{fn}')
    op.execute(f'DROP POLICY tenants_member ON "{s}".tenants')
    for table in (
        "audit_events",
        "instance_state",
        "login_attempts",
        "sessions",
        "memberships",
        "tenants",
        "accounts",
    ):
        op.execute(f'DROP TABLE "{s}".{table}')
    op.execute(f'DROP FUNCTION "{s}".ctx_account()')
    op.execute(f'DROP FUNCTION "{s}".ctx_tenant()')
