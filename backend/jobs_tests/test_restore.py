# SPDX-License-Identifier: AGPL-3.0-only
"""Dump and restore with running rows (PO-046): after a restore the old leases are returned once.

The dump uses pg_dump and pg_restore from AEGIS_PG_BIN (a directory) or from PATH. They must be a
PostgreSQL 18 client: a client older than the server refuses to dump it. No test is skipped: a
missing client fails the test.
"""

import os
import subprocess
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest

from jobs import store

from .conftest import _dsn


def _tool(name: str) -> str:
    bin_dir = os.environ.get("AEGIS_PG_BIN")
    return str(Path(bin_dir) / name) if bin_dir else name


def _one(conn: Any, sql: str, job_id: int) -> Any:
    row = conn.execute(sql, (job_id,)).fetchone()
    assert row is not None
    return row[0]


def _run(args: list[str]) -> None:
    done = subprocess.run(args, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_a_restore_with_running_rows_returns_each_old_lease_once(
    schema: str, connect: Any, tmp_path: Path
) -> None:
    conn = connect()
    done_id, _ = store.enqueue(conn, "done", {}, queue_bound=10)
    running_id, _ = store.enqueue(conn, "run", {}, queue_bound=10)
    queued_id, _ = store.enqueue(conn, "later", {}, queue_bound=10)
    first = store.claim(conn, lease_s=30, max_running=5)
    assert first is not None and first.id == done_id
    store.commit(conn, first.id, first.token, {"n": 1})
    running = store.claim(conn, lease_s=1, max_running=5)
    assert running is not None and running.id == running_id

    dump = tmp_path / "dump.custom"
    base = _dsn()
    _run([_tool("pg_dump"), "-Fc", "-n", schema, "-f", str(dump), "-d", base])

    # The dump is taken with a live lease; the restore brings it back after the lease has ended.
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f"DROP SCHEMA {schema} CASCADE")
    _run([_tool("pg_restore"), "-d", base, str(dump)])
    time.sleep(1.2)

    restored = psycopg.connect(f"{base} options='-c search_path={schema}'", autocommit=True)
    try:
        assert _one(restored, "SELECT status FROM jobs WHERE id = %s", running_id) == "running"
        assert store.reconcile(restored)["returned"] == 1  # the old lease is returned once
        assert store.reconcile(restored)["returned"] == 0
        restored.execute("UPDATE jobs SET due_at = now()")
        again = store.claim(restored, lease_s=30, max_running=5)
        assert again is not None and again.id == running_id and again.attempts == 2
        with pytest.raises(store.LeaseLostError):
            store.commit(restored, running.id, running.token, {"stale": True})
        store.commit(restored, again.id, again.token, {"fresh": True})
        counts: dict[int, int] = dict(
            restored.execute("SELECT job_id, count(*) FROM job_results GROUP BY job_id").fetchall()
        )
        assert counts == {done_id: 1, running_id: 1}  # one result per job; no stale result
        assert _one(restored, "SELECT status FROM jobs WHERE id = %s", queued_id) == "queued"
    finally:
        restored.close()
