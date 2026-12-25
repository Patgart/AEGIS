# SPDX-License-Identifier: AGPL-3.0-only
"""F-063 (COORD-20261222-PO-006): a failed assertion in a contention test must not hang its
teardown.

Runs the two successive-holder tests of ``test_pg_contention.py`` in a subprocess with
``AEGIS_F063_FORCE_FAILURE=1``. Each then fails while its second transaction still holds the
key or the job row. That is the state in which the earlier teardown (``DROP SCHEMA`` with
no lock bound) could wait forever. The run must end within a fixed bound with exactly
these two failures, no teardown error, no leftover schema and no leftover backend.

Same prerequisites as ``test_pg_contention.py``: ``AEGIS_TEST_PG_DSN`` names a disposable
server; with ``AEGIS_TEST_PG_REQUIRED=1`` a missing DSN fails instead of skipping.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg
import pytest

DSN = os.environ.get("AEGIS_TEST_PG_DSN", "")
REQUIRED = os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1"
BACKEND = Path(__file__).resolve().parents[1]
# Two tests of about 4 s each, plus the bounded clean-up (10 s per test at most) and start-up.
RUN_BOUND_SECONDS = 90

if not DSN:
    if REQUIRED:
        raise RuntimeError("AEGIS_TEST_PG_REQUIRED=1 but AEGIS_TEST_PG_DSN is not set")
    pytest.skip("AEGIS_TEST_PG_DSN not set: no disposable PostgreSQL", allow_module_level=True)


def _leftovers() -> tuple[int, int]:
    with psycopg.connect(DSN, autocommit=True) as conn:
        schemas = conn.execute(
            "SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'f027\\_%'"
        ).fetchone()
        backends = conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name LIKE 'f027\\_%'"
        ).fetchone()
    assert schemas is not None and backends is not None
    return int(schemas[0]), int(backends[0])


def test_forced_failures_with_a_held_lock_end_in_bounded_time() -> None:
    before = _leftovers()
    env = {**os.environ, "AEGIS_F063_FORCE_FAILURE": "1"}
    started = time.monotonic()
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-s",
            "-p",
            "no:cacheprovider",
            "tests/test_pg_contention.py",
            "-k",
            "successive_holders",
        ],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=RUN_BOUND_SECONDS,
        check=False,
    )
    elapsed = time.monotonic() - started
    summary = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else ""
    print(f"F-063 forced-failure run: {elapsed:.1f} s, exit {done.returncode}, {summary!r}")
    for line in done.stdout.splitlines():
        if "F-063 clean-up" in line:
            print(line[:300])
    assert done.returncode == 1, done.stdout[-2000:]
    assert "2 failed" in summary and "error" not in summary, summary
    assert done.stdout.count("F-063 forced failure while the second holder holds") >= 2
    assert _leftovers() == before, "schema or backend left behind"
