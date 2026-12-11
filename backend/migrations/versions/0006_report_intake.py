"""Aggregate report intake (WP-008-01, docs/api/REPORTS.md, ADR-0003 design B).

- ``report_intakes``: one row per tenant and SHA-256 of the submitted bytes, with
  provenance and the intake state.
- ``report_pending_payloads``: the submitted bytes until processing ends. Excluded
  from backups (WP-008-03); never served.
- ``report_jobs``: the leased PostgreSQL job for each intake (DR-006).
- ``report_requeue_events``: needs_resubmission -> pending transitions.

All four are tenant-scoped with ENABLE + FORCE row-level security keyed on
``ctx_tenant()``; the runtime role gets DML through the 0001 default privileges.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("report_intakes", "report_pending_payloads", "report_jobs", "report_requeue_events")


def _schema() -> str:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings.db_schema


def upgrade() -> None:
    s = _schema()
    op.execute(f"""
CREATE TABLE "{s}".report_intakes (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  sha256 bytea NOT NULL CHECK (length(sha256) = 32),
  size_bytes bigint NOT NULL CHECK (size_bytes > 0),
  content_type text NOT NULL,
  submitted_by uuid REFERENCES "{s}".accounts (id),
  request_id text,
  received_at timestamptz NOT NULL DEFAULT now(),
  state text NOT NULL DEFAULT 'pending' CHECK (state IN (
    'pending', 'applied', 'quarantined', 'unverified_domain', 'rejected',
    'expired_unprocessed', 'needs_resubmission')),
  state_reason text,
  state_changed_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((state_reason IS NOT NULL) = (state IN ('quarantined', 'rejected', 'unverified_domain'))),
  UNIQUE (tenant_id, sha256)
);
CREATE INDEX report_intakes_tenant_received
  ON "{s}".report_intakes (tenant_id, received_at DESC, id DESC);

CREATE TABLE "{s}".report_pending_payloads (
  intake_id uuid PRIMARY KEY REFERENCES "{s}".report_intakes (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  body bytea NOT NULL,
  stored_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX report_pending_payloads_tenant ON "{s}".report_pending_payloads (tenant_id);

CREATE TABLE "{s}".report_jobs (
  intake_id uuid PRIMARY KEY REFERENCES "{s}".report_intakes (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  state text NOT NULL DEFAULT 'queued'
    CHECK (state IN ('queued', 'running', 'done', 'parked')),
  attempts int NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  available_at timestamptz NOT NULL DEFAULT now(),
  lease_until timestamptz,
  worker text,
  last_error_code text
);
CREATE INDEX report_jobs_claimable
  ON "{s}".report_jobs (available_at) WHERE state IN ('queued', 'running');

CREATE TABLE "{s}".report_requeue_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  intake_id uuid NOT NULL REFERENCES "{s}".report_intakes (id) ON DELETE CASCADE,
  account_id uuid REFERENCES "{s}".accounts (id),
  requeued_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX report_requeue_events_intake ON "{s}".report_requeue_events (intake_id);
""")
    for table in TABLES:
        op.execute(f"""
ALTER TABLE "{s}".{table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE "{s}".{table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_tenant ON "{s}".{table}
  USING (tenant_id = "{s}".ctx_tenant()) WITH CHECK (tenant_id = "{s}".ctx_tenant());
""")


def downgrade() -> None:
    s = _schema()
    for table in reversed(TABLES):
        op.execute(f'DROP TABLE "{s}".{table}')
