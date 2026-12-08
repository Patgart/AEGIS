"""WP-001 / AC-01 foundation subset: migration entry point and role separation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.database import expected_schema_revision
from app.main import create_app
from tests.integration.conftest import Database, alembic


def _revisions(database: Database) -> list[str]:
    with database.connect(database.migrator) as conn:
        return [r[0] for r in conn.execute("SELECT version_num FROM aegis.alembic_version")]


def test_migration_is_repeatable_and_records_one_revision(database: Database) -> None:
    first = alembic(database, "upgrade", "head")
    assert first.returncode == 0, first.stderr
    second = alembic(database, "upgrade", "head")
    assert second.returncode == 0, second.stderr
    assert _revisions(database) == [expected_schema_revision()]


def test_concurrent_migrations_serialize(database: Database) -> None:
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: alembic(database, "upgrade", "head"), range(3)))
    assert [r.returncode for r in results] == [0, 0, 0], [r.stderr for r in results]
    assert _revisions(database) == [expected_schema_revision()]


def test_downgrade_and_reupgrade(database: Database) -> None:
    assert alembic(database, "upgrade", "head").returncode == 0
    down = alembic(database, "downgrade", "base")
    assert down.returncode == 0, down.stderr
    assert _revisions(database) == []
    assert alembic(database, "upgrade", "head").returncode == 0
    assert _revisions(database) == [expected_schema_revision()]


def test_migration_refuses_privileged_runtime_role(database: Database) -> None:
    from tests.integration.conftest import _admin

    with _admin() as admin:
        admin.execute(f'ALTER ROLE "{database.runtime}" BYPASSRLS')
    result = alembic(database, "upgrade", "head")
    assert result.returncode != 0
    assert "refusing to grant" in result.stderr


def test_runtime_role_attributes(database: Database) -> None:
    with database.connect(database.runtime) as conn:
        row = conn.execute(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolinherit "
            "FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
    assert row == (False, False, False, False, False)


def test_runtime_role_cannot_change_schema_or_revision(database: Database) -> None:
    assert alembic(database, "upgrade", "head").returncode == 0
    with database.connect(database.runtime) as conn:
        assert conn.execute("SELECT count(*) FROM aegis.alembic_version").fetchone() == (1,)
        for statement in (
            "CREATE TABLE aegis.intruder (id int)",
            "CREATE TABLE public.intruder (id int)",
            "CREATE SCHEMA intruder",
            "UPDATE aegis.alembic_version SET version_num = 'x'",
            "DELETE FROM aegis.alembic_version",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_runtime_role_gets_dml_only_on_tables_created_by_migrator(database: Database) -> None:
    assert alembic(database, "upgrade", "head").returncode == 0
    with database.connect(database.migrator) as conn:
        conn.execute("CREATE TABLE aegis.probe (id bigserial PRIMARY KEY, v text)")
    with database.connect(database.runtime) as conn:
        conn.execute("INSERT INTO aegis.probe (v) VALUES ('a')")
        conn.execute("UPDATE aegis.probe SET v = 'b'")
        assert conn.execute("SELECT v FROM aegis.probe").fetchone() == ("b",)
        conn.execute("DELETE FROM aegis.probe")
        for statement in (
            "ALTER TABLE aegis.probe ADD COLUMN w int",
            "DROP TABLE aegis.probe",
            "TRUNCATE aegis.probe",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_readiness_tracks_schema_revision(database: Database) -> None:
    app = create_app(database.settings(database.runtime))
    with TestClient(app) as client:
        before = client.get("/health/ready")
        assert before.status_code == 503
        assert before.json() == {"status": "not_ready"}
        assert alembic(database, "upgrade", "head").returncode == 0
        after = client.get("/health/ready")
        assert after.status_code == 200, after.text
        assert after.json() == {"status": "ready"}
        assert client.get("/health/live").status_code == 200


def test_alembic_offline_mode_is_rejected(database: Database) -> None:
    result = alembic(database, "upgrade", "head", "--sql")
    assert result.returncode != 0
    assert "Offline SQL generation is not supported" in result.stderr
