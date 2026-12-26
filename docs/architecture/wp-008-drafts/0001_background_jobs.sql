-- SPDX-License-Identifier: AGPL-3.0-only
-- DRAFT migration N of the WP-008 runner (PO-055). Applied by aegis_migrator to schema aegis, which
-- owns the tables. Generated from backend/jobs/schema.sql with IF NOT EXISTS removed: a migration
-- creates the objects and must fail if they already exist. The grants are explicit: the default
-- privileges of aegis_migrator would give aegis_app all four rights, so they are revoked first and
-- then granted per table. There is no reverse: the migration is irreversible (drops would lose jobs).
SET LOCAL search_path TO aegis;  -- session-local: the migration transaction ends with it (PO-059)
-- SPDX-License-Identifier: AGPL-3.0-only

CREATE TABLE jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (length(kind) BETWEEN 1 AND 64),
    dedup_key text,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'cancelling', 'succeeded', 'failed', 'cancelled')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
    token bigint NOT NULL DEFAULT 0 CHECK (token >= 0),
    due_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    cancel_requested boolean NOT NULL DEFAULT false,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    last_error text CHECK (last_error IS NULL OR last_error IN ('retryable', 'permanent', 'unknown-kind', 'lease-expired')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- One live or succeeded job per key (J2). A failed or cancelled job frees its key.
CREATE UNIQUE INDEX jobs_dedup_live
    ON jobs (dedup_key)
    WHERE status IN ('queued', 'running', 'cancelling', 'succeeded');

CREATE INDEX jobs_claimable ON jobs (due_at, id) WHERE status = 'queued';
CREATE INDEX jobs_unfinished ON jobs (status) WHERE status IN ('queued', 'running', 'cancelling');

-- One result per job (J4). Written in the same transaction as the succeeded state.
CREATE TABLE job_results (
    job_id bigint PRIMARY KEY REFERENCES jobs (id),
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Schedules coalesce: only the latest due slot is enqueued (J8).
CREATE TABLE job_schedules (
    name text PRIMARY KEY CHECK (length(name) BETWEEN 1 AND 64),
    kind text NOT NULL CHECK (length(kind) BETWEEN 1 AND 64),
    interval_s integer NOT NULL CHECK (interval_s BETWEEN 1 AND 2678400),
    next_due timestamptz NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- Least privilege for aegis_app (PO-055): only the rights the runner uses.
REVOKE ALL ON jobs, job_results, job_schedules FROM aegis_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON jobs TO aegis_app;
GRANT SELECT, INSERT, DELETE ON job_results TO aegis_app;
GRANT SELECT, INSERT, UPDATE ON job_schedules TO aegis_app;
REVOKE ALL ON SEQUENCE jobs_id_seq FROM aegis_app;
GRANT USAGE ON SEQUENCE jobs_id_seq TO aegis_app;
