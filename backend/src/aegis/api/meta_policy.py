# SPDX-License-Identifier: AGPL-3.0-only
"""Metadata rate-limit policy by proxy mode (ADR-014 option C, COORD-20261217-PO-007).

Applied by ``aegis.settings`` (``AEGIS_API_META_APP_LIMITER``) since the development candidate
integration (COORD-20261219-PO-002); the deployment bundle passes the installation's proxy
mode to the app.

- ``integrated`` (the AEGIS Caddy proxy is the public endpoint): the app keeps its best-effort
  per-worker ``getApiMeta`` limiter (``REST_FRAMEWORK`` rate ``api-meta``, default 60/min).
- ``relay`` (an authenticated operator proxy is the public endpoint): no app-side meta limiter;
  any public request limits belong to the operator's proxy.
- Absent: ``integrated``, so the limiter stays on.
- Any other value, including an empty one: refuses to start. An invalid setting never
  switches the limiter off silently.

The setting name and values are those ``aegisctl`` already validates for the proxy.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

from django.core.exceptions import ImproperlyConfigured

PROXY_MODE_ENV = "AEGIS_PROXY_MODE"
APP_LIMITER_SETTING = "AEGIS_API_META_APP_LIMITER"
PROXY_MODES = ("integrated", "relay")


class MetaLimitPolicy(NamedTuple):
    proxy_mode: str
    app_limiter: bool


def meta_limit_policy(environ: Mapping[str, str]) -> MetaLimitPolicy:
    """The policy for the proxy mode in ``environ``; raises on an invalid mode."""
    mode = environ.get(PROXY_MODE_ENV)
    if mode is None:
        return MetaLimitPolicy("integrated", True)
    if mode == "integrated":
        return MetaLimitPolicy(mode, True)
    if mode == "relay":
        return MetaLimitPolicy(mode, False)
    # The value is not echoed: configuration text is not logged.
    raise ImproperlyConfigured(f"{PROXY_MODE_ENV} must be 'integrated' or 'relay'")


def app_limiter_enabled(value: object) -> bool:
    """Only an explicit ``False`` turns the app-side limiter off; anything else keeps it."""
    return value is not False
