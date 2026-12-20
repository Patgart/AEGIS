# SPDX-License-Identifier: AGPL-3.0-only
"""TEST (COORD-20261220-PO-005, F-042): synthetic burst summaries for throttle-contrast.py.

python3 -I throttle-contrast-test.py
Each case builds two api-preview-client.py burst summaries and checks the verdict. The negative
controls (sources keyed separately, throttling absent, outside the window, not exhausted, the
F-042 two-worker observation judged as a one-worker proof) must FAIL. Standard library only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("contrast", os.path.join(HERE, "throttle-contrast.py"))
if spec is None or spec.loader is None:
    raise SystemExit("cannot load throttle-contrast.py")
contrast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contrast)


def burst(order: str, start: float, end: float, checks: str = "PASS", retry: list[str] | None = None) -> dict[str, Any]:
    limited = order.count("x")
    return {
        "mode": "burst",
        "requests": len(order),
        "allowed": order.count("."),
        "limited": limited,
        "statuses_in_order": order,
        "retry_after_values": (["60"] if limited else []) if retry is None else retry,
        "checks": checks,
        "started": start,
        "finished": end,
    }


def run(first: dict[str, Any], second: dict[str, Any], *args: str) -> int:
    with tempfile.TemporaryDirectory() as d:
        a, b = os.path.join(d, "a.json"), os.path.join(d, "b.json")
        for path, data in ((a, first), (b, second)):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        return contrast.main([a, b, "--limit", "5", *args])


ONE = ("--workers", "1")
TWO = ("--workers", "2")
FULL = "." * 5 + "x" * 35
CASES: list[tuple[str, dict[str, Any], dict[str, Any], tuple[str, ...], int]] = [
    ("one worker, shared identity", burst(FULL, 100.0, 101.0), burst("x" * 6, 101.1, 101.4), ONE, 0),
    (
        "negative control: second source keyed separately",
        burst(FULL, 100.0, 101.0),
        burst("....." + "x" * 7, 101.1, 101.6),
        ONE,
        1,
    ),
    (
        "negative control: one request of the second source allowed",
        burst(FULL, 100.0, 101.0),
        burst(".xxxxx", 101.1, 101.4),
        ONE,
        1,
    ),
    ("negative control: throttling absent", burst("." * 40, 100.0, 101.0), burst("." * 6, 101.1, 101.4), ONE, 1),
    ("negative control: absent, aggregate", burst("." * 40, 100.0, 101.0), burst("." * 6, 101.1, 101.4), TWO, 1),
    (
        "not exhausted (a 200 after a 429)",
        burst("....x." + "x" * 34, 100.0, 101.0),
        burst("x" * 6, 101.1, 101.4),
        ONE,
        1,
    ),
    ("first burst no larger than the limit", burst(".....", 100.0, 100.5), burst("x" * 6, 100.6, 100.9), ONE, 1),
    ("outside the window (inconclusive)", burst(FULL, 100.0, 101.0), burst("x" * 6, 157.0, 157.5), ONE, 1),
    ("second burst before the first ended", burst(FULL, 100.0, 101.0), burst("x" * 6, 100.5, 101.4), ONE, 1),
    (
        "client check failed",
        burst(FULL, 100.0, 101.0),
        burst("x" * 6, 101.1, 101.4, checks="FAIL missing X-Request-ID"),
        ONE,
        1,
    ),
    ("429 without Retry-After values", burst(FULL, 100.0, 101.0), burst("x" * 6, 101.1, 101.4, retry=[]), ONE, 1),
    ("empty second burst", burst(FULL, 100.0, 101.0), burst("", 101.1, 101.1), ONE, 1),
    (
        "F-042 observation (7 then 1) as aggregate",
        burst("...x...x." + "x" * 31, 100.0, 101.0),
        burst(".xxxxx", 101.1, 101.4),
        TWO,
        0,
    ),
    (
        "F-042 observation (7 then 1) as one-worker proof",
        burst("...x...x." + "x" * 31, 100.0, 101.0),
        burst(".xxxxx", 101.1, 101.4),
        ONE,
        1,
    ),
    (
        "F-043 residual capacity: 5 then 5 as aggregate",
        burst("....." + "x" * 35, 100.0, 101.0),
        burst(".....x", 101.1, 101.4),
        TWO,
        0,
    ),
    (
        "F-043 regression: both buckets full, then 5 more",
        burst("." * 10 + "x" * 30, 100.0, 101.0),
        burst(".....x", 101.1, 101.4),
        TWO,
        1,
    ),
    ("two workers, both buckets full", burst("." * 10 + "x" * 30, 100.0, 101.0), burst("x" * 6, 101.1, 101.4), TWO, 0),
    (
        "two workers, aggregate exceeded",
        burst("." * 10 + "x" * 30, 100.0, 101.0),
        burst(".xxxxx", 101.1, 101.4),
        TWO,
        1,
    ),
    (
        "two workers, first below the limit",
        burst("...." + "x" * 36, 100.0, 101.0),
        burst("x" * 6, 101.1, 101.4),
        TWO,
        1,
    ),
    (
        "two workers, first above workers x limit",
        burst("." * 11 + "x" * 29, 100.0, 101.0),
        burst("x" * 6, 101.1, 101.4),
        TWO,
        1,
    ),
]


def main() -> int:
    failed = 0
    for name, first, second, args, want in CASES:
        got = run(first, second, *args)
        ok = got == want
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: exit {got} (want {want})", flush=True)
    print(f"{len(CASES) - failed}/{len(CASES)} cases passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
