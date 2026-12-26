#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-083: aegisctl's source policy rule (``parse_admin_source_cidrs``, used by
``aegisctl init --admin-source-cidrs`` and ``aegisctl identity source-policy --set``) agrees with
the app's rule (``identity.boundary.validate_admin_cidrs``, which refuses start-up) on every case:
the installer never writes a value the app refuses, and refuses nothing the app accepts. Both
render the same networks in the same order. Offline; needs Django importable (the backend
environment). Usage: identity-source-policy-test.py (exit 0 when every case agrees)."""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from identity.boundary import BoundaryConfigurationError, validate_admin_cidrs  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("aegisctl", str(HERE.parent / "bundle" / "aegisctl"))
_spec = importlib.util.spec_from_loader("aegisctl", _loader)
if _spec is None:
    sys.exit("cannot load aegisctl")
aegisctl = importlib.util.module_from_spec(_spec)
_loader.exec_module(aegisctl)

CASES = [
    # accepted
    "192.0.2.1/32",
    "10.0.0.0/8",
    "10.0.0.0/8, 192.168.0.0/16",
    "10.0.0.0/8 192.168.0.0/16",
    "  2001:db8::/32  ",
    "::1/128",
    "fd00:ae97:1:3::/64,10.174.127.0/24",
    "192.0.2.1",
    "2001:db8::1",
    " ".join(f"10.{i}.0.0/16" for i in range(64)),
    # refused
    "",
    "   ",
    ",",
    "0.0.0.0/0",
    "::/0",
    "10.0.0.0/8 0.0.0.0/0",
    "10.0.0.1/8",
    "2001:db8::1/32",
    "nonsense",
    "10.0.0.0/8 nonsense",
    "10.0.0.0/33",
    "fe80::1%eth0/128",
    "\uff11\uff10.0.0.0/8",  # fullwidth digits
    "10.0.0.0/8;192.168.0.0/16",
    " ".join(f"10.{i}.0.0/16" for i in range(65)),
]


def app(text: str) -> tuple[bool, list[str] | str]:
    try:
        nets = validate_admin_cidrs(text)
    except BoundaryConfigurationError as exc:
        return False, str(exc)
    return True, [str(n) for n in nets or ()]


def installer(text: str) -> tuple[bool, list[str] | str]:
    try:
        return True, aegisctl.parse_admin_source_cidrs(text)
    except aegisctl.Refused as exc:
        return False, str(exc)


def main() -> int:
    failures = 0
    accepted = refused = 0
    for text in CASES:
        a, i = app(text), installer(text)
        same = a[0] == i[0] and (not a[0] or a[1] == i[1])
        label = text if len(text) <= 48 else text[:45] + "..."
        verdicts = f"app {'accepts' if a[0] else 'refuses'}, installer {'accepts' if i[0] else 'refuses'}"
        print(f"{'ok' if same else 'DIFFERENT'}: {label!r}: {verdicts}")
        if not a[0] and not i[0]:
            print(f"    app: {a[1]}\n    installer: {i[1]}")
        failures += not same
        accepted += a[0] and same
        refused += (not a[0]) and same
    print(f"{len(CASES)} cases: {accepted} accepted by both, {refused} refused by both, {failures} different")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
