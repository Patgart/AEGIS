"""Print the published OpenAPI documents.

- ``python -m app.openapi_export > openapi.json``: the API as implemented.
- ``python -m app.openapi_export --phase1 > ../contracts/phase1/openapi.json``: the frozen
  Phase 1 contract (fully implemented since WP-004).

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
    return _dump(create_app(Settings(environment="development")).openapi())


def render_phase1() -> str:
    # Since WP-004 the Phase 1 contract is fully implemented: same document, own title.
    app = create_app(Settings(environment="development"))
    app.title = "AEGIS API (Phase 1 contract)"
    return _dump(app.openapi())


if __name__ == "__main__":
    sys.stdout.write(render_phase1() if "--phase1" in sys.argv[1:] else render())
