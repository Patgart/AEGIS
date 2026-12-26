-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-007 destination administration and connector health (DEC-093, PO-030). Isolated draft.
-- Applied by the migration role aegis_migrator (owner), with search_path set to aegis.
-- The runtime role aegis_app receives column-level DML only. No column holds a credential value.

CREATE TABLE outbound_policy_state (
    id integer PRIMARY KEY CHECK (id = 1),
    revision bigint NOT NULL CHECK (revision >= 1)
);
INSERT INTO outbound_policy_state (id, revision) VALUES (1, 1);

CREATE TABLE outbound_destination (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    host text NOT NULL CHECK (host = lower(host) AND host ~ '^[a-z0-9.-]{1,253}$'),
    port integer NOT NULL CHECK (port BETWEEN 1 AND 65535),
    scope text NOT NULL CHECK (scope IN ('system', 'organisation')),
    authorised_cidrs cidr[] NOT NULL DEFAULT '{}',
    enabled boolean NOT NULL DEFAULT true,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_by text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (host, port)
);

CREATE TABLE outbound_health (
    connector_id text PRIMARY KEY CHECK (connector_id ~ '^[a-z0-9-]{1,64}$'),
    status text NOT NULL CHECK (status IN ('unknown', 'available', 'unavailable')),
    reason text NOT NULL DEFAULT '' CHECK (
        reason = '' OR reason IN (
            'malformed-url', 'scheme-not-https', 'userinfo-not-allowed', 'not-allowlisted',
            'unavailable:resolution', 'forbidden-address', 'unavailable:deadline',
            'unavailable:connect', 'unavailable:timeout', 'unavailable:protocol',
            'proxy-refused', 'tls-verification-failed', 'redirect-without-location',
            'too-many-redirects', 'response-too-large'
        )
    ),
    last_success timestamptz,
    last_attempt timestamptz NOT NULL,
    CHECK ((status = 'available') = (reason = '')),
    CHECK (status <> 'unavailable' OR reason <> '')
);

CREATE TABLE outbound_credential_binding (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    connector_id text NOT NULL CHECK (connector_id ~ '^[a-z0-9-]{1,64}$'),
    purpose text NOT NULL CHECK (purpose ~ '^[a-z0-9-]{1,32}$'),
    destination_id bigint NOT NULL REFERENCES outbound_destination (id),
    header_name text NOT NULL CHECK (header_name IN ('Authorization', 'X-Api-Key')),
    reference text NOT NULL CHECK (
        reference ~ '^cred:[a-z0-9-]{1,64}/[a-z0-9-]{1,32}$'
        AND starts_with(reference, 'cred:' || connector_id || '/')
    ),
    revoked boolean NOT NULL DEFAULT false,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- A revoked binding frees its reference and its slot, so a new binding can replace it (F-154).
CREATE UNIQUE INDEX outbound_credential_binding_live_reference
    ON outbound_credential_binding (reference) WHERE NOT revoked;
CREATE UNIQUE INDEX outbound_credential_binding_live_slot
    ON outbound_credential_binding (connector_id, purpose, destination_id) WHERE NOT revoked;

CREATE TABLE outbound_audit_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    actor text NOT NULL,
    event text NOT NULL CHECK (event IN (
        'destination-added', 'destination-changed', 'destination-removed',
        'destination-refused', 'destination-internal-authorised',
        'credential-bound', 'credential-revoked', 'credential-refused',
        'credential-job-summary', 'credential-value-set'
    )),
    detail jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- Ranges that may never be stored as authorisations (F-142). AEGIS's own networks are not
-- known to the database; the application refuses them as well, through a required argument.
CREATE FUNCTION outbound_refuse_unauthorisable_ranges() RETURNS trigger
LANGUAGE plpgsql SET search_path = aegis, pg_temp AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM unnest(NEW.authorised_cidrs) AS c
        CROSS JOIN unnest(ARRAY[
            '127.0.0.0/8', '::1/128', '169.254.0.0/16', 'fe80::/10', '169.254.169.254/32',
            'fd00:ec2::254/128', '0.0.0.0/8', '::/128', '224.0.0.0/4', 'ff00::/8',
            '::ffff:0:0/96', '64:ff9b::/96', '64:ff9b:1::/48', '::/96', '2002::/16', '2001::/32'
        ]::cidr[]) AS n
        WHERE c && n
    ) THEN
        RAISE EXCEPTION 'range is never authorisable' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER outbound_destination_ranges
    BEFORE INSERT OR UPDATE OF authorised_cidrs ON outbound_destination
    FOR EACH ROW EXECUTE FUNCTION outbound_refuse_unauthorisable_ranges();

