# SPDX-License-Identifier: AGPL-3.0-only
"""Seeded canaries for the WP-008 telemetry tests (T-1). Synthetic, never real secrets.

Built at import time from a name so that no literal in the repository looks like a credential.
"""

import hashlib


def _canary(name: str) -> str:
    return f"CANARY-{name}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


CANARY_PASSWORD = _canary("db-pass")
CANARY_SECRET_KEY = _canary("django-key")
CANARY_TOKEN = _canary("bearer-token")
CANARY_QUERY = _canary("query-value")
CANARY_BODY = _canary("body-email")
CANARY_HEADER = _canary("header-ua")
CANARY_HOST = _canary("host-internal")
CANARIES = (
    CANARY_PASSWORD,
    CANARY_SECRET_KEY,
    CANARY_TOKEN,
    CANARY_QUERY,
    CANARY_BODY,
    CANARY_HEADER,
    CANARY_HOST,
)
