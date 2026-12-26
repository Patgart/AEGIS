"""PO-057 proof of the product migration draft (authz/product/0007_authz_in_aegis.sql).

The proof runs as aegis_migrator in schema aegis, with the product's default privileges from
deploy/bundle/db-init/10-aegis-roles.sh, on a disposable database of its own. The default privileges
grant aegis_app DML on every new table; the proof shows that the migration's REVOKE before GRANT
leaves exactly the least-privilege set of 0002, and that the migration cannot be run twice.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

from authz_tests.conftest import _admin_dsn, _with_dbname

MIGRATION = Path(__file__).resolve().parents[1] / "authz" / "product" / "0007_authz_in_aegis.sql"
PROOF_DB = "aegis_product_proof"

TABLE_SELECT = {
    "permission", "role", "role_permission", "domain_group", "domain_group_member", "binding",
    "binding_group", "binding_set", "service_account", "service_account_token",
}  # fmt: skip
TABLE_INSERT = {
    "role", "role_permission", "domain_group", "domain_group_member", "binding", "binding_group",
    "service_account", "service_account_token", "audit_draft",
}  # fmt: skip
TABLE_DELETE = {"domain_group_member", "role_permission"}
COLUMN_UPDATE = {
    ("role", "version"),
    ("binding", "revoked_at"),
    ("service_account_token", "revoked_at"),
    ("service_account", "is_active"),
    ("binding_set", "version"),
}


@pytest.fixture(scope="module")
def proof_db() -> Iterator[str]:
    base = _admin_dsn()
    if not base:
        if os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1":
            raise pytest.UsageError("AEGIS_TEST_PG_REQUIRED=1 but AEGIS_TEST_PG_DSN is not set")
        pytest.skip("no PostgreSQL: set AEGIS_TEST_PG_DSN")
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {PROOF_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {PROOF_DB}")
        for role in ("aegis_migrator", "aegis_app"):
            if (
                admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
                is None
            ):
                admin.execute(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER NOINHERIT")
    target = _with_dbname(base, PROOF_DB)
    yield target
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {PROOF_DB} WITH (FORCE)")


def _product_schema(conn: Any) -> None:
    """The product's database setup for schema aegis (10-aegis-roles.sh), as the superuser."""
    conn.execute("CREATE SCHEMA aegis AUTHORIZATION aegis_migrator")
    conn.execute("REVOKE ALL ON SCHEMA aegis FROM PUBLIC")
    conn.execute("GRANT USAGE ON SCHEMA aegis TO aegis_app")
    conn.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis"
        " GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO aegis_app"
    )
    conn.execute(
        "ALTER DEFAULT PRIVILEGES FOR ROLE aegis_migrator IN SCHEMA aegis"
        " GRANT USAGE, SELECT ON SEQUENCES TO aegis_app"
    )


def _run_as_migrator(conn: Any, sql: str) -> None:
    conn.execute("SET ROLE aegis_migrator")
    try:
        conn.execute(sql)
    finally:
        conn.execute("RESET ROLE")


def _table_grants(conn: Any) -> set[tuple[str, str]]:
    rows = conn.execute(
        "SELECT table_name, privilege_type FROM information_schema.table_privileges"
        " WHERE grantee = 'aegis_app' AND table_schema = 'aegis' AND table_name <> 'sentinel'"
    ).fetchall()
    return {(t, p) for t, p in rows}


def _expected_table_grants() -> set[tuple[str, str]]:
    return (
        {(t, "SELECT") for t in TABLE_SELECT}
        | {(t, "INSERT") for t in TABLE_INSERT}
        | {(t, "DELETE") for t in TABLE_DELETE}
    )


def test_the_product_default_privileges_would_grant_too_much(proof_db: str) -> None:
    """Before the migration, a table the migrator creates is DML for aegis_app by default."""
    with psycopg.connect(proof_db, autocommit=True) as conn:
        _product_schema(conn)
        _run_as_migrator(conn, "CREATE TABLE aegis.sentinel (id int)")
        row = conn.execute(
            "SELECT has_table_privilege('aegis_app', 'aegis.sentinel', 'DELETE')"
        ).fetchone()
        assert row is not None and row[0]
        conn.execute("DROP TABLE aegis.sentinel")
        conn.execute("DROP SCHEMA aegis CASCADE")


def test_the_migration_leaves_exactly_the_least_privilege_set(proof_db: str) -> None:
    with psycopg.connect(proof_db, autocommit=True) as conn:
        _product_schema(conn)
        _run_as_migrator(conn, "CREATE TABLE aegis.sentinel (id int)")
        _run_as_migrator(conn, MIGRATION.read_text())
        assert _table_grants(conn) == _expected_table_grants()
        columns = conn.execute(
            "SELECT table_name, column_name FROM information_schema.column_privileges"
            " WHERE grantee = 'aegis_app' AND table_schema = 'aegis' AND privilege_type = 'UPDATE'"
            " AND table_name <> 'sentinel'"
        ).fetchall()
        assert {(t, c) for t, c in columns} == COLUMN_UPDATE
        # The audit sequence: USAGE only (the default SELECT was revoked before the grant).
        assert conn.execute(
            "SELECT has_sequence_privilege('aegis_app', 'aegis.audit_draft_id_seq', 'USAGE'),"
            " has_sequence_privilege('aegis_app', 'aegis.audit_draft_id_seq', 'SELECT')"
        ).fetchone() == (True, False)
        # Decision functions are executable by aegis_app and not by PUBLIC.
        assert conn.execute(
            "SELECT has_function_privilege('aegis_app', 'aegis.org_grant(text,uuid,text)',"
            " 'EXECUTE'),"
            " has_function_privilege('public', 'aegis.org_grant(text,uuid,text)', 'EXECUTE')"
        ).fetchone() == (True, False)


def test_the_runtime_role_cannot_delete_bindings_or_change_dispositions(proof_db: str) -> None:
    with psycopg.connect(proof_db, autocommit=True) as conn:
        conn.execute("SET ROLE aegis_app")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM aegis.binding")
        conn.execute("RESET ROLE")
        conn.execute("SET ROLE aegis_app")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE aegis.r15_disposition SET sequence = sequence")
        conn.execute("RESET ROLE")


def test_the_migration_cannot_be_run_twice(proof_db: str) -> None:
    """Irreversible and not repeatable: the second run fails at the first CREATE TABLE."""
    with (
        psycopg.connect(proof_db, autocommit=True) as conn,
        pytest.raises(psycopg.errors.DuplicateTable),
    ):
        _run_as_migrator(conn, MIGRATION.read_text())
