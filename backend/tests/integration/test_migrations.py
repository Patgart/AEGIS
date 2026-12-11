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


def _db_admin_sql(database: Database, statement: str) -> None:
    """Superuser statement inside the test database (function grants are per database)."""
    from tests.integration.test_identity import superuser

    with superuser(database) as admin:
        admin.execute(statement)  # type: ignore[call-overload]


def _function_acls(database: Database) -> list[tuple[str, ...]]:
    with database.connect(database.migrator) as conn:
        return [
            tuple(str(c) for c in r)
            for r in conn.execute(
                "SELECT p.oid::regprocedure::text, coalesce(p.proacl::text, '') FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'aegis' ORDER BY 1"
            )
        ]


# (setup, undo, worker role from the environment, expected message). {mid} is an
# intermediate role created for indirect membership and dropped afterwards.
ROLE_CASES = {
    "worker-is-runtime": ([], [], "runtime", "is also the runtime role"),
    "worker-is-migrator": ([], [], "migrator", "is also the migrator role"),
    "worker-createdb": (
        ['ALTER ROLE "{worker}" CREATEDB'],
        ['ALTER ROLE "{worker}" NOCREATEDB'],
        None,
        "is privileged",
    ),
    "worker-bypassrls": (
        ['ALTER ROLE "{worker}" BYPASSRLS'],
        ['ALTER ROLE "{worker}" NOBYPASSRLS'],
        None,
        "is privileged",
    ),
    # PO-034: the API's role must exist and must not itself be an owner.
    "runtime-missing": (
        [],
        [],
        {"AEGIS_DB_RUNTIME_ROLE": "mid"},
        "does not exist: AEGIS_DB_RUNTIME_ROLE",
    ),
    "runtime-is-migrator": (
        [],
        [],
        {"AEGIS_DB_RUNTIME_ROLE": "migrator"},
        "is the migrator",
    ),
    "worker-nologin": (
        ['ALTER ROLE "{worker}" NOLOGIN'],
        ['ALTER ROLE "{worker}" LOGIN'],
        None,
        "cannot log in",
    ),
    "api-member-of-worker": (
        ['GRANT "{worker}" TO "{runtime}"'],
        ['REVOKE "{worker}" FROM "{runtime}"'],
        None,
        "must not share privileges through membership",
    ),
    "worker-member-of-api": (
        ['GRANT "{runtime}" TO "{worker}"'],
        ['REVOKE "{runtime}" FROM "{worker}"'],
        None,
        "must not share privileges through membership",
    ),
    "worker-member-of-migrator": (
        ['GRANT "{migrator}" TO "{worker}"'],
        ['REVOKE "{migrator}" FROM "{worker}"'],
        None,
        "must not share privileges with an owner",
    ),
    "migrator-member-of-worker": (
        ['GRANT "{worker}" TO "{migrator}"'],
        ['REVOKE "{worker}" FROM "{migrator}"'],
        None,
        "must not share privileges with an owner",
    ),
    "worker-indirect-member-of-schema-owner": (
        [
            'CREATE ROLE "{mid}" NOLOGIN',
            'GRANT "{migrator}" TO "{mid}"',
            'GRANT "{mid}" TO "{worker}"',
        ],
        ['DROP ROLE "{mid}"'],
        None,
        "must not share privileges with an owner",
    ),
    "api-indirect-member-of-schema-owner": (
        [
            'CREATE ROLE "{mid}" NOLOGIN',
            'GRANT "{migrator}" TO "{mid}"',
            'GRANT "{mid}" TO "{runtime}"',
        ],
        ['DROP ROLE "{mid}"'],
        None,
        "must not hold owner privileges",
    ),
}
# Effective API access to the worker functions exists only once 0008 created them.
EXISTING_ONLY_CASES = {
    # PO-034: direct API ownership of a worker function, and incomplete catalog state.
    "runtime-owns-function": (
        ['ALTER FUNCTION aegis.report_job_claim(text, int) OWNER TO "{runtime}"'],
        ['ALTER FUNCTION aegis.report_job_claim(text, int) OWNER TO "{migrator}"'],
        None,
        "is the owner of report_job_claim",
    ),
    "worker-function-missing": (
        ["ALTER FUNCTION aegis.report_pending_overdue(int) RENAME TO report_pending_overdue_moved"],
        ["ALTER FUNCTION aegis.report_pending_overdue_moved(int) RENAME TO report_pending_overdue"],
        None,
        "report_pending_overdue(int) is missing",
    ),
    "api-execute-grant": (
        ['GRANT EXECUTE ON FUNCTION aegis.report_job_claim(text, int) TO "{runtime}"'],
        ['REVOKE EXECUTE ON FUNCTION aegis.report_job_claim(text, int) FROM "{runtime}"'],
        None,
        "can execute aegis.report_job_claim",
    ),
    "api-execute-via-public": (
        ["GRANT EXECUTE ON FUNCTION aegis.report_pending_overdue(int) TO PUBLIC"],
        ["REVOKE EXECUTE ON FUNCTION aegis.report_pending_overdue(int) FROM PUBLIC"],
        None,
        "can execute aegis.report_pending_overdue",
    ),
    "api-execute-via-role": (
        [
            'CREATE ROLE "{mid}" NOLOGIN',
            'GRANT EXECUTE ON FUNCTION aegis.report_expiry_lock(int, int) TO "{mid}"',
            'GRANT "{mid}" TO "{runtime}"',
        ],
        [
            'REVOKE EXECUTE ON FUNCTION aegis.report_expiry_lock(int, int) FROM "{mid}"',
            'DROP ROLE "{mid}"',
        ],
        None,
        "can execute aegis.report_expiry_lock",
    ),
}


