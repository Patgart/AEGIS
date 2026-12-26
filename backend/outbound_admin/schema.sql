-- SPDX-License-Identifier: AGPL-3.0-only
-- WP-007 destination administration and connector health (DEC-093). Isolated draft.
-- Applied by the migration role (owner). The runtime role aegis_app receives DML only.
-- No column holds a credential value: references are opaque identifiers.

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
    reference text NOT NULL UNIQUE CHECK (reference ~ '^cred:[a-z0-9-]{1,64}/[a-z0-9-]{1,32}$'),
    revoked boolean NOT NULL DEFAULT false,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (connector_id, purpose, destination_id)
);

CREATE TABLE outbound_audit_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    actor text NOT NULL,
    event text NOT NULL CHECK (event IN (
        'destination-added', 'destination-changed', 'destination-removed',
        'destination-refused', 'destination-internal-authorised',
        'credential-bound', 'credential-refused', 'credential-job-summary'
    )),
    detail jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- Runtime role: may read and change the administration tables, and append audit events.
-- It may not edit or delete audit events, and it cannot touch any other table.
GRANT SELECT, INSERT, UPDATE ON outbound_destination TO aegis_app;
GRANT SELECT, INSERT, UPDATE ON outbound_health TO aegis_app;
GRANT SELECT, INSERT, UPDATE ON outbound_credential_binding TO aegis_app;
GRANT SELECT, INSERT ON outbound_audit_event TO aegis_app;
GRANT USAGE ON SEQUENCE outbound_destination_id_seq, outbound_credential_binding_id_seq,
    outbound_audit_event_id_seq TO aegis_app;
