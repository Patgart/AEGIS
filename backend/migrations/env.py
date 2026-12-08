"""Alembic environment.

Runs online only, with the migrator role configured through AEGIS_* settings. A
transaction-scoped advisory lock serializes concurrent migration runs so that two
deployments starting at once cannot apply the same revision twice.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool, text

from app.core.config import Settings
from app.core.logging import configure_logging

# Arbitrary constant shared by every AEGIS migration process ("AEGISMIG").
MIGRATION_LOCK_ID = 0x4145474953_4D4947 & 0x7FFFFFFFFFFFFFFF


def run_migrations_online() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    engine = create_engine(
        settings.database_url(),
        connect_args=settings.connect_args(),
        poolclass=pool.NullPool,
    )
    schema = settings.db_schema
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": MIGRATION_LOCK_ID})
        # The schema must exist before Alembic creates its version table in it.
        # schema is a validated identifier (see Settings).
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        context.configure(
            connection=connection,
            target_metadata=None,
            version_table_schema=schema,
            transaction_per_migration=False,
        )
        context.config.attributes["settings"] = settings
        context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline SQL generation is not supported; run migrations against a database.")
run_migrations_online()
