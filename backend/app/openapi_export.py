"""Print the published OpenAPI document: ``python -m app.openapi_export > openapi.json``.

The committed ``openapi.json`` is the contract Developer 2 consumes; CI fails when it
drifts from the code (tests/unit/test_openapi_contract.py).
"""

from __future__ import annotations

import json
import sys

from app.core.config import Settings
from app.main import create_app


def render() -> str:
    schema = create_app(Settings(environment="development")).openapi()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
