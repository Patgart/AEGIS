# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I1 tests on PostgreSQL (run with ``--ds=apidev.identity_settings``).

The database comes from ``AEGIS_TEST_PG_DSN`` (CI: the official PostgreSQL 18.7 service).
Without it every test here is skipped, unless ``AEGIS_TEST_PG_REQUIRED=1`` makes the absence
an error. Synthetic data only; pytest-django creates and drops ``aegis_identity_test``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from django.conf import settings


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
