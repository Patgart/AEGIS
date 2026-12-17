# SPDX-License-Identifier: AGPL-3.0-only
"""Runtime-only smoke check (F-028). Run in an environment synced without dependency
groups (``uv sync --locked --no-default-groups``):

    python -m harness.runtime_smoke

It fails unless the installed distributions are exactly the runtime closure from
uv.lock, no schema or test tool is installed or imported, Django starts with the
candidate URL configuration, its system checks pass, and the public meta operation and
problem responses answer as the contract says. Standard library, Django and DRF only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from importlib.metadata import distributions

GENERATOR_MODULES = ("drf_spectacular", "uritemplate", "inflection", "jsonschema", "yaml")
TEST_MODULES = ("pytest", "pytest_django", "openapi_spec_validator", "schema_tools")


def check(condition: bool, message: str) -> None:
    print(("PASS " if condition else "FAIL ") + message)
    if not condition:
        raise SystemExit(1)


def main() -> None:
    from harness.closure import RUNTIME, closure

    locked = closure()
    names = {d.metadata["Name"].lower().replace("_", "-") for d in distributions()}
    print(f"python {sys.version.split()[0]}")
    for name in sorted(names):
        print(f"installed {name}")
    check(set(locked) == RUNTIME, f"locked runtime closure is {sorted(RUNTIME)}")
    check(names == RUNTIME, "installed distributions are exactly the runtime closure")
    for module in GENERATOR_MODULES + TEST_MODULES:
        if module == "schema_tools":
            continue  # a source directory of this project, never on the runtime path
        check(importlib.util.find_spec(module) is None, f"{module} is not installed")

    os.environ["DJANGO_SETTINGS_MODULE"] = "harness.runtime_settings"
    import django
    from django.core.management import call_command
    from django.test import Client

    django.setup()
    call_command("check", fail_level="WARNING")
    check(True, "Django starts and its system checks pass")

    client = Client(HTTP_HOST="aegis.example.test", raise_request_exception=False)
    meta = client.get("/api/v1/meta")
    body = json.loads(meta.content)
    check(meta.status_code == 200, "GET /api/v1/meta is 200")
    check(meta["Content-Type"] == "application/json", "meta is application/json")
    check(
        body == {"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []},
        "meta body is version-only",
    )
    check(len(meta["X-Request-ID"]) == 32, "X-Request-ID is set")
    for path, status, code in (
        ("/api/v1/meta?format=json", 400, "unknown-parameter"),
        ("/api/v1/session", 404, "not-found"),
        ("/api/v1/jobs", 404, "not-found"),
    ):
        response = client.get(path)
        problem = json.loads(response.content)
        check(
            response.status_code == status
            and response["Content-Type"] == "application/problem+json"
            and problem["code"] == code
            and problem["request_id"] == response["X-Request-ID"],
            f"GET {path} is {status} {code} as problem+json",
        )
    loaded = sorted(m for m in sys.modules if m.split(".")[0] in GENERATOR_MODULES + TEST_MODULES)
    check(not loaded, f"no schema or test module imported ({loaded})")

    from harness.notices import FILE
    from harness.notices import main as notices_main

    check(notices_main(["--check"]) == 0, f"{FILE.name} matches the runtime licences")
    print("runtime-only smoke check passed")


if __name__ == "__main__":
    main()
