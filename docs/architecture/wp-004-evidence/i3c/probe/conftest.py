# SPDX-License-Identifier: AGPL-3.0-only
"""DISPOSABLE PROBE fixtures (WP-004 I3c discovery). Run from ``backend/`` with the identity
test fixtures loaded as a plugin; see ../README.md for the exact command."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from django.db import connection

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reset_model


@pytest.fixture
def reset_events(fresh_state: None) -> None:
    """Stand-in for the proposed ``identity.0004`` (two event actions), applied to the
    disposable test database only."""
    with connection.cursor() as cursor:
        cursor.execute(reset_model.WIDEN_EVENTS)
