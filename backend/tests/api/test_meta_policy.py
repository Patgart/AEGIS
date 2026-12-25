# SPDX-License-Identifier: AGPL-3.0-only
"""ADR-014 option C (COORD-20261217-PO-007): the app-side metadata limiter by proxy mode.
Missing or invalid configuration never switches the integrated limiter off."""

from __future__ import annotations

from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured

from aegis.api.meta_policy import (
    APP_LIMITER_SETTING,
    MetaLimitPolicy,
    app_limiter_enabled,
    meta_limit_policy,
)
from aegis.api.views import ApiMetaThrottle
from tests.api.conftest import https_client


def test_absent_mode_is_integrated_with_the_limiter() -> None:
    assert meta_limit_policy({}) == MetaLimitPolicy("integrated", True)


def test_integrated_keeps_and_relay_omits_the_app_limiter() -> None:
    assert meta_limit_policy({"AEGIS_PROXY_MODE": "integrated"}) == ("integrated", True)
    assert meta_limit_policy({"AEGIS_PROXY_MODE": "relay"}) == ("relay", False)


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "Relay",
        "RELAY",
        " relay",
        "relay ",
        "relay\n",
        "off",
        "none",
        "false",
        "0",
        "integrated,relay",
        "relay;integrated",
        "trusted",
    ],
)
def test_an_invalid_mode_refuses_to_start(value: str) -> None:
    with pytest.raises(ImproperlyConfigured) as raised:
        meta_limit_policy({"AEGIS_PROXY_MODE": value})
    message = str(raised.value)
    assert message == "AEGIS_PROXY_MODE must be 'integrated' or 'relay'"


@pytest.mark.parametrize("value", [True, None, 0, "", "false", "False", "relay", [], object()])
def test_only_an_explicit_false_disables_the_limiter(value: object) -> None:
    assert app_limiter_enabled(value) is True
    assert app_limiter_enabled(False) is False


@pytest.fixture
def three_per_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ApiMetaThrottle, "THROTTLE_RATES", {"api-meta": "3/min"})


def statuses(n: int) -> list[int]:
    client = https_client(HTTP_X_FORWARDED_FOR="192.0.2.9")
    return [client.get("/api/v1/meta").status_code for _ in range(n)]


@pytest.mark.usefixtures("three_per_minute")
def test_the_default_settings_keep_the_limiter(settings: Any) -> None:
    assert getattr(settings, APP_LIMITER_SETTING) is True  # AEGIS_PROXY_MODE unset in tests
    assert statuses(5) == [200, 200, 200, 429, 429]


@pytest.mark.usefixtures("three_per_minute")
@pytest.mark.parametrize("value", [True, None, "false", 0])
def test_any_setting_but_false_keeps_the_limiter(settings: Any, value: object) -> None:
    setattr(settings, APP_LIMITER_SETTING, value)
    assert statuses(5) == [200, 200, 200, 429, 429]


@pytest.mark.usefixtures("three_per_minute")
def test_relay_policy_has_no_app_side_meta_limit(settings: Any) -> None:
    policy = meta_limit_policy({"AEGIS_PROXY_MODE": "relay"})
    setattr(settings, APP_LIMITER_SETTING, policy.app_limiter)
    assert statuses(20) == [200] * 20
