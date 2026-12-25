# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261217-PO-006): ``apidev.settings`` (the production settings with
the development API URL configuration) plus one diagnostic route. Mounted into a disposable
deployment by the suite's test-only Compose overlay; never part of a release.

Since the development candidate (COORD-20261219-PO-002) the product settings themselves set the
frontend directory (image ``AEGIS_FRONTEND_DIR``) and the metadata limiter policy
(``AEGIS_PROXY_MODE``); this fixture only swaps the URL configuration."""

from apidev.settings import *  # noqa: F403

ROOT_URLCONF = "api_preview_urls"
