"""Database engine and schema-revision checks."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text

from app.core.config import Settings

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def create_db_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url(),
        connect_args=settings.connect_args(),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_timeout=settings.db_connect_timeout_seconds,
        # Recycle periodically so restarts or failovers of PostgreSQL are absorbed.
        pool_recycle=1800,
    )


@lru_cache(maxsize=1)
def expected_schema_revision() -> str:
    """Return the single Alembic head this build expects. Multiple heads are a build error."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"expected exactly one migration head, found {len(heads)}")
    return heads[0]


def current_schema_revision(engine: Engine, schema: str, timeout_ms: int) -> str | None:
    """Return the applied revision, or None if the version table is missing or empty."""
    with engine.connect() as conn:
        # SET LOCAL needs a literal; timeout_ms is a validated int from settings.
        conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))
        exists = conn.execute(
            text("SELECT to_regclass(:name) IS NOT NULL"),
            {"name": f"{schema}.alembic_version"},
        ).scalar_one()
        if not exists:
            return None
        # schema is a validated identifier (Settings), quoted here.
        query = text(f'SELECT version_num FROM "{schema}".alembic_version')  # noqa: S608
        rows = conn.execute(query).all()
        if len(rows) != 1:
            return None
        return str(rows[0][0])
