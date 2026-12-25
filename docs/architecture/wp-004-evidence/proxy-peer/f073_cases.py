# SPDX-License-Identifier: AGPL-3.0-only
"""F-073 cases (COORD-20261222-PO-024/025) against an ``identity/edge.py``.

Usage (repository root, standard library only, Python 3.10+):

    python3 -I -B docs/architecture/wp-004-evidence/proxy-peer/f073_cases.py
    python3 -I -B docs/architecture/wp-004-evidence/proxy-peer/f073_cases.py --edge OLD --legacy

Every case states the outcome the corrected module must give (``refused`` or ``accepted``).
With ``--legacy`` the expectation is the outcome observed for the DEV-068 module (``6b671ed``),
so the run demonstrates the old false acceptances. Exit 0 when every case is as expected.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_EDGE = HERE.parents[3] / "backend" / "identity" / "edge.py"
GOOD = ["{http.vars.client_ip}"]
FORGED = ["{http.request.header.X-Aegis-Client-Ip}"]

# (name, peers, subnets, new outcome, outcome of the DEV-068 module)
SETTINGS = [
    ("S1 planned peer (network + 2)", "172.31.0.2", "172.31.0.0/24", "accepted", "accepted"),
    (
        "S2 dual stack, planned peers",
        "172.31.0.2 fd00:ae1::2",
        "172.31.0.0/24 fd00:ae1::/64",
        "accepted",
        "accepted",
    ),
    ("S3 gateway as IPv4 peer", "172.31.0.1", "172.31.0.0/24", "refused", "accepted"),
    ("S4 pool address as IPv4 peer", "172.31.0.200", "172.31.0.0/24", "refused", "accepted"),
    ("S5 first pool address", "172.31.0.128", "172.31.0.0/24", "refused", "accepted"),
    ("S6 unplanned host below the pool", "172.31.0.3", "172.31.0.0/24", "refused", "accepted"),
    (
        "S7 IPv6 gateway",
        "172.31.0.2 fd00:ae1::1",
        "172.31.0.0/24 fd00:ae1::/64",
        "refused",
        "accepted",
    ),
    (
        "S8 IPv6 pool address",
        "172.31.0.2 fd00:ae1::8000:0:0:1",
        "172.31.0.0/24 fd00:ae1::/64",
        "refused",
        "accepted",
    ),
    ("S9 loopback subnet", "127.0.0.2", "127.0.0.0/24", "refused", "accepted"),
    ("S10 link-local subnet", "169.254.9.2", "169.254.9.0/24", "refused", "accepted"),
    ("S11 documentation subnet", "192.0.2.2", "192.0.2.0/24", "refused", "accepted"),
    ("S12 benchmarking subnet", "198.18.0.2", "198.18.0.0/24", "refused", "accepted"),
    (
        "S13 IPv6 documentation subnet",
        "172.31.0.2 2001:db8::2",
        "172.31.0.0/24 2001:db8::/64",
        "refused",
        "accepted",
    ),
    (
        "S14 IPv6 link-local subnet",
        "172.31.0.2 fe80::2",
        "172.31.0.0/24 fe80::/64",
        "refused",
        "accepted",
    ),
    (
        "S15 shared address space (not private for is_private)",
        "100.64.0.2",
        "100.64.0.0/24",
        "refused",
        "refused",
    ),
    ("S16 public subnet", "8.8.8.2", "8.8.8.0/24", "refused", "refused"),
]
# (name, subnets, new outcome, DEV-068 outcome)
PLANS = [
    ("P1 RFC 1918 and fd00::/8", ["172.30.42.0/24", "fd00:a:e:42::/64"], "accepted", "accepted"),
    ("P2 loopback plan", ["127.0.0.0/24"], "refused", "accepted"),
    ("P3 documentation plan", ["192.0.2.0/24"], "refused", "accepted"),
    ("P4 link-local plan", ["169.254.42.0/24"], "refused", "accepted"),
    ("P5 IPv6 documentation plan", ["172.30.42.0/24", "2001:db8:42::/64"], "refused", "accepted"),
]


def proxy(request: dict[str, Any]) -> dict[str, Any]:
    return {
        "handler": "reverse_proxy",
        "upstreams": [{"dial": "app:8000"}],
        "headers": {"request": request},
    }


def adapted(request: dict[str, Any]) -> dict[str, Any]:
    route = {"handle": [proxy(request)]}
    return {"apps": {"http": {"servers": {"srv0": {"listen": [":443"], "routes": [route]}}}}}


# (name, request header ops, new outcome, DEV-068 outcome)
GUARD = [
    ("G1 one canonical set", {"set": {"X-Aegis-Client-Ip": GOOD}}, "accepted", "accepted"),
    ("G2 one lower-case set", {"set": {"x-aegis-client-ip": GOOD}}, "accepted", "accepted"),
    (
        "G3 two spellings, canonical value last",
        {"set": {"x-aegis-client-ip": FORGED, "X-Aegis-Client-Ip": GOOD}},
        "refused",
        "accepted",
    ),
    (
        "G4 two spellings, canonical value first",
        {"set": {"X-Aegis-Client-Ip": GOOD, "x-aegis-client-ip": FORGED}},
        "refused",
        "refused",
    ),
    (
        "G5 two spellings, both canonical values",
        {"set": {"X-Aegis-Client-Ip": GOOD, "X-AEGIS-CLIENT-IP": GOOD}},
        "refused",
        "accepted",
    ),
    ("G6 padded header name", {"set": {"X-Aegis-Client-Ip ": GOOD}}, "refused", "refused"),
    (
        "G7 set plus delete in another case",
        {"set": {"X-Aegis-Client-Ip": GOOD}, "delete": ["X-AEGIS-CLIENT-IP"]},
        "refused",
        "refused",
    ),
]


def load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("edge_under_test", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["edge_under_test"] = module
    spec.loader.exec_module(module)
    return module


def outcome(fn: Any) -> str:
    try:
        result = fn()
    except ValueError:
        return "refused"
    return "refused" if result else "accepted"


def validate_call(edge: ModuleType, peers: str, subnets: str) -> Callable[[], Any]:
    return lambda: edge.validate(edge.parse_peers(peers), edge.parse_subnets(subnets))


def plan_call(edge: ModuleType, subnets: list[str]) -> Callable[[], Any]:
    return lambda: edge.plan(subnets) and None


def guard_call(edge: ModuleType, config: dict[str, Any]) -> Callable[[], Any]:
    return lambda: edge.check_adapted(config, mode="integrated", upstreams=["app:8000"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--edge", default=str(DEFAULT_EDGE))
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    edge = load(Path(args.edge))
    results = []
    for name, peers, subnets, new, old in SETTINGS:
        got = outcome(validate_call(edge, peers, subnets))
        results.append((name, got, old if args.legacy else new))
    for name, plan_subnets, new, old in PLANS:
        got = outcome(plan_call(edge, plan_subnets))
        results.append((name, got, old if args.legacy else new))
    for name, request, new, old in GUARD:
        got = outcome(guard_call(edge, adapted(copy.deepcopy(request))))
        results.append((name, got, old if args.legacy else new))
    failed = 0
    label = "DEV-068 expectation" if args.legacy else "expected"
    for name, got, want in results:
        ok = got == want
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: {got} ({label} {want})")
    print(f"F-073 cases: {len(results) - failed}/{len(results)} as expected")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
