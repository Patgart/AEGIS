# SPDX-License-Identifier: AGPL-3.0-only
"""F-064 / F-093: readiness outage and recovery evidence from the app's JSON log (suite §37).

Each Gunicorn worker keeps its own readiness state and logs ``readiness.changed`` once per
change. After the database returns, a worker that saw the outage logs its recovery only when it
next answers ``/readyz``; a 200 from another worker proves nothing about it. The events carry no
worker identity (no production logging change, PO-011), but every worker that logged
``not-ready`` logs exactly one ``not-ready -> ready`` on its next ready probe, so recovery
evidence is complete when the recoveries reach the outages.

``wait``: send bounded ``/readyz`` requests until that holds (or fail with the events seen
after the last attempt), then apply the unchanged F-064 assertions. ``check``: the assertions
alone on a log read from stdin. No fixed sleep stands in for evidence: the pause only paces the
requests.

    f064-readiness.py wait --container C --curl ARG... [--attempts N] [--pause S]
    docker logs C 2>&1 | f064-readiness.py check
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterable

Event = tuple[object, object, tuple[str, ...]]


def events(lines: Iterable[str]) -> list[Event]:
    out: list[Event] = []
    for line in lines:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("event") == "readiness.changed":
            out.append((o.get("previous"), o.get("state"), tuple(o.get("reasons") or ())))
    return out


def counts(ev: list[Event]) -> tuple[int, int]:
    down = sum(1 for e in ev if e[1] == "not-ready")
    up = sum(1 for e in ev if e[0] == "not-ready" and e[1] == "ready")
    return down, up


def recovered(ev: list[Event]) -> bool:
    """Every worker that logged the outage has logged its recovery."""
    down, up = counts(ev)
    return down >= 1 and up >= down


def verdict(ev: list[Event]) -> tuple[bool, str]:
    """The F-064 assertions (unchanged): 1-4 outages, all with the database reason class, 1-2
    recoveries, at most 8 events; F-093 adds that every outage has its recovery."""
    down, up = counts(ev)
    reasons_ok = all(e[2] == ("database-unavailable",) for e in ev if e[1] == "not-ready")
    ok = 1 <= down <= 4 and reasons_ok and 1 <= up <= 2 and up >= down and len(ev) <= 8
    return ok, f"readiness changes: {down} to not-ready, {up} recoveries, {len(ev)} events in total"


def wait(
    probe: Callable[[], str], read: Callable[[], list[str]], attempts: int, pause: float, out=print
) -> tuple[bool, list[Event], int]:
    """Probe until every outage has its recovery or the attempts run out."""
    ev: list[Event] = []
    for n in range(1, attempts + 1):
        status = probe()
        ev = events(read())
        down, up = counts(ev)
        out(f"attempt {n}: /readyz {status}; {down} to not-ready, {up} recoveries")
        if recovered(ev):
            return True, ev, n
        if n < attempts:
            time.sleep(pause)
    return False, ev, attempts


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wait")
    w.add_argument("--container", required=True)
    w.add_argument("--attempts", type=int, default=60)
    w.add_argument("--pause", type=float, default=1.0)
    w.add_argument("--curl", nargs=argparse.REMAINDER, required=True)
    sub.add_parser("check")
    a = ap.parse_args()
    if a.cmd == "check":
        ev = events(sys.stdin)
    else:

        def probe() -> str:
            r = subprocess.run(
                ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", *a.curl], capture_output=True, text=True
            )
            return r.stdout.strip() or f"curl exit {r.returncode}"

        def read() -> list[str]:
            r = subprocess.run(["docker", "logs", a.container], capture_output=True, text=True)
            return (r.stdout + r.stderr).splitlines()

        done, ev, n = wait(probe, read, a.attempts, a.pause)
        if not done:
            print(f"FAIL recovery evidence incomplete after {n} bounded /readyz requests; events seen:")
            for e in ev:
                print("  ", e)
            return 1
    for e in ev:
        print(e)
    ok, text = verdict(ev)
    print(("PASS " if ok else "FAIL ") + text)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
