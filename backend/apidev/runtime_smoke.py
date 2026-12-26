# SPDX-License-Identifier: AGPL-3.0-only
"""Runtime-only smoke check (F-028, COORD-20261217-PO-004).

Run from ``backend/`` in an environment synced without the development group, the same
closure that the app image installs (``uv export --no-dev``):

    UV_PROJECT_ENVIRONMENT=<new venv> uv sync --locked --no-dev
    UV_PROJECT_ENVIRONMENT=<new venv> uv run --locked --no-dev --no-sync \
        python -m apidev.runtime_smoke

It fails unless the installed distributions are exactly the locked runtime closure, no
schema generator, generator-only package or test tool is installed or imported, Django's
checks pass with the production settings and ``apidev.urls``, and gunicorn (the production
server) starts and answers the public meta, problem, throttling and health requests as the
locked contract and the WP-002 behaviour say. Standard library, Django and DRF only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from importlib.metadata import distributions
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
# The shipped source: backend/src in a checkout; in the app image, /app/src (already on
# PYTHONPATH). The deployment suite runs this check inside the built image (PO-006).
SRC = BACKEND / "src" if (BACKEND / "src" / "aegis").is_dir() else None
if SRC is not None and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))  # as pytest's pythonpath
HOST = "aegis.example.test"
META_RATE = 8  # per minute, set through AEGIS_API_META_RATE for this check
GENERATOR_MODULES = (
    "drf_spectacular",
    "uritemplate",
    "inflection",
    "jsonschema",
    "jsonschema_specifications",
    "referencing",
    "rpds",
    "attrs",
    "yaml",
)
TEST_MODULES = ("pytest", "pytest_django", "openapi_spec_validator", "openapi_schema_validator")
APIDEV_SCHEMA = "apidev.schema"
META = {"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []}


def check(condition: bool, message: str) -> None:
    print(("PASS " if condition else "FAIL ") + message, flush=True)
    if not condition:
        raise SystemExit(1)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def get(
    port: int, path: str, *, https: bool = True, client: str = "192.0.2.10", method: str = "GET"
) -> tuple[int, dict[str, str], bytes]:
    headers = {"Host": HOST, "X-Forwarded-For": client}
    if https:
        headers["X-Forwarded-Proto"] = "https"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers=headers, method=method
    )
    try:
        with OPENER.open(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def check_problem(port: int, path: str, status: int, code: str, method: str = "GET") -> None:
    got, headers, body = get(port, path, method=method)
    problem = json.loads(body)
    check(
        got == status
        and headers["Content-Type"] == "application/problem+json"
        and problem["code"] == code
        and problem["request_id"] == headers["X-Request-ID"],
        f"{method} {path} is {status} {code} as problem+json",
    )


def check_closure() -> None:
    import aegis
    from apidev.closure import RUNTIME, closure

    print(f"aegis source {Path(aegis.__file__).parent}")

    locked = closure()
    names = {d.metadata["Name"].lower().replace("_", "-") for d in distributions()}
    print(f"python {sys.version.split()[0]}")
    for name in sorted(names):
        print(f"installed {name}")
    check(set(locked) == RUNTIME, f"locked runtime closure is {sorted(RUNTIME)}")
    check(names == RUNTIME, "installed distributions are exactly the runtime closure")
    for module in GENERATOR_MODULES + TEST_MODULES:
        check(importlib.util.find_spec(module) is None, f"{module} is not installed")


def check_django() -> None:
    os.environ["DJANGO_SETTINGS_MODULE"] = "apidev.settings"
    import django
    from django.conf import settings
    from django.core.management import call_command

    django.setup()
    call_command("check", fail_level="WARNING")
    check(True, "Django starts with the production settings and apidev.urls; checks pass")
    check(settings.ROOT_URLCONF == "apidev.urls", "only the URL configuration differs")
    loaded = sorted(m for m in sys.modules if m.split(".")[0] in GENERATOR_MODULES + TEST_MODULES)
    check(not loaded and APIDEV_SCHEMA not in sys.modules, f"no schema module imported {loaded}")
    # Shipped but unregistered (PO-009): not loaded by settings or URLs, importable from the
    # runtime closure alone. The shell (COORD-20261219-PO-002) is registered by aegis.urls exactly
    # when AEGIS_FRONTEND_DIR is set: in the app image (/app/frontend), not in a checkout.
    from django.urls import get_resolver

    get_resolver().url_patterns  # noqa: B018 - load the URL configuration as a request would
    shell = ("aegis.web", "aegis.web.shell")
    frontend = getattr(settings, "AEGIS_FRONTEND_DIR", None)
    loaded_shell = set(shell) <= set(sys.modules)
    check(loaded_shell == bool(frontend), f"shell loaded={loaded_shell}, frontend dir {frontend}")
    # DEC-085: the identity session operations are protected, so the boundary is registered
    # with them; pagination (the job list) stays unregistered until jobs are activated.
    check("aegis.api.boundary" in sys.modules, "the protected-operation boundary is loaded")
    unregistered = ("aegis.api.pagination",)
    check(not set(unregistered) & set(sys.modules), f"{unregistered} are not loaded")
    for module in (*unregistered, *shell):
        importlib.import_module(module)
    loaded = sorted(m for m in sys.modules if m.split(".")[0] in GENERATOR_MODULES + TEST_MODULES)
    check(not loaded, f"{unregistered} import with the runtime closure only")


def check_gunicorn() -> None:
    port = free_port()
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "apidev.settings",
        "PYTHONPATH": os.pathsep.join(
            [str(SRC) if SRC else os.environ.get("PYTHONPATH", ""), str(BACKEND)]
        ),
        "AEGIS_API_META_RATE": f"{META_RATE}/min",
        # DEC-085: what aegisctl renders for an integrated installation; the product refuses to
        # start without a proxy mode (ADR-034 D7). Without peers identity reports unavailable.
        "AEGIS_PROXY_MODE": "integrated",
        "AEGIS_CLIENT_TRUST": "none",
    }
    # Fixed arguments and the current interpreter's gunicorn; no external input.
    log = tempfile.TemporaryFile(mode="w+")  # noqa: SIM115 - closed below
    server = subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            "-m",
            "gunicorn",
            "aegis.wsgi",
            "--config",  # as deploy/image/aegis-serve: no access log, JSON error log (F-064)
            "python:aegis.ops.gunicorn_conf",
            "--bind",
            f"127.0.0.1:{port}",
            "--workers",
            "1",
            "--no-control-socket",  # as deploy/image/aegis-serve (F-032)
        ],
        env=env,
        cwd=BACKEND,
        stderr=log,
    )
    try:
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        check(server.poll() is None, f"gunicorn serves aegis.wsgi on 127.0.0.1:{port}")
        exercise(port)
    finally:
        server.terminate()
        server.wait(timeout=30)
        log.seek(0)
        startup = log.read()
        log.close()
        print(startup, end="", flush=True)
    lines = [line for line in startup.splitlines() if line.strip()]
    errors = [
        line for line in lines if '"severity":"error"' in line or '"severity":"critical"' in line
    ]
    errors += [line for line in lines if "[ERROR]" in line or "[CRITICAL]" in line]
    check(not errors, f"gunicorn logged no error or critical line {errors}")
    plain = [line for line in lines if not (line.startswith("{") and line.endswith("}"))]
    check(not plain, f"every gunicorn and application log line is one JSON object (F-064) {plain}")
    check(
        any('"Booting worker with pid: ' in line for line in lines),
        "gunicorn start-up still reported (allowlisted template)",
    )


def exercise(port: int) -> None:
    status, headers, body = get(port, "/api/v1/meta")
    check(status == 200, "GET /api/v1/meta is 200")
    check(headers["Content-Type"] == "application/json", "meta is application/json")
    check(json.loads(body) == META, "meta body is version-only")
    check(len(headers["X-Request-ID"]) == 32, "X-Request-ID is set (32 hex characters)")
    check("Set-Cookie" not in headers, "meta sets no cookie")
    status, headers, _ = get(port, "/api/v1/meta", https=False)
    check(status == 301 and headers["Location"].startswith("https://"), "plain HTTP redirects")

    check_problem(port, "/api/v1/meta?format=json", 400, "unknown-parameter")
    # DEC-085: getCurrentSession is served (401 with the AEGIS-Session challenge); jobs are not.
    check_problem(port, "/api/v1/session", 401, "unauthenticated")
    check(
        get(port, "/api/v1/session")[1].get("WWW-Authenticate") == 'AEGIS-Session realm="aegis"',
        "the 401 carries the AEGIS-Session challenge",
    )
    for path in ("/api/v1/jobs", "/api/v1/schema", "/api/schema/"):
        check_problem(port, path, 404, "not-found")
    check_problem(port, "/api/v1/meta", 405, "method-not-allowed", method="POST")

    status, headers, body = get(port, "/livez", https=False)
    check(status == 200 and json.loads(body) == {"status": "alive"}, "/livez over plain HTTP: 200")
    # DEC-085: readiness adds the identity member; without proxy peers identity is unavailable.
    status, headers, body = get(port, "/readyz", https=False)
    ready = json.loads(body)
    check(
        status == 503
        and {k: ready[k] for k in ("status", "reasons")}
        == {"status": "not-ready", "reasons": ["no database configured"]}
        and ready["identity"]["state"] == "unavailable",
        f"/readyz over plain HTTP: 503, identity {ready.get('identity')}",
    )

    client = "198.51.100.7"  # a fresh client address: its own throttle bucket
    statuses = [get(port, "/api/v1/meta", client=client)[0] for _ in range(META_RATE)]
    check(statuses == [200] * META_RATE, f"{META_RATE} meta requests per minute are allowed")
    status, headers, body = get(port, "/api/v1/meta", client=client)
    problem = json.loads(body)
    check(
        status == 429
        and problem["code"] == "rate-limited"
        and int(headers["Retry-After"]) >= 1
        and problem["request_id"] == headers["X-Request-ID"],
        "the next is 429 rate-limited with Retry-After",
    )
    check(get(port, "/api/v1/meta", client="203.0.113.9")[0] == 200, "other clients unaffected")


def main() -> None:
    check_closure()
    check_django()
    check_gunicorn()
    from apidev.notices import FILE
    from apidev.notices import main as notices_main

    check(notices_main(["--check"]) == 0, f"{FILE.name} matches the runtime licences")
    print("runtime-only smoke check passed")


if __name__ == "__main__":
    main()
