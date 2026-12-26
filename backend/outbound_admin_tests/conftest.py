# SPDX-License-Identifier: AGPL-3.0-only
"""A disposable PostgreSQL cluster for the destination administration proof (DEC-093).

The cluster is started and removed per test module. It needs the PostgreSQL server binaries
and root (to run them as the postgres user). Without them the module is skipped, and the
proof runs in the CI job that provides PostgreSQL.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from outbound_admin.service import Admin

BIN = Path(os.environ.get("AEGIS_PG_BIN", "/usr/lib/postgresql/16/bin"))
SCHEMA = Path(__file__).resolve().parent.parent / "outbound_admin" / "schema.sql"
MIGRATION_ROLE = "aegis_migration"
APP_ROLE = "aegis_app"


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


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _as_postgres(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["runuser", "-u", "postgres", "--", *args], capture_output=True, text=True, check=False
    )


@dataclass
class Cluster:
    port: int
    data: Path

    def superuser(self, dbname: str = "aegis") -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1", port=self.port, user="postgres", dbname=dbname, autocommit=True
        )

    def app(self, dbname: str = "aegis") -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1", port=self.port, user=APP_ROLE, dbname=dbname, autocommit=True
        )


@pytest.fixture(scope="module")
def cluster() -> Iterator[Cluster]:
    if os.geteuid() != 0 or not (BIN / "pg_ctl").exists():
        pytest.skip("needs root and the PostgreSQL 16 binaries; CI provides PostgreSQL")
    base = Path(tempfile.mkdtemp(prefix="aegis-outbound-admin-"))
    data = base / "data"
    shutil.chown(base, user="postgres")
    port = _free_port()
    _as_postgres(
        str(BIN / "initdb"),
        "-D",
        str(data),
        "--auth=trust",
        "-U",
        "postgres",
        "-E",
        "UTF8",
        "--locale=C",
    )
    started = _as_postgres(
        str(BIN / "pg_ctl"),
        "-D",
        str(data),
        "-o",
        f"-p {port} -k {base} -c listen_addresses=127.0.0.1",
        "-l",
        str(base / "server.log"),
        "-w",
        "start",
    )
    if started.returncode != 0:
        shutil.rmtree(base, ignore_errors=True)
        pytest.skip(f"could not start a disposable cluster: {started.stderr[-300:]}")
    handle = Cluster(port, data)
    try:
        with handle.superuser("postgres") as admin:
            admin.execute(f"CREATE ROLE {MIGRATION_ROLE} NOLOGIN")
            admin.execute(f"CREATE ROLE {APP_ROLE} LOGIN")
            admin.execute("CREATE DATABASE aegis")
        with psycopg.connect(
            host="127.0.0.1", port=port, user="postgres", dbname="aegis", autocommit=True
        ) as db:
            db.execute(f"GRANT CREATE ON SCHEMA public TO {MIGRATION_ROLE}")
            db.execute(f"SET ROLE {MIGRATION_ROLE}")  # the migration role owns the tables
            db.execute("GRANT USAGE ON SCHEMA public TO " + APP_ROLE)
            db.execute(SCHEMA.read_text(encoding="utf-8"))
        yield handle
    finally:
        _as_postgres(str(BIN / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop")
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture()
def clean(cluster: Cluster) -> Iterator[Cluster]:
    with cluster.superuser() as db:
        db.execute(
            "TRUNCATE outbound_audit_event, outbound_credential_binding, "
            "outbound_destination, outbound_health RESTART IDENTITY CASCADE"
        )
    yield cluster


@pytest.fixture()
def admin_env(
    clean: Cluster,
) -> Iterator[tuple[Admin, psycopg.Connection, Permissions, SecondFactor]]:
    perms = Permissions(
        {("ops", "outbound.destinations.manage"), ("ops", "connector.credentials.manage")}
    )
    second = SecondFactor()
    conn = clean.app()
    try:
        admin = Admin(conn, perms, second, AuditTable(), aegis_networks=[])
        yield admin, conn, perms, second
    finally:
        conn.close()
