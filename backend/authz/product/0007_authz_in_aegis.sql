-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-005 product migration draft (COORD-20261226-PO-057, DEC-098 follow-up). NOT APPLIED. It is
-- drafted to follow identity.0006 (WP-004) and to run after the WP-006 audit migration, as
-- aegis_migrator, in schema aegis. It is generated from 0001 and 0002 with: authz -> aegis,
-- authz_app -> aegis_app, authz_migration -> aegis_migrator, and the generic ALL ... IN SCHEMA
-- statements replaced by named objects so that no product object outside this list is touched.
-- Irreversible: there is no down step. Return to the previous release uses the dump taken before
-- the update (aegis_ops, ADR-033), and the additive schema is ignored by the previous release.
-- Re-running fails at the first CREATE TABLE (idempotence is by the installer's update marker).
-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-005 DRAFT schema (COORD-20261226-PO-012, DEC-087). Disposable databases only; not applied
-- to any product database. Interfaces owned by WP-004 (principal_user view, domain ids) and by
-- WP-006 (audit) are narrow and replaceable; see the stream record.
-- schema aegis exists: created by deploy/bundle/db-init/10-aegis-roles.sh (owner aegis_migrator).

CREATE TABLE aegis.permission (
    key text PRIMARY KEY,
    scope text NOT NULL CHECK (scope IN ('scoped', 'global')),
    service_allowed boolean NOT NULL DEFAULT false
);

CREATE TABLE aegis.role (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 80),
    builtin_key text UNIQUE,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE aegis.role_permission (
    role_id uuid NOT NULL REFERENCES aegis.role (id),
    permission_key text NOT NULL REFERENCES aegis.permission (key),
    PRIMARY KEY (role_id, permission_key)
);

CREATE TABLE aegis.domain_group (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 80)
);

-- domain_id: WP-011 owns the domain table; no foreign key is drafted here.
CREATE TABLE aegis.domain_group_member (
    group_id uuid NOT NULL REFERENCES aegis.domain_group (id),
    domain_id uuid NOT NULL,
    PRIMARY KEY (group_id, domain_id)
);

CREATE TABLE aegis.binding (
    id uuid PRIMARY KEY,
    principal_kind text NOT NULL CHECK (principal_kind IN ('user', 'service_account')),
    principal_id uuid NOT NULL,
    role_id uuid NOT NULL REFERENCES aegis.role (id),
    scope_kind text NOT NULL CHECK (scope_kind IN ('organisation', 'groups')),
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);

CREATE TABLE aegis.binding_group (
    binding_id uuid NOT NULL REFERENCES aegis.binding (id),
    group_id uuid NOT NULL REFERENCES aegis.domain_group (id),
    PRIMARY KEY (binding_id, group_id)
);

-- Every binding change increments version under FOR UPDATE: the serialisation point of the
-- administrator repair (H4) and of binding changes.
CREATE TABLE aegis.binding_set (
    id integer PRIMARY KEY CHECK (id = 1),
    version bigint NOT NULL DEFAULT 0
);
INSERT INTO aegis.binding_set (id, version) VALUES (1, 0);

CREATE TABLE aegis.service_account (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 80),
    issuer_id uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Digest only (SHA-256 of the bearer token, 32 bytes). The plaintext is returned once.
