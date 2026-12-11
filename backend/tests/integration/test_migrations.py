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


# -- WP-008-10: manually provisioned role separation ------------------------------------


def _runtime_grants(database: Database) -> list[tuple[str, ...]]:
    with database.connect(database.migrator) as conn:
        return [
            tuple(r)
            for r in conn.execute(
                "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = %s ORDER BY 1, 2",
                (database.runtime,),
            )
        ] + [
            tuple(r)
            for r in conn.execute(
                "SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid "
                "JOIN pg_roles u ON u.oid = m.member WHERE u.rolname = %s",
                (database.runtime,),
            )
        ]


def _admin_sql(statement: str) -> None:
    from tests.integration.conftest import _admin

    with _admin() as admin:
        admin.execute(statement)


@pytest.mark.parametrize(
    ("setup", "env_role", "message"),
    [
        (None, "runtime", "is also the runtime role"),
        (None, "migrator", "is also the migrator role"),
        ('ALTER ROLE "{worker}" CREATEDB', None, "refusing to grant it report privileges"),
        ('ALTER ROLE "{worker}" BYPASSRLS', None, "refusing to grant it report privileges"),
        ('GRANT "{worker}" TO "{runtime}"', None, "must not share privileges"),
        ('GRANT "{runtime}" TO "{worker}"', None, "must not share privileges"),
        ('GRANT "{migrator}" TO "{worker}"', None, "must not share privileges"),
        ('GRANT "{worker}" TO "{migrator}"', None, "must not share privileges"),
    ],
    ids=[
        "worker-is-runtime",
        "worker-is-migrator",
        "worker-createdb",
        "worker-bypassrls",
        "api-member-of-worker",
        "worker-member-of-api",
        "worker-member-of-migrator",
        "migrator-member-of-worker",
    ],
)
def test_migration_refuses_shared_or_privileged_worker_role(
    database: Database, setup: str | None, env_role: str | None, message: str
) -> None:
    names = {"worker": database.worker, "runtime": database.runtime, "migrator": database.migrator}
    assert alembic(database, "upgrade", "0007").returncode == 0
    if setup:
        _admin_sql(setup.format(**names))
    before = _runtime_grants(database)
    env = {"AEGIS_DB_WORKER_ROLE": names[env_role]} if env_role else None
    result = alembic(database, "upgrade", "head", env=env)
    assert result.returncode != 0
    assert message in result.stderr, result.stderr
    assert _revisions(database) == ["0007"]
    # Nothing was granted: in particular the API's runtime role is not widened.
    assert _runtime_grants(database) == before
    with database.connect(database.migrator) as conn:
        assert conn.execute(
            "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'aegis' AND p.proname LIKE 'report\\_%%'"
        ).fetchone() == (0,)
    # Once the configuration is corrected, the same database upgrades normally.
    if setup:
        undo = (
            setup.replace("GRANT", "REVOKE").replace(" TO ", " FROM ")
            if setup.startswith("GRANT")
            else setup.replace("CREATEDB", "NOCREATEDB").replace("BYPASSRLS", "NOBYPASSRLS")
        )
        _admin_sql(undo.format(**names))
    fixed = alembic(database, "upgrade", "head")
    assert fixed.returncode == 0, fixed.stderr
    assert _revisions(database) == [expected_schema_revision()]