-- A binding's identity is fixed, and revocation is final (F-142).
CREATE FUNCTION outbound_keep_binding_identity() RETURNS trigger
LANGUAGE plpgsql SET search_path = aegis, pg_temp AS $$
BEGIN
    IF OLD.connector_id IS DISTINCT FROM NEW.connector_id
        OR OLD.purpose IS DISTINCT FROM NEW.purpose
        OR OLD.destination_id IS DISTINCT FROM NEW.destination_id
        OR OLD.header_name IS DISTINCT FROM NEW.header_name
        OR OLD.reference IS DISTINCT FROM NEW.reference
    THEN
        RAISE EXCEPTION 'binding identity is fixed' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.revoked AND NOT NEW.revoked THEN
        RAISE EXCEPTION 'revocation is final' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER outbound_binding_identity
    BEFORE UPDATE ON outbound_credential_binding
    FOR EACH ROW EXECUTE FUNCTION outbound_keep_binding_identity();

-- Every change to a destination bumps one revision. A policy read reports it (F-143).
CREATE FUNCTION outbound_bump_policy_revision() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = aegis, pg_temp AS $$
BEGIN
    UPDATE outbound_policy_state SET revision = revision + 1 WHERE id = 1;
    RETURN NULL;
END $$;

CREATE TRIGGER outbound_destination_revision
    AFTER INSERT OR UPDATE ON outbound_destination
    FOR EACH ROW EXECUTE FUNCTION outbound_bump_policy_revision();

-- Runtime role: column-level grants only. Host and port cannot change; a binding's identity
-- cannot change; the audit trail is append-only.
GRANT USAGE ON SCHEMA aegis TO aegis_app;
GRANT SELECT, INSERT ON outbound_destination TO aegis_app;
GRANT UPDATE (scope, authorised_cidrs, enabled, version, updated_by, updated_at)
    ON outbound_destination TO aegis_app;
GRANT SELECT, INSERT ON outbound_health TO aegis_app;
GRANT UPDATE (status, reason, last_success, last_attempt) ON outbound_health TO aegis_app;
GRANT SELECT, INSERT ON outbound_credential_binding TO aegis_app;
GRANT UPDATE (revoked) ON outbound_credential_binding TO aegis_app;
GRANT SELECT ON outbound_policy_state TO aegis_app;
GRANT SELECT, INSERT ON outbound_audit_event TO aegis_app;
GRANT USAGE ON SEQUENCE outbound_destination_id_seq, outbound_credential_binding_id_seq,
    outbound_audit_event_id_seq TO aegis_app;

-- Sealed integration credential values (DEC-097, PO-052; DEC-098, F-176). One value per binding:
-- the associated data owner is "<full reference>#<binding id>", so a value opens only under the
-- binding that sealed it. Revocation deletes the value in the same transaction (trigger below).
-- The nonce, key ID and ciphertext are stored, never the value. aegis_app writes values and reads
-- metadata only. No attach role exists in v0.1: it is named in the plan when the first connector
-- is integrated (F-178).
CREATE TABLE outbound_credential_value (
    binding_id bigint PRIMARY KEY REFERENCES outbound_credential_binding (id),
    reference text NOT NULL CHECK (reference ~ '^cred:[a-z0-9-]{1,64}/[a-z0-9-]{1,32}$'),
    key_id text NOT NULL CHECK (key_id ~ '^[0-9a-f]{16}$'),
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    ciphertext bytea NOT NULL CHECK (octet_length(ciphertext) >= 16),
    written_at timestamptz NOT NULL DEFAULT now(),
    written_by text NOT NULL
);

CREATE FUNCTION outbound_drop_value_on_revoke() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = aegis, pg_temp AS $$
BEGIN
    DELETE FROM outbound_credential_value WHERE binding_id = NEW.id;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION outbound_drop_value_on_revoke() FROM PUBLIC;
CREATE TRIGGER outbound_credential_binding_drop_value
    AFTER UPDATE OF revoked ON outbound_credential_binding
    FOR EACH ROW WHEN (NEW.revoked) EXECUTE FUNCTION outbound_drop_value_on_revoke();

GRANT INSERT ON outbound_credential_value TO aegis_app;
GRANT UPDATE (key_id, nonce, ciphertext, written_at, written_by) ON outbound_credential_value
    TO aegis_app;
GRANT SELECT (binding_id, reference, key_id, written_at, written_by) ON outbound_credential_value
    TO aegis_app;
