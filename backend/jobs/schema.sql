-- SPDX-License-Identifier: AGPL-3.0-only
-- Draft schema for the PO-021 runner (WP-015 model). Applied to a disposable schema in tests.
-- Not a migration: the product migration is a separate, reviewed change.

CREATE TABLE IF NOT EXISTS jobs (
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
CREATE UNIQUE INDEX IF NOT EXISTS jobs_dedup_live
    ON jobs (dedup_key)
    WHERE status IN ('queued', 'running', 'cancelling', 'succeeded');

CREATE INDEX IF NOT EXISTS jobs_claimable ON jobs (due_at, id) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS jobs_unfinished ON jobs (status) WHERE status IN ('queued', 'running', 'cancelling');

-- One result per job (J4). Written in the same transaction as the succeeded state.
CREATE TABLE IF NOT EXISTS job_results (
    job_id bigint PRIMARY KEY REFERENCES jobs (id),
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Schedules coalesce: only the latest due slot is enqueued (J8).
CREATE TABLE IF NOT EXISTS job_schedules (
    name text PRIMARY KEY CHECK (length(name) BETWEEN 1 AND 64),
    kind text NOT NULL CHECK (length(kind) BETWEEN 1 AND 64),
    interval_s integer NOT NULL CHECK (interval_s BETWEEN 1 AND 2678400),
    next_due timestamptz NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb
);
