#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST FIXTURE ONLY (COORD-20261225-PO-004): check that a scratch copy of the product bundle is
usable as the bundle of the identity fixture releases (``fidentity`` and its variants).

Until DEC-085 this script added the installer-rendered client trust, the relay ranges and the
read-only key ring mount to the app service. Since DEC-085 the product bundle carries exactly
these (with the administrative source policy), so the fixture bundle is the product bundle
unchanged; the script only verifies that each line is present exactly once in the app service (the proxy service
receives the same client trust and relay ranges).

Usage: patch-bundle.py <bundle-dir>
"""

import re
import sys
from pathlib import Path

REQUIRED = (
    "      AEGIS_PROXY_EDGE_SUBNETS: ${AEGIS_PROXY_EDGE_SUBNETS:?set by aegisctl}\n",
    "      AEGIS_CLIENT_TRUST: ${AEGIS_CLIENT_TRUST:?set by aegisctl}\n",
    "      AEGIS_RELAY_TRUSTED_CIDRS: ${AEGIS_RELAY_TRUSTED_CIDRS:-}\n",
    "      AEGIS_IDENTITY_KEYRING_DIR: /run/aegis-identity-keyring\n",
    "      - ${AEGIS_HOME:?set by aegisctl}/identity/store/keyring:/run/aegis-identity-keyring:ro\n",
)


def main() -> int:
    path = Path(sys.argv[1]) / "compose.yaml"
    text = path.read_text("utf-8")
    app = re.search(r"(?ms)^  app:\n(.*?)(?=^  \S|^\S|\Z)", text)
    for line in REQUIRED:
        if app is None or app.group(1).count(line) != 1:
            print(f"product bundle lacks the identity line in the app service: {line.strip()}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
