# SPDX-License-Identifier: AGPL-3.0-only
"""Writes a synthetic CA, a leaf for svc.test whose OCSP URL names the fixture responder, and
a leaf for the N-10 sink (sink.test)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "client"))
import fixtures

out = Path(sys.argv[1])
_, key, cert = fixtures.make_ca(out, "fixture-ca")
fixtures.make_leaf(
    out, ["svc.test"], key, cert, ocsp_url="http://ocsp.test:8080/ocsp", stem="leaf"
)
# F-068: the isolated sink of N-10, served with a certificate from the same synthetic CA (no
# OCSP URL), so that every check verifies against a trusted CA file.
fixtures.make_leaf(out, ["sink.test"], key, cert, stem="sink")
# A CA that signed nothing here: the verification control (a check against it must fail).
fixtures.make_ca(out, "unrelated-ca")
