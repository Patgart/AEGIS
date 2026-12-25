# SPDX-License-Identifier: AGPL-3.0-only
"""TEST TOOL (COORD-20261220-PO-005, F-042): judge a two-burst throttle contrast.

python3 throttle-contrast.py FIRST.json SECOND.json --limit L --workers W [--window S] [--margin M]

FIRST and SECOND are api-preview-client.py burst summaries, SECOND sent after FIRST from another
source that the deployment is expected to key to the SAME limiter identity (e.g. two clients behind
one relay address, or one client adding spoofed forwarding headers). L is the configured
requests per window S (seconds, default 60); W is the number of gunicorn workers, each holding its
own worker-local counter.

W == 1 (deterministic identity proof):
  exhausted   FIRST is exactly L 200s followed only by 429s (the single bucket is full)
  shared      SECOND has no 200 at all: every request is a 429
W > 1 (approved aggregate behaviour, best effort per worker):
  first-range L <= FIRST allowed <= W*L, and FIRST saw at least one 429
  aggregate   FIRST allowed + SECOND allowed <= W*L (one identity, W buckets in total)
Always:
  client      both summaries passed the client's own checks (only 200/429; every 429 is the
              rate-limited problem with Retry-After 1..60; version-only 200 bodies)
  retry-after every burst that saw a 429 reported Retry-After values
  order       SECOND started after FIRST finished
  window      SECOND finished less than S - M seconds after FIRST started, so no counted request
              can have expired (DRF drops entries only once they are a full window old)

Prints one line per check and a verdict; exits 0 only when every check passes. A run outside the
window is reported as FAIL (inconclusive), never as a pass. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any


def judge(
    first: dict[str, Any], second: dict[str, Any], limit: int, workers: int, window: float, margin: float
) -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []
    for name, s in (("first", first), ("second", second)):
        out.append((f"client-{name}", s.get("checks") == "PASS", str(s.get("checks"))))
        if s.get("limited", 0):
            out.append((f"retry-after-{name}", bool(s.get("retry_after_values")), str(s.get("retry_after_values"))))
    out.append(
        (
            "order",
            second["started"] >= first["finished"],
            f"first ended {first['finished']}, second began {second['started']}",
        )
    )
    span = second["finished"] - first["started"]
    out.append(
        (
            "window",
            span < window - margin,
            f"{span:.3f} s from first start to second end (must be < {window - margin:g} s)",
        )
    )
    fa, sa = first["allowed"], second["allowed"]
    if workers == 1:
        want = "." * limit + "x" * (first["requests"] - limit)
        exhausted = first["requests"] > limit and first["statuses_in_order"] == want
        out.append(
            ("exhausted", exhausted, f"first {first['statuses_in_order']} (want {limit} allowed, then only 429)")
        )
        shared = second["requests"] > 0 and sa == 0 and second["limited"] == second["requests"]
        out.append(("shared", shared, f"second allowed {sa} of {second['requests']} (want 0)"))
    else:
        out.append(
            (
                "first-range",
                limit <= fa <= workers * limit and first["limited"] >= 1,
                f"first allowed {fa}, limited {first['limited']} (want {limit}..{workers * limit}, at least one 429)",
            )
        )
        out.append(
            (
                "aggregate",
                fa + sa <= workers * limit,
                f"first {fa} + second {sa} = {fa + sa} (want <= {workers * limit})",
            )
        )
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("first")
    p.add_argument("second")
    p.add_argument("--limit", type=int, required=True)
    p.add_argument("--workers", type=int, required=True)
    p.add_argument("--window", type=float, default=60.0)
    p.add_argument("--margin", type=float, default=5.0)
    a = p.parse_args(argv)
    if a.limit < 1 or a.workers < 1 or a.window <= a.margin:
        p.error("need --limit >= 1, --workers >= 1 and --window > --margin")
    with open(a.first, encoding="utf-8") as f:
        first = json.load(f)
    with open(a.second, encoding="utf-8") as f:
        second = json.load(f)
    results = judge(first, second, a.limit, a.workers, a.window, a.margin)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    passed = all(ok for _, ok, _ in results)
    kind = "identity (one worker)" if a.workers == 1 else f"aggregate ({a.workers} workers)"
    print(f"contrast {kind} limit={a.limit}/{a.window:g}s: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
