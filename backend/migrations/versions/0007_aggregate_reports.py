"""Normalized aggregate report model (WP-008-02, docs/api/REPORTS.md).

- ``aggregate_reports``: one row per applied intake: verified domain, reporting
  organization, report id and date range, published policy. The report identity
  (tenant, organization, report id, date range; ADR-0003 evidence) is unique:
  different bytes with the same identity are quarantined as a conflict, never
  merged. The same report id in another period is a distinct report.
- ``aggregate_records``: one row per report record: source, message count, policy
  evaluation and authentication results.

Both are tenant-scoped with ENABLE + FORCE row-level security keyed on
``ctx_tenant()``; the runtime role gets DML through the 0001 default privileges.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("aggregate_reports", "aggregate_records")


def _schema() -> str:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings.db_schema


def upgrade() -> None:
    s = _schema()
    op.execute(f"""
CREATE TABLE "{s}".aggregate_reports (
  intake_id uuid PRIMARY KEY REFERENCES "{s}".report_intakes (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  domain_id uuid NOT NULL REFERENCES "{s}".domains (id) ON DELETE CASCADE,
  format text NOT NULL CHECK (format IN ('rfc9990', 'rfc7489')),
  org_name text NOT NULL,
  org_key text NOT NULL CHECK (org_key = lower(org_key)),
  report_id text NOT NULL,
  email text NOT NULL,
  begin_at timestamptz NOT NULL,
  end_at timestamptz NOT NULL CHECK (end_at >= begin_at),
  policy jsonb NOT NULL,
  record_count integer NOT NULL CHECK (record_count > 0),
  message_count bigint NOT NULL CHECK (message_count >= 0),
  applied_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, org_key, report_id, begin_at, end_at)
);
CREATE INDEX aggregate_reports_domain_time
  ON "{s}".aggregate_reports (tenant_id, domain_id, begin_at);

CREATE TABLE "{s}".aggregate_records (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  intake_id uuid NOT NULL REFERENCES "{s}".aggregate_reports (intake_id) ON DELETE CASCADE,
  domain_id uuid NOT NULL REFERENCES "{s}".domains (id) ON DELETE CASCADE,
  source_ip inet NOT NULL,
  message_count bigint NOT NULL CHECK (message_count >= 0),
  disposition text NOT NULL CHECK (disposition IN ('none', 'pass', 'quarantine', 'reject')),
  dkim_aligned text NOT NULL CHECK (dkim_aligned IN ('pass', 'fail')),
  spf_aligned text NOT NULL CHECK (spf_aligned IN ('pass', 'fail')),
  override_reasons text[] NOT NULL DEFAULT '{{}}',
  header_from text NOT NULL,
  envelope_from text,
  envelope_to text,
  dkim_results jsonb NOT NULL DEFAULT '[]',
  spf_results jsonb NOT NULL DEFAULT '[]'
);
CREATE INDEX aggregate_records_report ON "{s}".aggregate_records (tenant_id, intake_id);
CREATE INDEX aggregate_records_domain_source
  ON "{s}".aggregate_records (tenant_id, domain_id, source_ip);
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
