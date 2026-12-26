# SPDX-License-Identifier: AGPL-3.0-only
"""The migration draft (PO-055) run for real: as aegis_migrator in schema aegis, with the product's
default privileges, then the runner's operations as aegis_app with the exact rights it gets."""

import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors

from jobs import scheduler, store
from jobs.worker import Outcome, Worker

from .conftest import _dsn

DRAFTS = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "wp-008-drafts"
MIGRATION_SQL = DRAFTS / "0001_background_jobs.sql"
SCHEMA_SQL = Path(__file__).resolve().parents[1] / "jobs" / "schema.sql"


def _with_db(dsn: str, name: str) -> str:
    if re.search(r"dbname=\S+", dsn):
        return re.sub(r"dbname=\S+", f"dbname={name}", dsn)
    return f"{dsn} dbname={name}"


@pytest.fixture
def product_db(connect: Any) -> Iterator[tuple[str, str, str]]:
    # The draft names the product roles (ADR-005); they are created here when absent.
    db, mig, app = f"jt_mig_{uuid.uuid4().hex[:12]}", "aegis_migrator", "aegis_app"
    base = _dsn()
    created: list[str] = []
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db}")
        for role in (mig, app):
            if (
                admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
                is None
            ):
                admin.execute(f"CREATE ROLE {role} NOLOGIN")
                created.append(role)
    dsn_db = _with_db(base, db)
    with psycopg.connect(dsn_db, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA aegis AUTHORIZATION {mig}")
        conn.execute(f"GRANT USAGE ON SCHEMA aegis TO {app}")
        # The product's default privileges (db-init): these give aegis_app all four rights.
        conn.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {mig} IN SCHEMA aegis GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app}"
        )
        conn.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {mig} IN SCHEMA aegis GRANT USAGE, SELECT ON SEQUENCES TO {app}"
        )
    try:
        yield dsn_db, mig, app
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {db} WITH (FORCE)")
            for role in created:
                admin.execute(f"DROP ROLE {role}")


def _rights(conn: psycopg.Connection[Any], app: str, table: str) -> set[str]:
    rows = conn.execute(
        "SELECT privilege_type FROM information_schema.role_table_grants "
        "WHERE grantee = %s AND table_schema = 'aegis' AND table_name = %s",
        (app, table),
    ).fetchall()
    return {r[0] for r in rows}


def test_the_migration_grants_exactly_the_runner_rights_and_the_runner_works(
    product_db: tuple[str, str, str],
) -> None:
    dsn_db, mig, app = product_db
    with psycopg.connect(dsn_db, autocommit=True) as conn:
        conn.execute(f"SET ROLE {mig}")
        with conn.transaction():  # as Django runs a migration: SET LOCAL lasts this transaction
            conn.execute(MIGRATION_SQL.read_text())
        conn.execute("RESET ROLE")
        assert _rights(conn, app, "jobs") == {"SELECT", "INSERT", "UPDATE", "DELETE"}
        assert _rights(conn, app, "job_results") == {"SELECT", "INSERT", "DELETE"}
        assert _rights(conn, app, "job_schedules") == {"SELECT", "INSERT", "UPDATE"}
        assert conn.execute(
            "SELECT has_sequence_privilege(%s, 'aegis.jobs_id_seq', 'USAGE')", (app,)
        ).fetchone()[0]  # type: ignore[index]
        assert not conn.execute(
            "SELECT has_sequence_privilege(%s, 'aegis.jobs_id_seq', 'SELECT')", (app,)
        ).fetchone()[0]  # type: ignore[index]
    with psycopg.connect(f"{dsn_db} options='-c search_path=aegis'", autocommit=True) as conn:
        conn.execute(f"SET ROLE {app}")
        job_id, _ = store.enqueue(conn, "a", {}, queue_bound=10)
        assert Worker(lambda: conn, {"a": lambda p, c: {"ok": 1}}).run_once() == Outcome(
            "succeeded"
        )
        scheduler.add_schedule(conn, "d", "d", 60, {}, first_due_epoch=0)
        assert scheduler.tick(conn, conn, queue_bound=10)["enqueued"] == 1
        assert store.reconcile(conn)["returned"] == 0
        assert store.purge_finished(conn, older_than_s=0) >= 1
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("UPDATE job_results SET result = '{}' WHERE job_id = %s", (job_id,))
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("DELETE FROM job_schedules")


def test_the_migration_draft_is_the_schema_without_if_not_exists() -> None:
    """PO-055: a migration creates the objects; it does not tolerate existing ones."""
    schema = SCHEMA_SQL.read_text().replace("IF NOT EXISTS ", "")
    migration = MIGRATION_SQL.read_text()
    assert "IF NOT EXISTS" not in re.sub(r"--[^\n]*", "", migration)
    for statement in [
        s.strip() for s in schema.split(";") if s.strip() and "--" not in s.strip()[:2]
    ]:
        assert statement in migration
