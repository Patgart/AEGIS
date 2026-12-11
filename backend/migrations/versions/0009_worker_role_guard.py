"""Validate report worker role separation on databases already at 0008 (WP-008-10).

Migration 0008 shipped in #30 before it checked the worker role, so a database that
reached 0008 earlier was never validated. This revision runs the same read-only check
(app.reports.role_guard) against the existing roles and worker functions: the worker
must be its own unprivileged login role, share no membership with the runtime role,
the migrator, the schema owner or the function owners, and the runtime role must not
be able to execute the worker functions by any route.

It changes no schema object and no privilege. A refused database stays at 0008 with
its privileges as they were; fix the roles (docs/operations/RUNTIME.md) and upgrade
again. Downgrade is a no-op, so rolling back to 0008 needs no privilege change.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

from app.core.config import Settings
from app.reports import role_guard

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    config = op.get_context().config
    if config is None:
        raise RuntimeError("migration context has no configuration")
    settings: Settings = config.attributes["settings"]
    bind = op.get_bind()
    migrator = bind.execute(text("SELECT current_user")).scalar_one()
    problems = role_guard.check(bind, settings, migrator=migrator)
    if problems:
        raise RuntimeError(
            "refusing to upgrade: "
            + "; ".join(problems)
            + " (docs/operations/RUNTIME.md, report worker role)"
        )


def downgrade() -> None:
    pass
