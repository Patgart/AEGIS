# SPDX-License-Identifier: AGPL-3.0-only
"""Seeded canaries for the WP-008 health tests (T-1). They are synthetic and never real secrets."""

import pytest

CANARY_PASSWORD = "CANARY-db-pass-7f3a9c"
CANARY_SECRET_KEY = "CANARY-django-key-1b8e02"
CANARY_TOKEN = "CANARY-bearer-token-5d4c61"
CANARY_QUERY = "CANARY-query-value-9e0a2f"
CANARY_BODY = "CANARY-body-email-44c1de"
CANARY_HEADER = "CANARY-header-ua-08f7b3"
CANARY_HOST = "CANARY-host-internal-2a6e90"
CANARIES = (
    CANARY_PASSWORD,
    CANARY_SECRET_KEY,
    CANARY_TOKEN,
    CANARY_QUERY,
    CANARY_BODY,
    CANARY_HEADER,
    CANARY_HOST,
)


@pytest.fixture
def canaries() -> tuple[str, ...]:
    return CANARIES
