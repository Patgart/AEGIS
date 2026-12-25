# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261225-PO-004): the identity profile's settings
(``apidev.identity_settings``: the product settings, the identity apps, digest-keyed sessions and
the test-only identity URL configuration) inside a disposable installation.

Two fixture-only additions, nothing else:

- The release manifest names the 20 migrations of that profile (AC-60), so that the product's
  release gate, ``migrate_locked`` and ``serve_check`` run unchanged against this release.
- The client-address attestation (ADR-034 D7, ``AEGIS_CLIENT_ADDRESS``) is derived from the
  installer's rendering by ``attestation.derive`` (DEC-074 D-5): integrated mode with ``none``
  attests ``peer``; relay mode with ``relay`` and validated ranges attests ``relay-trusted``;
  relay mode with ``none`` attests nothing, so identity is unavailable; any other combination,
  and an explicit ``AEGIS_CLIENT_ADDRESS`` that differs from the derived value, refuses
  start-up. The product installer renders no attestation for the app yet; rendering it is part
  of a later activation decision, not of this fixture.

PO-008 (DEC-075): the profile's sessions use identity's digest-keyed store
(``identity.sessionstore``, migration ``identity.0005_digest_session_store``; ADR-034 D5), which
replaces the PO-006 proof app. No raw-key fallback exists in this fixture.

PO-010 (DEC-076) release variants, selected only by the image (``AEGIS_IDENTITY_VARIANT``, a build
argument of this fixture): ``fidnext`` adds one expand-safe migration (an ordinary update that
keeps sessions); ``fidbroken`` adds that and a non-atomic migration that commits a change and
then fails, so that an identity-bearing update ends in RESTORE_REQUIRED.
"""

import os
from pathlib import Path

from apidev.identity_settings import *  # noqa: F403
from apidev.identity_settings import AEGIS_PROXY_MODE
from apidev.identity_settings import INSTALLED_APPS as _IDENTITY_APPS
from django.core.exceptions import ImproperlyConfigured

from aegis_identity_fixture import attestation

_VARIANT = os.environ.get("AEGIS_IDENTITY_VARIANT", "")
_VARIANT_APPS = {"": [], "fidnext": ["fx_idnext"], "fidbroken": ["fx_idnext", "fx_idbreak"]}
INSTALLED_APPS = [*_IDENTITY_APPS, *(f"aegis_identity_fixture.{a}" for a in _VARIANT_APPS[_VARIANT])]
_HERE = Path(__file__).resolve().parent
AEGIS_RELEASE_MANIFEST = _HERE / "manifests" / f"{_VARIANT}.json" if _VARIANT else _HERE / "manifest.json"

try:
    AEGIS_CLIENT_ADDRESS = attestation.derive(
        AEGIS_PROXY_MODE,
        os.environ.get("AEGIS_CLIENT_TRUST"),
        os.environ.get("AEGIS_RELAY_TRUSTED_CIDRS"),
        os.environ.get("AEGIS_CLIENT_ADDRESS"),
    )
except attestation.AttestationError as exc:
    raise ImproperlyConfigured(str(exc)) from None
