# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261225-PO-004): the identity profile's settings
(``apidev.identity_settings``: the product settings, the identity apps, database sessions and
the test-only identity URL configuration) inside a disposable installation.

Two fixture-only additions, nothing else:

- The release manifest names the 19 migrations of that profile (AC-60), so that the product's
  release gate, ``migrate_locked`` and ``serve_check`` run unchanged against this release.
- The client-address attestation (ADR-034 D7, ``AEGIS_CLIENT_ADDRESS``) is derived from the
  installer's rendering: ``AEGIS_CLIENT_TRUST`` is what aegisctl gives Caddy (``none``, or
  ``relay`` only with validated ``AEGIS_RELAY_TRUSTED_CIDRS``) and the fixture bundle passes it
  to the app. Integrated mode with ``none`` attests ``peer``; relay mode with ``relay`` attests
  ``relay-trusted``; relay mode with ``none`` attests nothing, so identity is unavailable. The
  product installer renders no attestation for the app yet (no identity route is registered);
  rendering it is part of a later activation decision, not of this fixture. An explicit
  ``AEGIS_CLIENT_ADDRESS`` (test overlays only) is used as given, so that a wrong attestation
  can be shown to refuse start-up.
"""

import os
from pathlib import Path

from apidev.identity_settings import *  # noqa: F403
from apidev.identity_settings import AEGIS_PROXY_MODE

AEGIS_RELEASE_MANIFEST = Path(__file__).resolve().parent / "manifest.json"

_DERIVED = {("integrated", "none"): "peer", ("relay", "relay"): "relay-trusted"}
AEGIS_CLIENT_ADDRESS = os.environ.get("AEGIS_CLIENT_ADDRESS") or _DERIVED.get(
    (AEGIS_PROXY_MODE or "", os.environ.get("AEGIS_CLIENT_TRUST", ""))
)
