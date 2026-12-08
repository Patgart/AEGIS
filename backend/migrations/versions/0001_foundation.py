"""Foundation: schema privileges for the runtime role.

Creates no tenant-owned tables. It establishes the privilege model that later
migrations rely on (ADR-0001, ADR-0002 groundwork):

- Only the migrator role (the schema owner) can create or alter objects.
- The runtime role may use the schema and, for tables the migrator creates later,
  SELECT/INSERT/UPDATE/DELETE only. It never owns tables, so row-level security
  policies added later apply to it.
- The runtime role can read, but not change, the applied schema revision.

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

from app.core.config import Settings

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _names() -> tuple[str, str]:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    # Both values are validated identifiers (see Settings) and are quoted below.
    return settings.db_schema, settings.db_runtime_role


def _require_runtime_role(role: str) -> None:
    bind = op.get_bind()
    row = bind.execute(
        text(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
            "FROM pg_roles WHERE rolname = :role"
        ),
        {"role": role},
    ).one_or_none()
    if row is None:
        raise RuntimeError(f"runtime role {role!r} does not exist; provision it before migrating")
    if any(row):
        raise RuntimeError(
            f"runtime role {role!r} has SUPERUSER, BYPASSRLS, CREATEROLE or CREATEDB; "
            "refusing to grant it application privileges"
        )


def upgrade() -> None:
    schema, runtime = _names()
    _require_runtime_role(runtime)
    op.execute(f'REVOKE ALL ON SCHEMA "{schema}" FROM PUBLIC')
    op.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{runtime}"')
    op.execute(
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{runtime}"'
    )
    op.execute(
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
        f'GRANT USAGE, SELECT ON SEQUENCES TO "{runtime}"'
    )
    # alembic_version exists before this script runs; default privileges do not apply
    # to it, so the runtime role gets read access only.
    op.execute(f'GRANT SELECT ON "{schema}".alembic_version TO "{runtime}"')


def downgrade() -> None:
    schema, runtime = _names()
    op.execute(f'REVOKE SELECT ON "{schema}".alembic_version FROM "{runtime}"')
    op.execute(
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
        f'REVOKE USAGE, SELECT ON SEQUENCES FROM "{runtime}"'
    )
    op.execute(
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
        f'REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM "{runtime}"'
    )
    op.execute(f'REVOKE USAGE ON SCHEMA "{schema}" FROM "{runtime}"')
