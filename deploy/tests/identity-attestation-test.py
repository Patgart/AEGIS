#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-074 D-5 (COORD-20261225-PO-006 item 3): the fixture's installer-to-attestation derivation,
offline. Every combination aegisctl renders gives its attestation; missing, mismatched and
untrusted combinations are refused, and an explicit AEGIS_CLIENT_ADDRESS can only repeat the
derived value. Usage: identity-attestation-test.py (exit 0 when every case passes)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from apidev.attestation import AttestationError, derive  # DEC-083: the fixture re-exports this

R = "10.174.121.0/24"
OK = [
    # (mode, trust, ranges, explicit) -> attestation
    (("integrated", "none", "", None), "peer"),
    (("integrated", "none", None, "peer"), "peer"),
    (("relay", "relay", R, None), "relay-trusted"),
    (("relay", "relay", f"{R} 192.0.2.0/24", "relay-trusted"), "relay-trusted"),
    (("relay", "none", "", None), None),  # unattested relay: identity unavailable
    # not rendered for this container (build, migrate job): no attestation, identity fails closed
    ((None, None, None, None), None),
    (("integrated", None, None, None), None),
    (("relay", "", "", None), None),
]
REFUSED = [
    # missing proxy mode with a rendered trust, or an override without a rendered trust
    (None, "none", "", None),
    (None, "relay", R, None),
    ("integrated", None, None, "peer"),
    ("relay", None, R, "relay-trusted"),
    # mismatched mode and trust
    ("integrated", "relay", R, None),
    ("relay", "peer", "", None),
    ("integrated", "relay-trusted", "", None),
    # untrusted or inconsistent ranges
    ("relay", "relay", "", None),
    ("relay", "relay", "   ", None),
    ("relay", "none", R, None),
    ("integrated", "none", R, None),
    # an override cannot establish or change trust
    ("relay", "none", "", "relay-trusted"),
    ("relay", "none", "", "peer"),
    ("integrated", "none", "", "relay-trusted"),
    ("relay", "relay", R, "peer"),
    ("integrated", "none", "", "forwarded"),
    ("unknown", "none", "", None),
]


def main() -> int:
    failures = 0
    for args, want in OK:
        try:
            got = derive(*args)
            good = got == want
        except AttestationError as exc:
            got, good = f"refused: {exc}", False
        print(f"{'PASS' if good else 'FAIL'} {args} -> {got}")
        failures += not good
    for args in REFUSED:
        try:
            got = derive(*args)
            print(f"FAIL {args} -> {got} (expected a refusal)")
            failures += 1
        except AttestationError as exc:
            print(f"PASS {args} -> refused: {exc}")
    print(f"{len(OK) + len(REFUSED) - failures}/{len(OK) + len(REFUSED)} attestation cases passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
