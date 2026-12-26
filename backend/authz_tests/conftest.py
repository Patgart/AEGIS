# SPDX-License-Identifier: AGPL-3.0-only
"""WP-005 draft tests on PostgreSQL. Synthetic data, disposable database ``aegis_authz_test``.

``AEGIS_TEST_PG_DSN`` names a server the test may create a database on (CI: PostgreSQL 18).
Without it the tests skip, unless ``AEGIS_TEST_PG_REQUIRED=1`` makes absence an error.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from authz import store

DB_NAME = "aegis_authz_test"
TEST_SCHEMA = """
CREATE TABLE authz.test_account (
    id uuid PRIMARY KEY, username text NOT NULL UNIQUE,
    is_active boolean NOT NULL, needs_reenrolment boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now());
CREATE VIEW authz.principal_user AS
    SELECT id, username, is_active, needs_reenrolment FROM authz.test_account;
CREATE TABLE authz.test_event (
    id bigint PRIMARY KEY, actor_id uuid NOT NULL REFERENCES authz.test_account (id),
    action text NOT NULL, outcome text NOT NULL, target text NOT NULL,
    occurred_at timestamptz NOT NULL);
CREATE TABLE authz.test_enrolment (
    singleton integer PRIMARY KEY CHECK (singleton = 1), state text NOT NULL,
    token_version bigint NOT NULL, completed_at timestamptz);
INSERT INTO authz.test_enrolment VALUES (1, 'none', 0, NULL);
CREATE VIEW authz.r15_evidence AS
    SELECT e.id AS event_id, a.id AS actor_id, e.action, e.outcome, e.target,
           e.occurred_at, a.created_at AS account_created_at,
           en.state AS enrolment_state, en.token_version AS enrolment_token_version,
           en.completed_at AS enrolment_completed_at
    FROM authz.test_account a
    LEFT JOIN authz.test_event e ON e.actor_id = a.id
    CROSS JOIN authz.test_enrolment en;
CREATE TABLE authz.test_object (
    id uuid PRIMARY KEY, anchors uuid[] NOT NULL);
"""


def _admin_dsn() -> str | None:
    return os.environ.get("AEGIS_TEST_PG_DSN")


@pytest.fixture(scope="session")
def dsn() -> Iterator[str]:
    base = _admin_dsn()
    if not base:
        if os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1":
            raise pytest.UsageError("AEGIS_TEST_PG_REQUIRED=1 but AEGIS_TEST_PG_DSN is not set")
        pytest.skip("no PostgreSQL: set AEGIS_TEST_PG_DSN")
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {DB_NAME}")
        for role in ("authz_app", "authz_migration"):
            exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
            if exists.fetchone() is None:
                admin.execute(f"CREATE ROLE {role} NOLOGIN")
    target = _with_dbname(base, DB_NAME)
    with psycopg.connect(target, autocommit=True) as conn:
        store.apply_migration(conn, "0001_authz_draft.sql")
        conn.execute(TEST_SCHEMA)
        store.apply_migration(conn, "0002_authz_grants.sql")
        conn.execute("GRANT SELECT ON authz.principal_user, authz.r15_evidence TO authz_migration")
        conn.execute("GRANT SELECT ON authz.principal_user TO authz_app")
        conn.execute("GRANT SELECT ON authz.test_object TO authz_app")  # list predicate test
        store.seed_registry(conn)
    yield target


def _with_dbname(dsn_text: str, name: str) -> str:
    parts = [p for p in dsn_text.split() if not p.startswith("dbname=")]
    return " ".join([*parts, f"dbname={name}"])


@pytest.fixture
def conn(dsn: str) -> Iterator[Any]:
    """Fresh data for each test (schema and seeded registry stay)."""
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(
            "TRUNCATE authz.binding_group, authz.binding, authz.domain_group_member,"
            " authz.domain_group, authz.service_account_token, authz.service_account,"
            " authz.audit_draft, authz.test_object, authz.test_event, authz.test_account,"
            " authz.r15_disposition"
        )
        # Custom roles are per test; built-in roles stay (names are unique per database).
        c.execute(
            "DELETE FROM authz.role_permission WHERE role_id IN"
            " (SELECT id FROM authz.role WHERE builtin_key IS NULL)"
        )
        c.execute("DELETE FROM authz.role WHERE builtin_key IS NULL")
        c.execute("UPDATE authz.binding_set SET version = 0 WHERE id = 1")
        c.execute(
            "UPDATE authz.test_enrolment SET state = 'none', token_version = 0,"
            " completed_at = NULL WHERE singleton = 1"
        )
        yield c


@pytest.fixture
def app(dsn: str) -> Iterator[Any]:
    """Connection that runs as authz_app (administration and policy decisions)."""
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("SET ROLE authz_app")
        yield c


@pytest.fixture
def mig(dsn: str) -> Iterator[Any]:
    """Connection that runs as authz_migration (host maintenance: disposition and repair)."""
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("SET ROLE authz_migration")
        yield c


def new_user(c: Any, username: str, *, active: bool = True, restricted: bool = False) -> uuid.UUID:
    uid = uuid.uuid4()
    c.execute(
        "INSERT INTO authz.test_account (id, username, is_active, needs_reenrolment)"
        " VALUES (%s, %s, %s, %s)",
        (uid, username, active, restricted),
    )
    return uid


def grant(
    c: Any,
    principal: uuid.UUID,
    role_key: str,
    groups: list[uuid.UUID] | None = None,
    editor: uuid.UUID | None = None,
) -> uuid.UUID:
    return store.grant_binding(
        c,
        editor=editor or principal,
        kind="user",
        principal=principal,
        role_id=store.builtin_role_id(role_key),
        groups=groups,
    )


def new_group(c: Any, name: str, domains: list[uuid.UUID]) -> uuid.UUID:
    gid = uuid.uuid4()
    c.execute("INSERT INTO authz.domain_group (id, name) VALUES (%s, %s)", (gid, name))
    for d in domains:
        c.execute(
            "INSERT INTO authz.domain_group_member (group_id, domain_id) VALUES (%s, %s)", (gid, d)
        )
    return gid


def bind_admin(c: Any, user: uuid.UUID) -> None:
    """Bootstrap an organisation administrator directly (test setup only, not the repair)."""
    c.execute(
        "INSERT INTO authz.binding (id, principal_kind, principal_id, role_id, scope_kind)"
        " VALUES (%s, 'user', %s, %s, 'organisation')",
        (uuid.uuid4(), user, store.builtin_role_id(store.ADMIN_ROLE)),
    )


def in_future(days: int = 30) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)
