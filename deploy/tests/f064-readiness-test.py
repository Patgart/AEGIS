# SPDX-License-Identifier: AGPL-3.0-only
"""F-093: deterministic cases for the §37 readiness recovery evidence (f064-readiness.py).

A model of Gunicorn workers with worker-local readiness state (as aegis.ops.views: one
``readiness.changed`` per change and worker) and a request schedule that decides which worker
answers each ``/readyz``. The database is already back when waiting starts.

    python3 -I -B deploy/tests/f064-readiness-test.py [--legacy]

``--legacy`` runs the same cases against the suite's earlier procedure (poll until the first
200, then the F-064 check without the F-093 rule): R1 to R4 and R7 fail there (before log).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def load(path: Path):
    spec = importlib.util.spec_from_file_location("f064_readiness", path)
    assert spec is not None and spec.loader is not None  # noqa: S101
    mod = importlib.util.module_from_spec(spec)
    sys.modules["f064_readiness"] = mod
    spec.loader.exec_module(mod)
    return mod


class Legacy:
    """The procedure before F-093: stop polling at the first 200; F-064 limits only."""

    def __init__(self, mod) -> None:
        self.events, self.counts = mod.events, mod.counts

    def wait(self, probe, read, attempts, pause, out=print):
        ev = []
        for n in range(1, attempts + 1):
            status = probe()
            ev = self.events(read())
            if status == "200":
                return True, ev, n
        return False, ev, attempts

    def verdict(self, ev):
        down, up = self.counts(ev)
        ok = 1 <= down <= 4 and all(e[2] == ("database-unavailable",) for e in ev if e[1] == "not-ready")
        ok = ok and 1 <= up <= 2 and len(ev) <= 8
        return ok, f"readiness changes: {down} to not-ready, {up} recoveries, {len(ev)} events in total"


class App:
    """Workers with their own readiness state; the log is shared."""

    def __init__(self, workers: int) -> None:
        self.state = ["unknown"] * workers
        self.log: list[str] = ["not JSON: gunicorn boot line"]
        self.db = True

    def readyz(self, w: int) -> str:
        state = "ready" if self.db else "not-ready"
        if self.state[w] != state:
            reasons = [] if self.db else ["database-unavailable"]
            ev = {"event": "readiness.changed", "state": state, "previous": self.state[w], "reasons": reasons}
            self.log.append(json.dumps(ev))
            self.state[w] = state
        return "200" if self.db else "503"


def outage(app: App, schedule: list[int]) -> None:
    app.db = False
    for w in schedule:
        app.readyz(w)
    app.db = True


def run(mod, app: App, schedule: list[int], attempts: int):
    """Wait with requests routed by ``schedule`` (worker per request; the last repeats)."""
    it = iter(schedule)
    last = [schedule[-1] if schedule else 0]

    def probe() -> str:
        w = next(it, last[0])
        last[0] = w
        return app.readyz(w)

    lines: list[str] = []
    done, ev, n = mod.wait(probe, lambda: list(app.log), attempts, 0, out=lines.append)
    ok, text = mod.verdict(ev)
    return done, ok, n, text


def cases(mod) -> list[tuple[str, str, bool, str]]:
    out = []

    # R1: both workers saw the outage; the first request after recovery goes to worker 0, the
    # second to worker 1. Waiting continues past the first 200 until worker 1 recovers.
    app = App(2)
    outage(app, [0, 1, 0, 1])
    done, ok, n, text = run(mod, app, [0, 1], 10)
    out.append(("R1", "both workers down, recover in turn: pass after 2 requests", done and ok and n == 2, text))

    # R2 (job 159640625898): worker 0 saw the outage; the next requests go to worker 1 (first
    # request there, unknown -> ready) three times before worker 0 answers. The old loop stopped
    # at the first 200; the wait goes on until worker 0's recovery is logged.
    app = App(2)
    outage(app, [0, 0, 0])
    done, ok, n, text = run(mod, app, [1, 1, 1, 0], 10)
    out.append(
        (
            "R2",
            "delayed recovery of the outage worker: pass after 4 requests",
            done and ok and n == 4,
            text,
        )
    )

    # R3: missing recovery: worker 0 never answers again within the bound: fails (timeout) with
    # the events seen.
    app = App(2)
    outage(app, [0])
    done, ok, n, text = run(mod, app, [1], 6)
    out.append(("R3", "missing recovery within bound: fails after 6", not done and not ok and n == 6, text))

    # R4: no outage observed at all (no worker logged not-ready): not evidence; fails.
    app = App(2)
    done, ok, n, text = run(mod, app, [0, 1], 4)
    out.append(("R4", "no outage logged: fails", not done and not ok, text))

    # R5: the check alone on the PO's log (1 down, 0 recoveries, 3 events) fails.
    log = [
        {"event": "readiness.changed", "previous": "unknown", "state": "ready", "reasons": []},
        {"event": "readiness.changed", "previous": "ready", "state": "not-ready", "reasons": ["database-unavailable"]},
        {"event": "readiness.changed", "previous": "unknown", "state": "ready", "reasons": []},
    ]
    ok, text = mod.verdict(mod.events(json.dumps(e) for e in log))
    out.append(("R5", "job 159640625898 log: check fails", not ok, text))

    # R6: limits kept: a wrong reason class fails even with recovery.
    app = App(1)
    app.log.append(
        json.dumps(
            {"event": "readiness.changed", "previous": "unknown", "state": "not-ready", "reasons": ["update-open"]}
        )
    )
    app.state[0] = "not-ready"
    done, ok, n, text = run(mod, app, [0], 3)
    out.append(("R6", "recovered but wrong reason class: fails", done and not ok, text))

    # R7: more than two recoveries (more workers than the image runs): fails the event limits.
    app = App(3)
    outage(app, [0, 1, 2])
    done, ok, n, text = run(mod, app, [0, 1, 2], 6)
    out.append(("R7", "three recoveries exceed the limit of two: fails", done and not ok, text))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--legacy", action="store_true")
    a = ap.parse_args()
    mod = load(Path(__file__).with_name("f064-readiness.py"))
    if a.legacy:
        legacy = Legacy(mod)
        mod.wait, mod.verdict = legacy.wait, legacy.verdict
    res = cases(mod)
    for cid, title, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'} {cid} {title}\n     {detail}")
    passed = sum(1 for r in res if r[2])
    print(f"f064 readiness evidence: {passed}/{len(res)} {'PASS' if passed == len(res) else 'FAIL'}")
    return 0 if passed == len(res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