def _refused_then_fixed(database: Database, start: str, case: tuple[object, ...]) -> None:
    setup, undo, env_role, message = case
    assert isinstance(setup, list) and isinstance(undo, list) and isinstance(message, str)
    names = {
        "worker": database.worker,
        "runtime": database.runtime,
        "migrator": database.migrator,
        "mid": f"{database.worker}_mid",
    }
    assert alembic(database, "upgrade", start).returncode == 0
    try:
        for statement in setup:
            _db_admin_sql(database, statement.format(**names))
        before = (_runtime_grants(database), _function_acls(database))
        if isinstance(env_role, dict):
            env = {var: names[key] for var, key in env_role.items()}
        else:
            env = {"AEGIS_DB_WORKER_ROLE": names[str(env_role)]} if env_role else None
        result = alembic(database, "upgrade", "head", env=env)
        assert result.returncode != 0
        assert message in result.stderr, result.stderr
        assert _revisions(database) == [start]
        # Nothing was granted or revoked: the API's runtime role is not widened, and
        # the worker functions (absent before 0008) keep their privileges.
        assert (_runtime_grants(database), _function_acls(database)) == before
        if start == "0007":
            assert not any("report_" in fn for fn, _ in _function_acls(database))
    finally:
        for statement in undo:
            _db_admin_sql(database, statement.format(**names))
        _admin_sql(f'DROP ROLE IF EXISTS "{names["mid"]}"')
    # Once the configuration is corrected, the same database upgrades normally.
    fixed = alembic(database, "upgrade", "head")
    assert fixed.returncode == 0, fixed.stderr
    assert _revisions(database) == [expected_schema_revision()]


@pytest.mark.parametrize("case", ROLE_CASES.values(), ids=ROLE_CASES.keys())
def test_fresh_upgrade_refuses_shared_or_privileged_worker_role(
    database: Database, case: tuple[object, ...]
) -> None:
    """Migration 0008 refuses before it grants (fresh databases, upgrades from 0007)."""
    _refused_then_fixed(database, "0007", case)


@pytest.mark.parametrize(
    "case",
    [*ROLE_CASES.values(), *EXISTING_ONLY_CASES.values()],
    ids=[*ROLE_CASES.keys(), *EXISTING_ONLY_CASES.keys()],
)
def test_existing_0008_database_refuses_shared_or_privileged_worker_role(
    database: Database, case: tuple[object, ...]
) -> None:
    """PO-033: databases already at 0008 are checked by 0009 without privilege changes."""
    _refused_then_fixed(database, "0008", case)


def test_0009_downgrade_changes_no_privileges(database: Database) -> None:
    assert alembic(database, "upgrade", "head").returncode == 0
    before = (_runtime_grants(database), _function_acls(database))
    assert alembic(database, "downgrade", "0008").returncode == 0
    assert _revisions(database) == ["0008"]
    assert (_runtime_grants(database), _function_acls(database)) == before
    assert alembic(database, "upgrade", "head").returncode == 0
