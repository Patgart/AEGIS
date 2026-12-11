"""Real-PostgreSQL fixtures.

Set AEGIS_TEST_PG_ADMIN_URL to a superuser (or CREATEROLE + CREATEDB) connection URL,
e.g. postgresql://postgres:postgres@127.0.0.1:5432/postgres. Each test session creates
a uniquely named database and migrator/runtime role pair using the same provisioning
script as the Compose deployment, and drops them afterwards.

Without the variable these tests are skipped locally. CI sets AEGIS_TEST_REQUIRE_PG=1
so that a missing database fails the run instead of silently skipping.
"""

from __future__ import annotations

import os
import secrets
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.core.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROVISION_SCRIPT = BACKEND_DIR.parent / "deploy" / "postgres" / "initdb" / "provision-roles.psql"
ADMIN_URL = os.environ.get("AEGIS_TEST_PG_ADMIN_URL")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/integration" in str(item.fspath):
            item.add_marker(pytest.mark.postgres)
    if ADMIN_URL:
        return
    if os.environ.get("AEGIS_TEST_REQUIRE_PG") == "1":
        raise pytest.UsageError("AEGIS_TEST_REQUIRE_PG=1 but AEGIS_TEST_PG_ADMIN_URL is unset")
    skip = pytest.mark.skip(reason="AEGIS_TEST_PG_ADMIN_URL not set")
    for item in items:
        if "tests/integration" in str(item.fspath):
            item.add_marker(skip)


@dataclass(frozen=True)
class Database:
    host: str
    port: int
    name: str
    migrator: str
    runtime: str
    migrator_password_file: Path
    runtime_password_file: Path
    worker: str
    worker_password_file: Path

    def password_file(self, role: str) -> Path:
        if role == self.migrator:
            return self.migrator_password_file
        if role == self.worker:
            return self.worker_password_file
        return self.runtime_password_file

    def settings(self, role: str, **overrides: object) -> Settings:
        password_file = self.password_file(role)
        values: dict[str, object] = {
            "environment": "test",
            "db_host": self.host,
            "db_port": self.port,
            "db_name": self.name,
            "db_user": role,
            "db_password_file": password_file,
            "db_sslmode": "disable",
            "db_runtime_role": self.runtime,
            "db_worker_role": self.worker,
        }
        values.update(overrides)
        return Settings(**values)  # type: ignore[arg-type]

    def env(self, role: str) -> dict[str, str]:
        settings = self.settings(role)
        env = {k: v for k, v in os.environ.items() if not k.startswith("AEGIS_")}
        env.update(
            {
                "AEGIS_DB_HOST": settings.db_host,
                "AEGIS_DB_PORT": str(settings.db_port),
                "AEGIS_DB_NAME": settings.db_name,
                "AEGIS_DB_USER": settings.db_user,
                "AEGIS_DB_PASSWORD_FILE": str(settings.db_password_file),
                "AEGIS_DB_SSLMODE": "disable",
                "AEGIS_DB_RUNTIME_ROLE": self.runtime,
                "AEGIS_DB_WORKER_ROLE": self.worker,
                "AEGIS_LOG_LEVEL": "WARNING",
            }
        )
        return env

    def connect(self, role: str) -> psycopg.Connection:
        password_file = self.password_file(role)
        return psycopg.connect(
            host=self.host,
            port=self.port,
            dbname=self.name,
            user=role,
            password=password_file.read_text().strip(),
            sslmode="disable",
            autocommit=True,
        )


def _admin() -> psycopg.Connection:
    assert ADMIN_URL
    return psycopg.connect(ADMIN_URL, autocommit=True)


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Database]:
    """A fresh, unmigrated database with provisioned roles (function scope)."""
    suffix = secrets.token_hex(4)
    name, migrator, runtime = f"aegis_t_{suffix}", f"aegis_mig_{suffix}", f"aegis_rt_{suffix}"
    migrator_pw = tmp_path / "migrator_password"
    runtime_pw = tmp_path / "runtime_password"
    worker, worker_pw = f"aegis_wk_{suffix}", tmp_path / "worker_password"
    for file in (migrator_pw, runtime_pw, worker_pw):
        file.write_text(secrets.token_urlsafe(24) + "\n")

    with _admin() as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    info = psycopg.conninfo.conninfo_to_dict(ADMIN_URL)
    host, port = str(info.get("host", "127.0.0.1")), int(info.get("port", 5432))
    env = dict(os.environ)
    if info.get("password"):
        env["PGPASSWORD"] = str(info["password"])
    subprocess.run(
        [
            "psql",
            "--no-psqlrc",
            "-q",
            "-h",
            host,
            "-p",
            str(port),
            "-U",
            str(info.get("user", "postgres")),
            "-d",
            name,
            "-v",
            f"db_name={name}",
            "-v",
            f"migrator_role={migrator}",
            "-v",
            f"runtime_role={runtime}",
            "-v",
            f"migrator_password_file={migrator_pw}",
            "-v",
            f"runtime_password_file={runtime_pw}",
            "-v",
            f"worker_role={worker}",
            "-v",
            f"worker_password_file={worker_pw}",
            "-f",
            str(PROVISION_SCRIPT),
        ],
        check=True,
        env=env,
    )
    try:
        yield Database(
            host, port, name, migrator, runtime, migrator_pw, runtime_pw, worker, worker_pw
        )
    finally:
        with _admin() as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )
            for role in (worker, runtime, migrator):
                admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


def alembic(
    database: Database, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["alembic", *args],
        cwd=BACKEND_DIR,
        env={**database.env(database.migrator), **(env or {})},
        capture_output=True,
        text=True,
        timeout=120,
    )
