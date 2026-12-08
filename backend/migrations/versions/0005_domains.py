"""Domain inventory and TXT verification (WP-004).

- ``domains``: one row per tenant and normalized name (unique per tenant; another
  tenant may claim the same name with its own challenge).
- ``domain_challenges``: at most one current challenge per domain. Only a SHA-256 hash
  of the TXT value is stored, bound to tenant and domain; consumed on success.
- ``domain_verification_attempts``: rate-limit ledger (per domain and per tenant).

All three are tenant-scoped with ENABLE + FORCE row-level security keyed on
``ctx_tenant()``; the runtime role gets DML through the 0001 default privileges.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import Settings

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _schema() -> str:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    return settings.db_schema


def upgrade() -> None:
    s = _schema()
    op.execute(f"""
CREATE TABLE "{s}".domains (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  name text NOT NULL CHECK (name = lower(name) AND length(name) BETWEEN 3 AND 236),
  display_name text NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'verified')),
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by uuid REFERENCES "{s}".accounts (id),
  verified_at timestamptz,
  CHECK ((status = 'verified') = (verified_at IS NOT NULL)),
  UNIQUE (tenant_id, name)
);

CREATE TABLE "{s}".domain_challenges (
  domain_id uuid PRIMARY KEY REFERENCES "{s}".domains (id) ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  value_hash bytea NOT NULL CHECK (length(value_hash) = 32),
  issued_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz
);

CREATE TABLE "{s}".domain_verification_attempts (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES "{s}".tenants (id) ON DELETE CASCADE,
  domain_id uuid NOT NULL REFERENCES "{s}".domains (id) ON DELETE CASCADE,
  attempted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX domain_verification_attempts_tenant_time
  ON "{s}".domain_verification_attempts (tenant_id, attempted_at);
CREATE INDEX domain_verification_attempts_domain_time
  ON "{s}".domain_verification_attempts (domain_id, attempted_at);
""")
    for table in ("domains", "domain_challenges", "domain_verification_attempts"):
        op.execute(f"""
ALTER TABLE "{s}".{table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE "{s}".{table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_tenant ON "{s}".{table}
  USING (tenant_id = "{s}".ctx_tenant()) WITH CHECK (tenant_id = "{s}".ctx_tenant());
""")


def downgrade() -> None:
    s = _schema()
    op.execute(f"""
DROP TABLE "{s}".domain_verification_attempts;
DROP TABLE "{s}".domain_challenges;
DROP TABLE "{s}".domains;
""")
