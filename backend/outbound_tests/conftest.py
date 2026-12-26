# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for the outbound tests: one fixture server set per test module."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from outbound_tests.fixtures import Fixtures


@pytest.fixture(scope="module")
def fx(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Fixtures]:
    fixtures = Fixtures(tmp_path_factory.mktemp("outbound"))
    yield fixtures
    fixtures.close()
