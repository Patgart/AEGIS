# SPDX-License-Identifier: AGPL-3.0-only
"""Writes a synthetic CA and a leaf for svc.test whose OCSP URL names the fixture responder."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "client"))
import fixtures

out = Path(sys.argv[1])
_, key, cert = fixtures.make_ca(out, "fixture-ca")
fixtures.make_leaf(
    out, ["svc.test"], key, cert, ocsp_url="http://ocsp.test:8080/ocsp", stem="leaf"
)
