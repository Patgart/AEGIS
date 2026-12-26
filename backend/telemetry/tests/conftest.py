# SPDX-License-Identifier: AGPL-3.0-only
"""Pytest fixtures for the WP-008 telemetry tests."""

import pytest

from telemetry.tests.canaries import CANARIES


@pytest.fixture
def canaries() -> tuple[str, ...]:
    return CANARIES
