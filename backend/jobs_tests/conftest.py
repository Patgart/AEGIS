# SPDX-License-Identifier: AGPL-3.0-only
"""PostgreSQL fixtures for the PO-021 runner tests. Each test gets a fresh schema.

AEGIS_JOBS_TEST_DSN must name a disposable PostgreSQL 18 database. It is required: the tests
fail rather than skip when it is missing, so an unrun suite can never pass (DoD).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

SCHEMA_SQL = (Path(__file__).resolve().parent.parent / "jobs" / "schema.sql").read_text()


def _dsn() -> str:
    dsn = os.environ.get("AEGIS_JOBS_TEST_DSN")
    if not dsn:
        raise RuntimeError("AEGIS_JOBS_TEST_DSN is required: the runner tests need PostgreSQL")
    return dsn


@pytest.fixture
def schema() -> Iterator[str]:
    name = f"jt_{uuid.uuid4().hex[:16]}"
    with psycopg.connect(_dsn(), autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {name}")
    try:
        yield name
    finally:
        with psycopg.connect(_dsn(), autocommit=True) as admin:
            admin.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def connect(schema: str) -> Iterator[Any]:
    opened: list[psycopg.Connection[Any]] = []

    def factory() -> psycopg.Connection[Any]:
        conn = psycopg.connect(_dsn(), autocommit=True, options=f"-c search_path={schema}")
        opened.append(conn)
        return conn

    setup = factory()
    setup.execute(SCHEMA_SQL)
    try:
        yield factory
    finally:
        for conn in opened:
            conn.close()


@pytest.fixture
def conn(connect: Any) -> psycopg.Connection[Any]:
    return connect()  # type: ignore[no-any-return]
