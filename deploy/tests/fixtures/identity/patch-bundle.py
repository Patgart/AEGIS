#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261225-PO-004): turn a scratch copy of the product bundle into the
bundle of the identity integration release ``fidentity``. The product bundle is not changed.

Only the app service changes, and only by values the installer already renders or test files:

- ``AEGIS_CLIENT_TRUST`` and ``AEGIS_RELAY_TRUSTED_CIDRS``: the same validated values aegisctl
  gives Caddy (``none``/``relay`` and the relay ranges), so the fixture settings can derive the
  client-address attestation (ADR-034 D7) without a second configuration source;
- ``AEGIS_IDENTITY_KEYRING_DIR`` and a read-only bind of the installer-managed live key ring
  ``<home>/identity/store/keyring`` (DEC-082 item 1; created by ``aegisctl identity init``,
  aegisctl's ``RING_MOUNT``), the only identity custody material an app container sees. Test
  installations only: every key is a throwaway key of the suite.

Every edit must match exactly once; anything else refuses the build.
Usage: patch-bundle.py <bundle-dir>
"""

import sys
from pathlib import Path

ENV_ANCHOR = "      AEGIS_PROXY_EDGE_SUBNETS: ${AEGIS_PROXY_EDGE_SUBNETS:?set by aegisctl}\n"
ENV_ADD = (
    "      # TEST FIXTURE ONLY (PO-004): installer-rendered trust and the installer-managed key ring.\n"
    "      AEGIS_CLIENT_TRUST: ${AEGIS_CLIENT_TRUST:?set by aegisctl}\n"
    "      AEGIS_RELAY_TRUSTED_CIDRS: ${AEGIS_RELAY_TRUSTED_CIDRS:-}\n"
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
