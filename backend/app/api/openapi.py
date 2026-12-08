"""Machine-readable declarations for headers that FastAPI does not derive itself."""

from __future__ import annotations

from typing import Any

# Unsafe methods are checked by middleware dependencies (app/api/deps.py), not by a
# typed parameter, so the header is declared here for clients and contract tests.
CSRF_HEADER: dict[str, Any] = {
    "parameters": [
        {
            "name": "X-CSRF-Token",
            "in": "header",
            "required": True,
            "schema": {"type": "string"},
            "description": "csrf_token from POST/GET /api/v1/session. The browser must "
            "also send Origin equal to the configured public origin.",
        }
    ]
}

RETRY_AFTER: dict[str, Any] = {
    "Retry-After": {
        "description": "Seconds to wait before retrying",
        "schema": {"type": "integer", "minimum": 1},
    }
}
