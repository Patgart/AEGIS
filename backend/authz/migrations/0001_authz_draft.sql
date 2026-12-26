-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-005 DRAFT schema (COORD-20261226-PO-012, DEC-087). Disposable databases only; not applied
-- to any product database. Interfaces owned by WP-004 (principal_user view, domain ids) and by
-- WP-006 (audit) are narrow and replaceable; see the stream record.
CREATE SCHEMA IF NOT EXISTS authz;

CREATE TABLE authz.permission (
    key text PRIMARY KEY,
    scope text NOT NULL CHECK (scope IN ('scoped', 'global')),
    service_allowed boolean NOT NULL DEFAULT false
);

CREATE TABLE authz.role (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 80),
    builtin_key text UNIQUE,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE authz.role_permission (
    role_id uuid NOT NULL REFERENCES authz.role (id),
    permission_key text NOT NULL REFERENCES authz.permission (key),
    PRIMARY KEY (role_id, permission_key)
);

CREATE TABLE authz.domain_group (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 80)
);

-- domain_id: WP-011 owns the domain table; no foreign key is drafted here.
CREATE TABLE authz.domain_group_member (
    group_id uuid NOT NULL REFERENCES authz.domain_group (id),
    domain_id uuid NOT NULL,
    PRIMARY KEY (group_id, domain_id)
);

CREATE TABLE authz.binding (
    id uuid PRIMARY KEY,
    principal_kind text NOT NULL CHECK (principal_kind IN ('user', 'service_account')),
    principal_id uuid NOT NULL,
    role_id uuid NOT NULL REFERENCES authz.role (id),
    scope_kind text NOT NULL CHECK (scope_kind IN ('organisation', 'groups')),
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);

CREATE TABLE authz.binding_group (
    binding_id uuid NOT NULL REFERENCES authz.binding (id),
    group_id uuid NOT NULL REFERENCES authz.domain_group (id),
    PRIMARY KEY (binding_id, group_id)
);

-- Every binding change increments version under FOR UPDATE: the serialisation point of the
-- administrator repair (H4) and of binding changes.
CREATE TABLE authz.binding_set (
    id integer PRIMARY KEY CHECK (id = 1),
    version bigint NOT NULL DEFAULT 0
);
INSERT INTO authz.binding_set (id, version) VALUES (1, 0);

CREATE TABLE authz.service_account (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 80),
    issuer_id uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Digest only (SHA-256 of the bearer token, 32 bytes). The plaintext is returned once.
