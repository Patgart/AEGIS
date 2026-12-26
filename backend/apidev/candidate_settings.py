# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-083 (WP-004 isolated full-build candidate): settings of the disposable candidate profile.

``apidev.identity_settings`` (the product settings, the identity apps of ADR-034 D2, the
digest-keyed session store of DEC-075 and the internal identity URL configuration, which
includes the unchanged product routes and the shell) plus what an installation provides:

- the release manifest of the identity chain (``candidate_release_manifest.json``: the 20
  migrations through ``identity.0005``), so that the product release gate, ``migrate_locked``
  and ``serve_check`` run unchanged against the candidate;
- the client-address attestation (ADR-034 D7) derived from the installer's rendering by
  ``apidev.attestation`` (DEC-074 D-5); inconsistent inputs or an override refuse start-up;
- the administrative source policy (D8) as aegisctl validated and rendered it
  (``aegisctl identity source-policy``); an empty rendering means no policy.

Never the product profile: the product image's settings (``aegis.settings``) are unchanged and
nothing here is reachable from them. Built into the candidate image only by
``deploy/candidate/build-candidate.sh``.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from apidev import attestation
from apidev.identity_settings import *  # noqa: F403
from apidev.identity_settings import AEGIS_PROXY_MODE

AEGIS_RELEASE_MANIFEST = Path(__file__).resolve().with_name("candidate_release_manifest.json")

try:
    AEGIS_CLIENT_ADDRESS = attestation.derive(
        AEGIS_PROXY_MODE,
        os.environ.get("AEGIS_CLIENT_TRUST"),
        os.environ.get("AEGIS_RELAY_TRUSTED_CIDRS"),
        os.environ.get("AEGIS_CLIENT_ADDRESS"),
    )
except attestation.AttestationError as exc:
    raise ImproperlyConfigured(str(exc)) from None

AEGIS_ADMIN_SOURCE_CIDRS = os.environ.get("AEGIS_ADMIN_SOURCE_CIDRS") or None
