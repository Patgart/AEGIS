# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261217-PO-006, PO-011): ``apidev.settings`` (the production settings
with the development API URL configuration) plus one diagnostic route. Mounted into a disposable
deployment by the suite's test-only Compose overlay; never part of a release.

PO-011 packaged preview, when ``AEGIS_PREVIEW_SHELL=1``: the frontend bundle that the disposable
candidate image carries at ``/app/frontend`` is served same-origin, and the metadata limiter
follows ``AEGIS_PROXY_MODE`` (ADR-014 option C, ``aegis.api.meta_policy``). Without it, the
API-only preview of PO-006 is unchanged: the limiter is on whatever the mode."""

import os

from aegis.api.meta_policy import APP_LIMITER_SETTING, meta_limit_policy
from apidev.settings import *  # noqa: F403

ROOT_URLCONF = "api_preview_urls"

if os.environ.get("AEGIS_PREVIEW_SHELL") == "1":
    AEGIS_FRONTEND_DIR = "/app/frontend"
    globals()[APP_LIMITER_SETTING] = meta_limit_policy(os.environ).app_limiter
