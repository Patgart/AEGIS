# SPDX-License-Identifier: AGPL-3.0-only
"""F-064 / F-093: readiness outage and recovery evidence from the app's JSON log (suite §37).

Each Gunicorn worker keeps its own readiness state and logs ``readiness.changed`` once per
change. After the database returns, a worker that saw the outage logs its recovery only when it
next answers ``/readyz``; a 200 from another worker proves nothing about it. The events carry no
worker identity (no production logging change), but every worker that logged ``not-ready``
logs exactly one ``not-ready -> ready`` on its next ready probe, so recovery evidence is
complete when the recoveries reach the outages.

``wait``: send bounded ``/readyz`` requests and read the log after each. An attempt counts only
when curl exited 0 with HTTP 200 **and** ``docker logs`` exited 0 and its events show every
outage recovered (PO-013 item 1). A failed, timed-out or non-200 request and a failed or
timed-out log read never count, and output of a failed log read is never used as evidence.
Every call has its own timeout, capped by an overall deadline; the attempts are bounded too.
On success the unchanged F-064 assertions apply to the events of that same attempt; otherwise
it fails with the last attempt's results and the events of the last successful log read.
``check``: the assertions alone on a log read from stdin. No fixed sleep stands in for
evidence: the pause only paces the requests.

    f064-readiness.py wait --container C --curl ARG... [--attempts N] [--pause S]
                           [--deadline S] [--call-timeout S]
    docker logs C 2>&1 | f064-readiness.py check
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from typing import NamedTuple

Event = tuple[object, object, tuple[str, ...]]


class Probe(NamedTuple):
    ok: bool  # curl exited 0 and the status was 200
    detail: str


class Read(NamedTuple):
    ok: bool  # docker logs exited 0 within its timeout
    lines: list[str]  # empty unless ok
    detail: str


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
    probe: Callable[[float], Probe],
    read: Callable[[float], Read],
    *,
    attempts: int,
    pause: float,
    deadline: float,
    call_timeout: float,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    out: Callable[[str], None] = print,
) -> tuple[bool, list[Event], int]:
    """Probe and read until one attempt has a 200, a successful read and complete recovery
    evidence, or the attempts or the deadline run out. Returns (done, events, attempts made);
    the events are those of the completing attempt, else of the last successful read."""
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    end = clock() + deadline
    ev: list[Event] = []
    n = 0
    while n < attempts:
        left = end - clock()
        if left <= 0:
            out(f"deadline of {deadline:g}s reached after {n} attempts")
            break
        n += 1
        p = probe(min(call_timeout, left))
        left = end - clock()
        if left <= 0:
            out(f"attempt {n}: /readyz {p.detail}; log not read: deadline of {deadline:g}s reached")
            break
        r = read(min(call_timeout, left))
        if r.ok:
            ev = events(r.lines)
            down, up = counts(ev)
            seen = f"log read: {down} to not-ready, {up} recoveries"
        else:
            seen = f"log {r.detail} (output not used)"
        out(f"attempt {n}: /readyz {p.detail}; {seen}")
        if p.ok and r.ok and recovered(ev):
            return True, ev, n
        if n < attempts:
            left = end - clock()
            if left <= pause:
                out(f"deadline of {deadline:g}s reached after {n} attempts")
                break
            sleep(pause)
    return False, ev, n


def _run(cmd: list[str], timeout: float) -> tuple[int | None, str, str]:
    """Run one bounded call: (exit status or None, stdout, detail of a failure)."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", f"timed out after {timeout:.1f}s"
    except OSError as e:
        return None, "", f"could not run ({e.__class__.__name__})"
    return r.returncode, r.stdout + ("\n" + r.stderr if r.stderr else ""), ""


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wait")
    w.add_argument("--container", required=True)
    w.add_argument("--attempts", type=int, default=60)
    w.add_argument("--pause", type=float, default=1.0)
    w.add_argument("--deadline", type=float, default=120.0, help="overall bound in seconds")
    w.add_argument("--call-timeout", type=float, default=10.0, help="bound per curl or docker call")
    w.add_argument("--curl", nargs=argparse.REMAINDER, required=True)
    sub.add_parser("check")
    a = ap.parse_args()
    if a.cmd == "check":
        ev = events(sys.stdin)
    else:
        if a.attempts < 1 or a.pause < 0 or a.deadline <= 0 or a.call_timeout <= 0:
            ap.error("attempts, deadline and call timeout must be positive, pause not negative")

        def probe(timeout: float) -> Probe:
            cmd = ["curl", "-sS", "--max-time", f"{timeout:.1f}", "-o", "/dev/null", "-w", "%{http_code}", *a.curl]
            rc, text, failed = _run(cmd, timeout)
            if rc is None:
                return Probe(False, f"curl {failed}")
            code = text.splitlines()[0].strip() if text.strip() else "none"
            return Probe(rc == 0 and code == "200", f"HTTP {code} (curl exit {rc})")

        def read(timeout: float) -> Read:
            rc, text, failed = _run(["docker", "logs", a.container], timeout)
            if rc is None:
                return Read(False, [], f"read {failed}")
            if rc != 0:
                return Read(False, [], f"read failed (docker exit {rc})")
            return Read(True, text.splitlines(), "read")

        done, ev, n = wait(
            probe, read, attempts=a.attempts, pause=a.pause, deadline=a.deadline, call_timeout=a.call_timeout
        )
        if not done:
            print(f"FAIL recovery evidence incomplete after {n} bounded attempts; events of the last successful read:")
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
