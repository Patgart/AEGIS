"""Print the published OpenAPI documents.

- ``python -m app.openapi_export > openapi.json``: the API as implemented.
- ``python -m app.openapi_export --phase1 > ../contracts/phase1/openapi.json``: the frozen
  Phase 1 contract (fully implemented since WP-004; later routes are left out).

Developer 2 consumes both; CI fails when either drifts from the code
(tests/unit/test_openapi_contract.py).
"""

from __future__ import annotations

import json
import sys
from typing import Any

from app.core.config import Settings
from app.main import create_app


def _dump(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def render() -> str:
    # The implemented API, including routes an operator must enable (report intake).
    settings = Settings(environment="development", report_intake_enabled=True)
    return _dump(create_app(settings).openapi())


# Added after the Phase 1 freeze (WP-008/WP-009, docs/api/REPORTS.md, ANALYTICS.md);
# not part of that contract.
PHASE2_CAPABILITIES = frozenset({"reports:read", "reports:submit", "analytics:read"})


def render_phase1() -> str:
    # The Phase 1 contract is the implemented API minus later additions, so the frozen
    # document stays byte-identical while Phase 2 routes are added.
    app = create_app(Settings(environment="development"))  # report intake off by default
    app.title = "AEGIS API (Phase 1 contract)"
    schema = app.openapi()
    capability = schema["components"]["schemas"]["Capability"]
    capability["enum"] = [c for c in capability["enum"] if c not in PHASE2_CAPABILITIES]
    return _dump(schema)


if __name__ == "__main__":
    sys.stdout.write(render_phase1() if "--phase1" in sys.argv[1:] else render())
