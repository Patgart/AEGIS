# SPDX-License-Identifier: AGPL-3.0-only
"""The destination administration proof on a PostgreSQL server named by a required DSN (DEC-093).

``AEGIS_OUTBOUND_ADMIN_TEST_DSN`` names a server the test may create a database on, as a
superuser (CI provides the PostgreSQL 18 service). Without it the tests fail; they never skip.
Each run creates the database ``aegis_outbound_admin_test``, schema ``aegis`` owned by the
migration role ``aegis_migrator``, and applies ``schema.sql`` as that owner. The runtime role
``aegis_app`` is reached with ``SET ROLE``, so every check runs under its privileges.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from outbound_admin.service import Admin
from outbound_seal.seal import KEY_BYTES, key_id_for

DSN_ENV = "AEGIS_OUTBOUND_ADMIN_TEST_DSN"
TEST_DATABASE = "aegis_outbound_admin_test"
SCHEMA_NAME = "aegis"
MIGRATOR = "aegis_migrator"
APP_ROLE = "aegis_app"
SCHEMA_SQL = Path(__file__).resolve().parent.parent / "outbound_admin" / "schema.sql"
_SEARCH_PATH = f"-c search_path={SCHEMA_NAME}"


@dataclass
class Permissions:
    granted: set[tuple[str, str]] = field(default_factory=set)

    def allowed(self, actor: str, permission: str) -> bool:
        return (actor, permission) in self.granted


@dataclass
class SecondFactor:
    valid: str = "fresh-totp-123"

    def verify(self, actor: str, proof: str | None) -> bool:
        return proof == self.valid


class AuditTable:
    """Writes to outbound_audit_event on the caller's connection, inside its transaction."""

    def write(
        self, conn: psycopg.Connection, actor: str, event: str, detail: dict[str, object]
    ) -> None:
        conn.execute(
            "INSERT INTO outbound_audit_event (actor, event, detail) VALUES (%s, %s, %s)",
            (actor, event, Jsonb(detail)),
        )


def _connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, autocommit=True, options=_SEARCH_PATH)


@dataclass
class Cluster:
    dsn: str
    keys: dict[str, bytes] = field(default_factory=dict)  # key ID -> key, generated per run
    active_key: str = ""

    def superuser(self) -> psycopg.Connection:
        return _connect(self.dsn)

    def app(self) -> psycopg.Connection:
        conn = _connect(self.dsn)
        conn.execute(f"SET ROLE {APP_ROLE}")
        return conn


@pytest.fixture(scope="module")
def cluster() -> Iterator[Cluster]:
    dsn = os.environ.get(DSN_ENV, "").strip()
    if not dsn:
        pytest.fail(f"{DSN_ENV} is required: a PostgreSQL server for the administration proof")
    server = make_conninfo(dsn, dbname="postgres")
    with psycopg.connect(server, autocommit=True) as db:
        db.execute(f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)")
        db.execute(f"CREATE DATABASE {TEST_DATABASE}")
        for role in (MIGRATOR, APP_ROLE):  # cluster-wide: created once, reused
            if db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
                db.execute(f"CREATE ROLE {role} NOLOGIN")
    test_dsn = make_conninfo(dsn, dbname=TEST_DATABASE)
    with psycopg.connect(test_dsn, autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {SCHEMA_NAME} AUTHORIZATION {MIGRATOR}")
    with _connect(test_dsn) as db:
        db.execute(f"SET ROLE {MIGRATOR}")  # the migration role owns the schema and its tables
        db.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
    keys = {key_id_for(k): k for k in (os.urandom(KEY_BYTES), os.urandom(KEY_BYTES))}
    active = next(iter(keys))
    with _connect(test_dsn) as db:
        db.execute(f"SET ROLE {MIGRATOR}")
        # Stand-ins for the data ring's state (WP-006 owns the real tables; ADR-036 D6).
        db.execute(
            "CREATE TABLE data_key_state (id integer PRIMARY KEY CHECK (id = 1),"
            " active text NOT NULL, epoch bigint NOT NULL DEFAULT 1)"
        )
        db.execute(
            "CREATE TABLE data_key_usage (key_id text PRIMARY KEY,"
            " uses bigint NOT NULL DEFAULT 0 CHECK (uses >= 0))"
        )
        db.execute("INSERT INTO data_key_state (id, active) VALUES (1, %s)", (active,))
        for key_id in keys:
            db.execute("INSERT INTO data_key_usage (key_id) VALUES (%s)", (key_id,))
        # One function owned by the migration role (DEC-098): shared lock on the state row until
        # commit, limit check, one use counted, active key ID returned. The runtime role has
        # EXECUTE only, so it cannot reset the counter.
        db.execute(
            "CREATE FUNCTION data_key_count_use() RETURNS text LANGUAGE plpgsql"
            " SECURITY DEFINER SET search_path = aegis, pg_temp AS $$"
            " DECLARE k text;"
            " BEGIN"
            "   SELECT active INTO k FROM data_key_state WHERE id = 1 FOR SHARE;"
            "   UPDATE data_key_usage SET uses = uses + 1"
            "    WHERE key_id = k AND uses < 4294967296 RETURNING key_id INTO k;"
            "   IF k IS NULL THEN RAISE EXCEPTION 'data-key-unavailable'; END IF;"
            "   RETURN k;"
            " END $$"
        )
        db.execute("REVOKE ALL ON FUNCTION data_key_count_use() FROM PUBLIC")
        db.execute(f"GRANT EXECUTE ON FUNCTION data_key_count_use() TO {APP_ROLE}")
    try:
        yield Cluster(test_dsn, keys=keys, active_key=active)
    finally:
        with psycopg.connect(server, autocommit=True) as db:
            db.execute(f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)")


@pytest.fixture()
def clean(cluster: Cluster) -> Iterator[Cluster]:
    with cluster.superuser() as db:
        db.execute(
            "TRUNCATE outbound_audit_event, outbound_credential_value, "
            "outbound_credential_binding, outbound_destination, outbound_health "
            "RESTART IDENTITY CASCADE"
        )
        db.execute("UPDATE outbound_policy_state SET revision = 1 WHERE id = 1")
        db.execute("UPDATE data_key_state SET active = %s WHERE id = 1", (cluster.active_key,))
        db.execute("UPDATE data_key_usage SET uses = 0")
    yield cluster


@pytest.fixture()
def admin_env(
    clean: Cluster,
) -> Iterator[tuple[Admin, psycopg.Connection, Permissions, SecondFactor]]:
    perms = Permissions(
        {
            ("ops", "outbound.destinations.manage"),
            ("ops", "connector.credentials.manage"),
            ("ops", "outbound.organisation.authority"),
        }
    )
    second = SecondFactor()
    conn = clean.app()
    try:
        admin = Admin(conn, perms, second, AuditTable(), aegis_networks=[])
        yield admin, conn, perms, second
    finally:
        conn.close()
