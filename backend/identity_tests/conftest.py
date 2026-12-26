# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I1 and I2 tests on PostgreSQL (run with ``--ds=apidev.identity_settings``).

The database comes from ``AEGIS_TEST_PG_DSN`` (CI: the official PostgreSQL 18.7 service).
Without it every test here is skipped, unless ``AEGIS_TEST_PG_REQUIRED=1`` makes the absence
an error. Synthetic data only; pytest-django creates and drops ``aegis_identity_test``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.conf import settings
from pytest_django import Settings


def pytest_configure(config: pytest.Config) -> None:
    """Failure reports of identity tests never print function arguments (PO-007 F-052).

    The long traceback style lists the arguments of every frame, and identity tests pass
    synthetic passwords, TOTP secrets and recovery codes to helpers. The short style keeps
    the failing source line and the assertion explanation; tests compare secrets through
    booleans so that the explanation carries no secret either. ``--showlocals`` would print
    locals and must not be used with these tests (CI does not).
    """
    if config.option.tbstyle in ("auto", "long"):
        config.option.tbstyle = "short"


def pytest_sessionstart(session: pytest.Session) -> None:
    """Test cluster roles (WP-006, identity.0006): the migration grants to the product roles and
    requires aegis_audit_maint (F-135). Roles are cluster-wide, so they are created only when
    missing, with the same attributes as db-init. Synthetic test cluster only."""
    dsn = os.environ.get("AEGIS_TEST_PG_DSN")
    if not dsn:
        return
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        for role in ("aegis_migrator", "aegis_app", "aegis_audit_maint"):
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            if exists is None:
                login = " LOGIN" if role != "aegis_audit_maint" else " NOLOGIN"
                conn.execute(f"CREATE ROLE {role}{login} NOSUPERUSER NOINHERIT")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if settings.DATABASES:
        return
    if os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1":
        raise pytest.UsageError("AEGIS_TEST_PG_REQUIRED=1 but AEGIS_TEST_PG_DSN is not set")
    skip = pytest.mark.skip(reason="no PostgreSQL: set AEGIS_TEST_PG_DSN")
    for item in items:
        item.add_marker(skip)


class Clock:
    """Controlled clock for expiry tests."""

    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 21, 8, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture(autouse=True)
def boundary_config(settings: Settings) -> Settings:
    """Integrated mode with the peer attestation and no source policy (ADR-034 D7/D8); tests
    of the boundary change these settings, which resets ``identity.boundary``'s cache."""
    settings.AEGIS_PROXY_MODE = "integrated"
    settings.AEGIS_CLIENT_ADDRESS = "peer"
    settings.AEGIS_RELAY_TRUSTED_CIDRS = None
    settings.AEGIS_ADMIN_SOURCE_CIDRS = None
    # PO-021: the Browser's REMOTE_ADDR is Caddy's address on the edge network.
    settings.AEGIS_PROXY_PEERS = "172.31.0.2"
    settings.AEGIS_PROXY_EDGE_SUBNETS = "172.31.0.0/24"
    return settings


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def fresh_state(transactional_db: None) -> Iterator[None]:
    """A flushed database with the enrolment row as the migration creates it."""
    from identity.models import EnrolmentState

    EnrolmentState.objects.all().delete()
    EnrolmentState.objects.create(singleton=True)
    yield


@pytest.fixture
def key_ring(tmp_path: Path, settings: Settings) -> Path:
    """A synthetic key ring (I2, K1) configured for the views and services."""
    from identity_tests.support import make_ring

    ring = tmp_path / "ring"
    make_ring(ring)
    settings.AEGIS_IDENTITY_KEYRING_DIR = str(ring)
    return ring


@pytest.fixture
def view_clock(clock: Clock, monkeypatch: pytest.MonkeyPatch) -> Clock:
    """The controlled clock, also for the internal views (``identity.clock.now``)."""
    monkeypatch.setattr("identity.clock.now", clock)
    return clock