CREATE TABLE authz.service_account_token (
    id uuid PRIMARY KEY,
    service_account_id uuid NOT NULL REFERENCES authz.service_account (id),
    token_digest bytea NOT NULL UNIQUE CHECK (octet_length(token_digest) = 32),
    prefix text NOT NULL CHECK (char_length(prefix) BETWEEN 1 AND 24),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- R15 disposition rows (DEC-030/032, DEC-085). Append-only: enforced by trigger as well as by
-- the grants in 0002 (defence in depth).
CREATE TABLE authz.r15_disposition (
    sequence bigint PRIMARY KEY CHECK (sequence >= 1),
    rule text NOT NULL,
    installation text NOT NULL,
    condition text NOT NULL CHECK (condition IN ('proven', 'missing', 'ambiguous', 'superseded')),
    evidence_event bigint,
    evidence_digest text NOT NULL CHECK (char_length(evidence_digest) = 64),
    row_digest text NOT NULL CHECK (char_length(row_digest) = 64),
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION authz.r15_disposition_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'authz.r15_disposition is append-only'
        USING ERRCODE = 'insufficient_privilege';
END;
$$;

CREATE TRIGGER r15_disposition_no_change
BEFORE UPDATE OR DELETE ON authz.r15_disposition
FOR EACH ROW EXECUTE FUNCTION authz.r15_disposition_immutable();

-- Draft audit sink. WP-006 owns the real store; the repair writes through the narrow interface
-- in authz/audit.py, inside the same transaction.
CREATE TABLE authz.audit_draft (
    id bigserial PRIMARY KEY,
    action text NOT NULL,
    actor text NOT NULL,
    subject text NOT NULL,
    detail text NOT NULL,
    outcome text NOT NULL DEFAULT 'success' CHECK (outcome IN ('success', 'refused')),
    occurred_at timestamptz NOT NULL DEFAULT now()
);

-- Principal state. WP-004 owns the real account table and provides this projection; the test
-- schema supplies it. Only columns the policy needs are read.
-- (Expected: authz.principal_user (id uuid, username text, is_active boolean,
--  needs_reenrolment boolean).)

-- Evidence for R15 (WP-004 projection of identity_securityevent and enrolment rows).
-- Expected: authz.r15_evidence (event_id bigint, actor_id uuid, action text, outcome text,
--  target text, occurred_at timestamptz, account_created_at timestamptz,
--  enrolment_state text, enrolment_token_version bigint, enrolment_completed_at timestamptz).

-- plpgsql: the body refers to authz.principal_user, which WP-004 provides, so it is not
-- validated when this migration runs.
CREATE FUNCTION authz.principal_active(p_kind text, p_id uuid) RETURNS boolean
LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF p_kind = 'user' THEN
        RETURN EXISTS (
            SELECT 1 FROM authz.principal_user u
            WHERE u.id = p_id AND u.is_active AND NOT u.needs_reenrolment);
    ELSIF p_kind = 'service_account' THEN
        RETURN EXISTS (
            SELECT 1 FROM authz.service_account s
            WHERE s.id = p_id AND s.is_active AND s.expires_at > now());
    END IF;
    RETURN false;
END;
$$;

-- Organisation-scope grant for a permission (covers every domain, and organisation objects).
CREATE FUNCTION authz.org_grant(p_kind text, p_id uuid, p_perm text) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1
        FROM authz.binding b
        JOIN authz.role_permission rp ON rp.role_id = b.role_id
        WHERE b.principal_kind = p_kind AND b.principal_id = p_id
          AND b.revoked_at IS NULL AND b.scope_kind = 'organisation'
          AND rp.permission_key = p_perm);
$$;

-- Domains covered for a permission: union over the member groups of the group-scoped bindings.
CREATE FUNCTION authz.covered_domains(p_kind text, p_id uuid, p_perm text) RETURNS SETOF uuid
LANGUAGE sql STABLE AS $$
    SELECT DISTINCT m.domain_id
    FROM authz.binding b
    JOIN authz.role_permission rp ON rp.role_id = b.role_id
    JOIN authz.binding_group bg ON bg.binding_id = b.id
    JOIN authz.domain_group_member m ON m.group_id = bg.group_id
    WHERE b.principal_kind = p_kind AND b.principal_id = p_id
      AND b.revoked_at IS NULL AND b.scope_kind = 'groups'
      AND rp.permission_key = p_perm;
$$;

-- R5: capability. Any live binding holds the permission; a global permission needs an
-- organisation-scope binding (R4). Principal must be active (R2).
CREATE FUNCTION authz.has_capability(p_kind text, p_id uuid, p_perm text) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT authz.principal_active(p_kind, p_id) AND EXISTS (
        SELECT 1
        FROM authz.binding b
        JOIN authz.role_permission rp ON rp.role_id = b.role_id
        JOIN authz.permission p ON p.key = rp.permission_key
        WHERE b.principal_kind = p_kind AND b.principal_id = p_id
          AND b.revoked_at IS NULL AND rp.permission_key = p_perm
          AND (b.scope_kind = 'organisation' OR p.scope = 'scoped'));
$$;

-- R6/R8: visibility predicate for list, search, aggregate and export queries. The principal
-- must be active. An object is visible when the organisation grant applies, or when it has at
-- least one domain anchor and every anchor is a covered, non-NULL domain (all-of). An object
-- without anchors needs the organisation grant. A NULL anchor is never visible (F-120).
CREATE FUNCTION authz.object_visible(p_kind text, p_id uuid, p_perm text, p_anchors uuid[])
RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT authz.principal_active(p_kind, p_id)
       AND NOT EXISTS (SELECT 1 FROM unnest(p_anchors) AS a(domain_id) WHERE a.domain_id IS NULL)
       AND (
        authz.org_grant(p_kind, p_id, p_perm) OR (
            cardinality(p_anchors) > 0 AND NOT EXISTS (
                SELECT 1 FROM unnest(p_anchors) AS a(domain_id)
                WHERE a.domain_id NOT IN (SELECT authz.covered_domains(p_kind, p_id, p_perm)))));
$$;

-- Set form of the same predicate for list, search and aggregate queries. The principal, the
-- organisation grant and the covered domains are evaluated once per query (one function scan),
-- not once per row. Same rules as object_visible; the test suite checks that both agree.
CREATE FUNCTION authz.visibility_scope(p_kind text, p_id uuid, p_perm text)
RETURNS TABLE (principal_ok boolean, all_objects boolean, domains uuid[])
LANGUAGE sql STABLE AS $$
    SELECT authz.principal_active(p_kind, p_id),
           authz.org_grant(p_kind, p_id, p_perm),
           COALESCE(ARRAY(SELECT authz.covered_domains(p_kind, p_id, p_perm)), '{}'::uuid[]);
$$;

-- F-128: built-in role permissions and revoked bindings are immutable by direct SQL too. The
-- seeding step runs as the installer's owner (not these roles), so it is not affected.
CREATE FUNCTION authz.refuse_builtin_role_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF current_user IN ('authz_app', 'authz_migration') AND (
        (TG_OP <> 'DELETE' AND EXISTS (
            SELECT 1 FROM authz.role r WHERE r.id = NEW.role_id AND r.builtin_key IS NOT NULL))
        OR (TG_OP <> 'INSERT' AND EXISTS (
            SELECT 1 FROM authz.role r WHERE r.id = OLD.role_id AND r.builtin_key IS NOT NULL)))
    THEN
        RAISE EXCEPTION 'built-in role permissions are immutable'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER role_permission_builtin_immutable
BEFORE INSERT OR UPDATE OR DELETE ON authz.role_permission
FOR EACH ROW EXECUTE FUNCTION authz.refuse_builtin_role_change();

CREATE FUNCTION authz.revocation_is_final() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at THEN
        RAISE EXCEPTION 'a revoked row stays revoked'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER binding_revocation_final
BEFORE UPDATE ON authz.binding
FOR EACH ROW EXECUTE FUNCTION authz.revocation_is_final();

CREATE TRIGGER token_revocation_final
BEFORE UPDATE ON authz.service_account_token
FOR EACH ROW EXECUTE FUNCTION authz.revocation_is_final();

-- PO-023 F-133: a deactivated service account stays deactivated; a built-in role key is set by
-- the installer only, never by the application or migration roles.
CREATE FUNCTION authz.deactivation_is_final() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.is_active = false AND NEW.is_active = true THEN
        RAISE EXCEPTION 'a deactivated service account stays deactivated'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER service_account_deactivation_final
BEFORE UPDATE ON authz.service_account
FOR EACH ROW EXECUTE FUNCTION authz.deactivation_is_final();

CREATE FUNCTION authz.refuse_builtin_key_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF current_user IN ('authz_app', 'authz_migration') AND NEW.builtin_key IS NOT NULL
       AND (TG_OP = 'INSERT' OR NEW.builtin_key IS DISTINCT FROM OLD.builtin_key) THEN
        RAISE EXCEPTION 'built-in roles are created by the installer only'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER role_builtin_key_installer_only
BEFORE INSERT OR UPDATE ON authz.role
FOR EACH ROW EXECUTE FUNCTION authz.refuse_builtin_key_change();

-- PO-028 (upgrade): one active organisation administrator binding per account and role. The
-- installation's first administrator is bound at most once, even if the upgrade is repeated.
CREATE UNIQUE INDEX binding_one_active_organisation_grant
ON authz.binding (principal_kind, principal_id, role_id)
WHERE revoked_at IS NULL AND scope_kind = 'organisation';
