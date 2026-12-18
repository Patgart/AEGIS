# SPDX-License-Identifier: AGPL-3.0-only
"""Development and CI support for API v1 (COORD-20261217-PO-004). Not shipped in the image.

- ``apidev.settings``: the production settings (``aegis.settings``) with ``apidev.urls``.
- ``apidev.urls``: the production URL configuration plus ``aegis.api.urls`` (``getApiMeta``).
- ``apidev.schema_settings`` and ``apidev.schema``: OpenAPI generation (dev group only).
- ``apidev.runtime_smoke``: the runtime-only check (no dev group installed, F-028).
- ``apidev.closure`` and ``apidev.notices``: locked closures, licences and notices.
"""
