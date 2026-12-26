#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-083 (WP-004 isolated full-build candidate): turn a scratch copy of the product bundle into
the candidate's bundle. The product bundle (deploy/bundle) is not changed.

Only the app service changes, and only by values aegisctl validates and renders:

- ``AEGIS_CLIENT_TRUST`` and ``AEGIS_RELAY_TRUSTED_CIDRS``: the values aegisctl gives Caddy, from
  which ``apidev.attestation`` derives the client-address attestation (ADR-034 D7);
- ``AEGIS_ADMIN_SOURCE_CIDRS``: the administrative source policy (D8), validated by aegisctl
  (``init --admin-source-cidrs``, ``identity source-policy``); empty means none;
- ``AEGIS_IDENTITY_KEYRING_DIR`` and the read-only bind of the installer-managed live key ring
  ``<home>/identity/store/keyring`` (DEC-082 item 1, aegisctl's ``RING_MOUNT``), the only
  identity custody material an app container sees; aegisctl refuses any other identity mount.

Every edit must match exactly once; anything else refuses the build.
Usage: patch-bundle.py <bundle-dir>
"""

import sys
from pathlib import Path

ENV_ANCHOR = "      AEGIS_PROXY_EDGE_SUBNETS: ${AEGIS_PROXY_EDGE_SUBNETS:?set by aegisctl}\n"
ENV_ADD = (
    "      # DEC-083 candidate: installer-rendered trust and source policy, the installer-managed key ring.\n"
    "      AEGIS_CLIENT_TRUST: ${AEGIS_CLIENT_TRUST:?set by aegisctl}\n"
    "      AEGIS_RELAY_TRUSTED_CIDRS: ${AEGIS_RELAY_TRUSTED_CIDRS:-}\n"
    "      AEGIS_ADMIN_SOURCE_CIDRS: ${AEGIS_ADMIN_SOURCE_CIDRS:-}\n"
    "      AEGIS_IDENTITY_KEYRING_DIR: /run/aegis-identity-keyring\n"
)
VOL_ANCHOR = "    tmpfs: [/tmp]\n"
VOL_ADD = "    volumes:\n      - ${AEGIS_HOME:?set by aegisctl}/identity/store/keyring:/run/aegis-identity-keyring:ro\n"


def main() -> int:
    path = Path(sys.argv[1]) / "compose.yaml"
    text = path.read_text("utf-8")
    for anchor in (ENV_ANCHOR, VOL_ANCHOR):
        if text.count(anchor) != 1:
            print(f"anchor not unique in {path}: {anchor.strip()}", file=sys.stderr)
            return 1
    text = text.replace(ENV_ANCHOR, ENV_ANCHOR + ENV_ADD).replace(VOL_ANCHOR, VOL_ANCHOR + VOL_ADD)
    path.write_text(text, "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
