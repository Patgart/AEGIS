# SPDX-License-Identifier: AGPL-3.0-only
"""pg_dump and restore into a fresh database, with roles and grants (WP-009, DEV-901).

Synthetic data only. Needs AEGIS_TEST_PG_DSN (an admin connection to a disposable server) and
AEGIS_PG_BIN (a directory holding pg_dump and pg_restore of the server's own major version, as
in CI). Skipped otherwise. The source and target databases are created and dropped by the test.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

DSN = os.environ.get("AEGIS_TEST_PG_DSN", "")
BIN = os.environ.get("AEGIS_PG_BIN", "")


def _psql(sql: str, dbname: str = "postgres") -> str:
    parts = dict(item.split("=", 1) for item in DSN.split())
    parts["dbname"] = dbname
    args = [
        "psql",
        "-X",
        "-q",
        "-A",
        "-t",
        "-v",
        "ON_ERROR_STOP=1",
        "-h",
        parts["host"],
        "-p",
        parts["port"],
        "-U",
        parts["user"],
        "-d",
        dbname,
        "-c",
        sql,
    ]
    env = dict(os.environ)
    if "password" in parts:
        env["PGPASSWORD"] = parts["password"]
    return subprocess.run(args, check=True, capture_output=True, text=True, env=env).stdout.strip()


@unittest.skipUnless(DSN and BIN, "AEGIS_TEST_PG_DSN and AEGIS_PG_BIN are needed (disposable PostgreSQL 18)")
class RoundTripTests(unittest.TestCase):
    def setUp(self) -> None:
        self.suffix = uuid.uuid4().hex[:8]
        self.src = f"wp009_src_{self.suffix}"
        self.dst = f"wp009_dst_{self.suffix}"
        self.role = f"wp009_reader_{self.suffix}"
        self._tmp = tempfile.TemporaryDirectory()
        self.dump = Path(self._tmp.name) / "db.dump"

    def tearDown(self) -> None:
        for db in (self.src, self.dst):
            _psql(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)")
        _psql(f"DROP ROLE IF EXISTS {self.role}")
        self._tmp.cleanup()

    def _tool(self, name: str) -> str:
        return str(Path(BIN) / name)

    def _dsn_for(self, dbname: str) -> str:
        return " ".join(part for part in DSN.split() if not part.startswith("dbname=")) + f" dbname={dbname}"

    def test_dump_restores_rows_roles_and_grants_into_a_fresh_database(self) -> None:
        _psql(f"CREATE ROLE {self.role} NOLOGIN")
        _psql(f"CREATE DATABASE {self.src}")
        _psql("CREATE TABLE secrets_probe (id integer PRIMARY KEY, label text NOT NULL)", self.src)
        _psql("INSERT INTO secrets_probe VALUES (1, 'synthetic-a'), (2, 'synthetic-b')", self.src)
        _psql(f"GRANT SELECT ON secrets_probe TO {self.role}", self.src)

        subprocess.run(
            [self._tool("pg_dump"), "-Fc", "-f", str(self.dump), self._dsn_for(self.src)],
            check=True,
            capture_output=True,
        )
        _psql(f"CREATE DATABASE {self.dst}")
        subprocess.run(
            [self._tool("pg_restore"), "--no-owner", "-d", self._dsn_for(self.dst), str(self.dump)],
            check=True,
            capture_output=True,
        )

        rows = _psql("SELECT id, label FROM secrets_probe ORDER BY id", self.dst)
        self.assertEqual(rows.split("\n"), ["1|synthetic-a", "2|synthetic-b"])
        # Roles are cluster-level and not in a per-database dump (WP-009 I-13): the test creates the
        # role on the same server, and the restored grant must work for it.
        self.assertEqual(_psql(f"SELECT has_table_privilege('{self.role}', 'secrets_probe', 'SELECT')", self.dst), "t")


if __name__ == "__main__":
    unittest.main()
