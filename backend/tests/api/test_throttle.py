# SPDX-License-Identifier: AGPL-3.0-only
"""Rate limit of the public meta operation: 429 ``rate-limited`` with ``Retry-After``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from aegis.api.views import ApiMetaThrottle
from tests.api.conftest import https_client
from tests.api.contract import problem_errors

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def three_per_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ApiMetaThrottle, "THROTTLE_RATES", {"api-meta": "3/min"})


@pytest.mark.usefixtures("three_per_minute")
def test_over_the_rate_is_a_429_problem_with_retry_after() -> None:
    client = https_client(HTTP_X_FORWARDED_FOR="192.0.2.1")
    assert [client.get("/api/v1/meta").status_code for _ in range(3)] == [200] * 3
    response = client.get("/api/v1/meta")
    assert response.status_code == 429
    assert response["Content-Type"] == "application/problem+json"
    body = json.loads(response.content)
    assert problem_errors(body) == []
    assert (body["code"], body["status"]) == ("rate-limited", 429)
    assert 1 <= int(response["Retry-After"]) <= 60
    assert body["request_id"] == response["X-Request-ID"]


@pytest.mark.usefixtures("three_per_minute")
def test_clients_are_limited_separately_by_the_proxy_reported_address() -> None:
    first = https_client(HTTP_X_FORWARDED_FOR="192.0.2.1")
    for _ in range(4):
        first.get("/api/v1/meta")
    assert first.get("/api/v1/meta").status_code == 429
    other = https_client(HTTP_X_FORWARDED_FOR="192.0.2.2")
    assert other.get("/api/v1/meta").status_code == 200


@pytest.mark.usefixtures("three_per_minute")
def test_only_the_address_added_by_the_proxy_counts() -> None:
    """NUM_PROXIES = 1: a client-supplied entry before the proxy's own does not create a
    new bucket (Caddy replaces untrusted X-Forwarded-For; this covers a proxy that appends)."""
    for spoofed in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
        https_client(HTTP_X_FORWARDED_FOR=f"{spoofed}, 192.0.2.3").get("/api/v1/meta")
    response = https_client(HTTP_X_FORWARDED_FOR="10.0.0.4, 192.0.2.3").get("/api/v1/meta")
    assert response.status_code == 429


def test_the_rate_is_configurable_and_defaults_to_60_per_minute() -> None:
    code = (
        "import os; os.environ['DJANGO_SETTINGS_MODULE'] = 'apidev.settings';"
        "from django.conf import settings;"
        "print(settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['api-meta'])"
    )
    env = {k: v for k, v in os.environ.items() if k != "AEGIS_API_META_RATE"}
    env["PYTHONPATH"] = f"{BACKEND / 'src'}{os.pathsep}{BACKEND}"
    run = [sys.executable, "-c", code]
    default = subprocess.run(run, env=env, capture_output=True, text=True, check=True)
    assert default.stdout.strip() == "60/min"
    env["AEGIS_API_META_RATE"] = "5/min"
    configured = subprocess.run(run, env=env, capture_output=True, text=True, check=True)
    assert configured.stdout.strip() == "5/min"