CREATE TABLE aegis.service_account_token (
    id uuid PRIMARY KEY,
    service_account_id uuid NOT NULL REFERENCES aegis.service_account (id),
    token_digest bytea NOT NULL UNIQUE CHECK (octet_length(token_digest) = 32),
    prefix text NOT NULL CHECK (char_length(prefix) BETWEEN 1 AND 24),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- R15 disposition rows (DEC-030/032, DEC-085). Append-only: enforced by trigger as well as by
-- the grants in 0002 (defence in depth).
CREATE TABLE aegis.r15_disposition (
    sequence bigint PRIMARY KEY CHECK (sequence >= 1),
    rule text NOT NULL,
    installation text NOT NULL,
    condition text NOT NULL CHECK (condition IN ('proven', 'missing', 'ambiguous', 'superseded')),
    evidence_event bigint,
    evidence_digest text NOT NULL CHECK (char_length(evidence_digest) = 64),
    row_digest text NOT NULL CHECK (char_length(row_digest) = 64),
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION aegis.r15_disposition_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'aegis.r15_disposition is append-only'
        USING ERRCODE = 'insufficient_privilege';
END;
$$;

CREATE TRIGGER r15_disposition_no_change
BEFORE UPDATE OR DELETE ON aegis.r15_disposition
FOR EACH ROW EXECUTE FUNCTION aegis.r15_disposition_immutable();

-- Draft audit sink. WP-006 owns the real store; the repair writes through the narrow interface
-- in authz/audit.py, inside the same transaction.
CREATE TABLE aegis.audit_draft (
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
-- (Expected: aegis.principal_user (id uuid, username text, is_active boolean,
--  needs_reenrolment boolean).)

-- Evidence for R15 (WP-004 projection of identity_securityevent and enrolment rows).
-- Expected: aegis.r15_evidence (event_id bigint, actor_id uuid, action text, outcome text,
--  target text, occurred_at timestamptz, account_created_at timestamptz,
--  enrolment_state text, enrolment_token_version bigint, enrolment_completed_at timestamptz).

-- plpgsql: the body refers to aegis.principal_user, which WP-004 provides, so it is not
-- validated when this migration runs.
CREATE FUNCTION aegis.principal_active(p_kind text, p_id uuid) RETURNS boolean
LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF p_kind = 'user' THEN
        RETURN EXISTS (
            SELECT 1 FROM aegis.principal_user u
            WHERE u.id = p_id AND u.is_active AND NOT u.needs_reenrolment);
    ELSIF p_kind = 'service_account' THEN
        RETURN EXISTS (
            SELECT 1 FROM aegis.service_account s
            WHERE s.id = p_id AND s.is_active AND s.expires_at > now());
    END IF;
    RETURN false;
END;
$$;

-- Organisation-scope grant for a permission (covers every domain, and organisation objects).
CREATE FUNCTION aegis.org_grant(p_kind text, p_id uuid, p_perm text) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1
        FROM aegis.binding b
        JOIN aegis.role_permission rp ON rp.role_id = b.role_id
        WHERE b.principal_kind = p_kind AND b.principal_id = p_id
          AND b.revoked_at IS NULL AND b.scope_kind = 'organisation'
          AND rp.permission_key = p_perm);
$$;

-- Domains covered for a permission: union over the member groups of the group-scoped bindings.
CREATE FUNCTION aegis.covered_domains(p_kind text, p_id uuid, p_perm text) RETURNS SETOF uuid
LANGUAGE sql STABLE AS $$
    SELECT DISTINCT m.domain_id
    FROM aegis.binding b
    JOIN aegis.role_permission rp ON rp.role_id = b.role_id
    JOIN aegis.binding_group bg ON bg.binding_id = b.id
    JOIN aegis.domain_group_member m ON m.group_id = bg.group_id
    WHERE b.principal_kind = p_kind AND b.principal_id = p_id
      AND b.revoked_at IS NULL AND b.scope_kind = 'groups'
      AND rp.permission_key = p_perm;
$$;

-- R5: capability. Any live binding holds the permission; a global permission needs an
-- organisation-scope binding (R4). Principal must be active (R2).
CREATE FUNCTION aegis.has_capability(p_kind text, p_id uuid, p_perm text) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT aegis.principal_active(p_kind, p_id) AND EXISTS (
        SELECT 1
        FROM aegis.binding b
        JOIN aegis.role_permission rp ON rp.role_id = b.role_id
        JOIN aegis.permission p ON p.key = rp.permission_key
        WHERE b.principal_kind = p_kind AND b.principal_id = p_id
          AND b.revoked_at IS NULL AND rp.permission_key = p_perm
          AND (b.scope_kind = 'organisation' OR p.scope = 'scoped'));
$$;

-- R6/R8: visibility predicate for list, search, aggregate and export queries. The principal
-- must be active. An object is visible when the organisation grant applies, or when it has at
-- least one domain anchor and every anchor is a covered, non-NULL domain (all-of). An object
-- without anchors needs the organisation grant. A NULL anchor is never visible (F-120).
CREATE FUNCTION aegis.object_visible(p_kind text, p_id uuid, p_perm text, p_anchors uuid[])
RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT aegis.principal_active(p_kind, p_id)
       AND NOT EXISTS (SELECT 1 FROM unnest(p_anchors) AS a(domain_id) WHERE a.domain_id IS NULL)
       AND (
        aegis.org_grant(p_kind, p_id, p_perm) OR (
            cardinality(p_anchors) > 0 AND NOT EXISTS (
                SELECT 1 FROM unnest(p_anchors) AS a(domain_id)
                WHERE a.domain_id NOT IN (SELECT aegis.covered_domains(p_kind, p_id, p_perm)))));
$$;

-- Set form of the same predicate for list, search and aggregate queries. The principal, the
-- organisation grant and the covered domains are evaluated once per query (one function scan),
-- not once per row. Same rules as object_visible; the test suite checks that both agree.
CREATE FUNCTION aegis.visibility_scope(p_kind text, p_id uuid, p_perm text)
RETURNS TABLE (principal_ok boolean, all_objects boolean, domains uuid[])
LANGUAGE sql STABLE AS $$
    SELECT aegis.principal_active(p_kind, p_id),
           aegis.org_grant(p_kind, p_id, p_perm),
           COALESCE(ARRAY(SELECT aegis.covered_domains(p_kind, p_id, p_perm)), '{}'::uuid[]);
$$;

-- F-128: built-in role permissions and revoked bindings are immutable by direct SQL too. The
-- seeding step runs as the installer's owner (not these roles), so it is not affected.
CREATE FUNCTION aegis.refuse_builtin_role_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF current_user IN ('aegis_app', 'aegis_migrator') AND (
        (TG_OP <> 'DELETE' AND EXISTS (
            SELECT 1 FROM aegis.role r WHERE r.id = NEW.role_id AND r.builtin_key IS NOT NULL))
        OR (TG_OP <> 'INSERT' AND EXISTS (
            SELECT 1 FROM aegis.role r WHERE r.id = OLD.role_id AND r.builtin_key IS NOT NULL)))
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
BEFORE INSERT OR UPDATE OR DELETE ON aegis.role_permission
FOR EACH ROW EXECUTE FUNCTION aegis.refuse_builtin_role_change();

CREATE FUNCTION aegis.revocation_is_final() RETURNS trigger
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
BEFORE UPDATE ON aegis.binding
FOR EACH ROW EXECUTE FUNCTION aegis.revocation_is_final();

CREATE TRIGGER token_revocation_final
BEFORE UPDATE ON aegis.service_account_token
FOR EACH ROW EXECUTE FUNCTION aegis.revocation_is_final();

-- PO-023 F-133: a deactivated service account stays deactivated; a built-in role key is set by
-- the installer only, never by the application or migration roles.
CREATE FUNCTION aegis.deactivation_is_final() RETURNS trigger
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
BEFORE UPDATE ON aegis.service_account
FOR EACH ROW EXECUTE FUNCTION aegis.deactivation_is_final();

CREATE FUNCTION aegis.refuse_builtin_key_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF current_user IN ('aegis_app', 'aegis_migrator') AND NEW.builtin_key IS NOT NULL
       AND (TG_OP = 'INSERT' OR NEW.builtin_key IS DISTINCT FROM OLD.builtin_key) THEN
        RAISE EXCEPTION 'built-in roles are created by the installer only'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER role_builtin_key_installer_only
BEFORE INSERT OR UPDATE ON aegis.role
FOR EACH ROW EXECUTE FUNCTION aegis.refuse_builtin_key_change();

-- PO-028 (upgrade): one active organisation administrator binding per account and role. The
-- installation's first administrator is bound at most once, even if the upgrade is repeated.
CREATE UNIQUE INDEX binding_one_active_organisation_grant
ON aegis.binding (principal_kind, principal_id, role_id)
WHERE revoked_at IS NULL AND scope_kind = 'organisation';

-- ---- REVOKE before GRANT ----
-- REVOKE before GRANT (PO-057). The product grants aegis_app DML on every new table of schema
-- aegis (10-aegis-roles.sh: ALTER DEFAULT PRIVILEGES). Strip that from exactly the objects below,
-- then grant the least-privilege set of 0002. Only these named objects are touched.
REVOKE ALL ON aegis.permission FROM aegis_app;
REVOKE ALL ON aegis.role FROM aegis_app;
REVOKE ALL ON aegis.role_permission FROM aegis_app;
REVOKE ALL ON aegis.domain_group FROM aegis_app;
REVOKE ALL ON aegis.domain_group_member FROM aegis_app;
REVOKE ALL ON aegis.binding FROM aegis_app;
REVOKE ALL ON aegis.binding_group FROM aegis_app;
REVOKE ALL ON aegis.binding_set FROM aegis_app;
REVOKE ALL ON aegis.service_account FROM aegis_app;
REVOKE ALL ON aegis.service_account_token FROM aegis_app;
REVOKE ALL ON aegis.r15_disposition FROM aegis_app;
REVOKE ALL ON aegis.audit_draft FROM aegis_app;
REVOKE ALL ON SEQUENCE aegis.audit_draft_id_seq FROM aegis_app;

-- ---- least-privilege grants (from 0002) ----
-- SPDX-License-Identifier: AGPL-3.0-only
-- Least-privilege grants (F-121). Roles are created by the installer and by the disposable test
-- setup. Two operating roles:
--   aegis_app       administration and policy decisions (the application)
--   aegis_migrator host maintenance: the R15 disposition row and the administrator repair
-- Neither role may update or delete disposition rows; the trigger in 0001 refuses it anyway.
REVOKE ALL ON SCHEMA aegis FROM PUBLIC;
REVOKE ALL ON aegis.permission, aegis.role, aegis.role_permission, aegis.domain_group, aegis.domain_group_member, aegis.binding, aegis.binding_group, aegis.binding_set, aegis.service_account, aegis.service_account_token, aegis.r15_disposition, aegis.audit_draft FROM PUBLIC;
REVOKE ALL ON FUNCTION aegis.r15_disposition_immutable, aegis.principal_active, aegis.org_grant, aegis.covered_domains, aegis.has_capability, aegis.object_visible, aegis.visibility_scope, aegis.refuse_builtin_role_change, aegis.revocation_is_final, aegis.deactivation_is_final, aegis.refuse_builtin_key_change FROM PUBLIC;
REVOKE ALL ON SEQUENCE aegis.audit_draft_id_seq FROM PUBLIC;

GRANT USAGE ON SCHEMA aegis TO aegis_app, aegis_migrator;

-- Decision functions (no write, no privilege beyond their reads).
GRANT EXECUTE ON FUNCTION aegis.principal_active(text, uuid),
    aegis.org_grant(text, uuid, text),
    aegis.covered_domains(text, uuid, text),
    aegis.has_capability(text, uuid, text),
    aegis.object_visible(text, uuid, text, uuid[]),
    aegis.visibility_scope(text, uuid, text)
    TO aegis_app, aegis_migrator;

-- Application role: reads for policy and administration.
GRANT SELECT ON aegis.permission, aegis.role, aegis.role_permission, aegis.domain_group,
    aegis.domain_group_member, aegis.binding, aegis.binding_group, aegis.binding_set,
    aegis.service_account, aegis.service_account_token TO aegis_app;

-- Application role: administration writes. No DELETE on bindings, no change to tokens'
-- digests, no change to disposition rows.
GRANT INSERT ON aegis.role, aegis.role_permission, aegis.domain_group, aegis.binding,
    aegis.binding_group, aegis.service_account, aegis.service_account_token TO aegis_app;
GRANT INSERT ON aegis.domain_group_member TO aegis_app;
GRANT DELETE ON aegis.domain_group_member, aegis.role_permission TO aegis_app;
GRANT UPDATE (version) ON aegis.role TO aegis_app;
GRANT UPDATE (revoked_at) ON aegis.binding, aegis.service_account_token TO aegis_app;
GRANT UPDATE (is_active) ON aegis.service_account TO aegis_app;
GRANT UPDATE (version) ON aegis.binding_set TO aegis_app;
GRANT INSERT ON aegis.audit_draft TO aegis_app;
GRANT USAGE ON SEQUENCE aegis.audit_draft_id_seq TO aegis_app, aegis_migrator;

-- Host maintenance role: disposition rows (append only), the repair's binding insert, the
-- binding-set lock and the audit write.
GRANT SELECT, INSERT ON aegis.r15_disposition TO aegis_migrator;
GRANT SELECT ON aegis.role, aegis.role_permission, aegis.binding, aegis.binding_group,
    aegis.binding_set, aegis.domain_group, aegis.domain_group_member,
    aegis.service_account TO aegis_migrator;
GRANT INSERT ON aegis.binding TO aegis_migrator;
GRANT UPDATE (version) ON aegis.binding_set TO aegis_migrator;
GRANT INSERT ON aegis.audit_draft TO aegis_migrator;
