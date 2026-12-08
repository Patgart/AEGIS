"""Print the published OpenAPI documents.

- ``python -m app.openapi_export > openapi.json``: the API as implemented.
- ``python -m app.openapi_export --phase1 > ../contracts/phase1/openapi.json``: the frozen
  Phase 1 contract: the implemented API plus the WP-004 domain operations, which are
  contract-only until WP-004 lands (app/domains/contract.py).

Developer 2 consumes both; CI fails when either drifts from the code
(tests/unit/test_openapi_contract.py).
"""

from __future__ import annotations

import json
import sys
from typing import Any

from app.core.config import Settings
from app.main import API_V1_PREFIX, create_app


def _dump(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def render() -> str:
    return _dump(create_app(Settings(environment="development")).openapi())


def render_phase1() -> str:
    from app.domains import contract

    app = create_app(Settings(environment="development"))
    app.include_router(contract.router, prefix=API_V1_PREFIX)
    app.title = "AEGIS API (Phase 1 contract)"
    return _dump(app.openapi())


if __name__ == "__main__":
    sys.stdout.write(render_phase1() if "--phase1" in sys.argv[1:] else render())
