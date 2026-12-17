# SPDX-License-Identifier: AGPL-3.0-only
"""Access to the reviewed contract (backend/contracts/openapi/aegis-api-v1.yaml)."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import yaml
from openapi_schema_validator import OAS31Validator

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "openapi" / "aegis-api-v1.yaml"


@cache
def spec() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
    return loaded


def schema_errors(schema: Any, instance: Any) -> list[str]:
    root = {"$ref": "#/x-check", "components": spec()["components"], "x-check": schema}
    validator = OAS31Validator(root, format_checker=OAS31Validator.FORMAT_CHECKER)
    return [e.message for e in validator.iter_errors(instance)]


def problem_errors(body: Any) -> list[str]:
    return schema_errors({"$ref": "#/components/schemas/Problem"}, body)
