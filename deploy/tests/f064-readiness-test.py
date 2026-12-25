# SPDX-License-Identifier: AGPL-3.0-only
"""F-093: deterministic cases for the §37 readiness recovery evidence (f064-readiness.py).

Every case runs the helper's own ``main()`` (as the suite does) with ``subprocess`` and
``time`` replaced by a synthetic world: Gunicorn workers with worker-local readiness state (as
aegis.ops.views: one ``readiness.changed`` per change and worker), a plan that decides what each
``curl`` and ``docker logs`` call returns (a worker's answer, a proxy 503, curl exit 7 with
``000``, a failed log read with complete-looking partial output, or a call that hangs), and a
fake clock. No engine, network or real sleep. A hanging call consumes the timeout it was given;
a call given no timeout would hang forever and fails the case.

    python3 -I -B deploy/tests/f064-readiness-test.py [--impl PATH]

``--impl`` runs the same cases against another helper, such as the DEV-092 one at ``807a920``
(CI compares its result with the recorded before log).
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import types
from pathlib import Path

CALL = 0.05  # seconds a completed call takes on the fake clock
DEADLINE, CALL_TIMEOUT = 120.0, 10.0  # the helper's defaults, which the suite uses


def load(path: Path):
    spec = importlib.util.spec_from_file_location("f064_readiness", path)
    assert spec is not None and spec.loader is not None  # noqa: S101
    mod = importlib.util.module_from_spec(spec)
    sys.modules["f064_readiness"] = mod
    spec.loader.exec_module(mod)
    return mod


class Unbounded(Exception):
    """A call that hangs was started without a timeout: the real helper would never return."""


def ev(previous: str, state: str, reasons: list[str]) -> str:
    return json.dumps({"event": "readiness.changed", "previous": previous, "state": state, "reasons": reasons})


COMPLETE = [
    ev("unknown", "ready", []),
    ev("ready", "not-ready", ["database-unavailable"]),
    ev("not-ready", "ready", []),
]


class World:
    """Workers with their own readiness state, a shared log, a fake clock and call plans.

    curl plan entries: ("w", k) worker k answers; "503" the proxy answers 503 (no worker);
    "exit7" connection refused (curl exit 7, ``000``); "hang". Log plan entries: "ok"; "fail"
    (docker exit 1, stdout holds complete-looking events, stderr an error); "hang". The last entry
    of a plan repeats."""

    def __init__(self, workers: int, curl: list, logs: list | None = None) -> None:
        self.state = ["unknown"] * workers
        self.log: list[str] = ["not JSON: gunicorn boot line"]
        self.db = True
        self.curl, self.logs = curl, logs or ["ok"]
        self.nc = self.nl = 0
        self.t = 0.0
        self.timeouts: list[float | None] = []

    def readyz(self, w: int) -> str:
        state = "ready" if self.db else "not-ready"
        if self.state[w] != state:
            reasons = [] if self.db else ["database-unavailable"]
            self.log.append(ev(self.state[w], state, reasons))
            self.state[w] = state
        return "200" if self.db else "503"

    def outage(self, schedule: list[int]) -> World:
        self.db = False
        for w in schedule:
            self.readyz(w)
        self.db = True
        return self

    def heal(self, w: int) -> World:
        """Worker w answers once after the database returned (recovery logged before waiting)."""
        self.readyz(w)
        return self

    @staticmethod
    def pick(plan: list, n: int):
        return plan[min(n, len(plan) - 1)]

    def run(self, cmd, capture_output=False, text=False, timeout=None, **_kw):
        self.timeouts.append(timeout)
        if cmd[0] == "curl":
            act = self.pick(self.curl, self.nc)
            self.nc += 1
        else:
            act = self.pick(self.logs, self.nl)
            self.nl += 1
        if act == "hang":
            if timeout is None:
                raise Unbounded(cmd[0])
            self.t += timeout
            raise subprocess.TimeoutExpired(cmd, timeout)
        self.t += CALL
        if cmd[0] == "curl":
            if act == "503":
                return subprocess.CompletedProcess(cmd, 0, "503", "")
            if act == "exit7":
                return subprocess.CompletedProcess(cmd, 7, "000", "curl: (7) Failed to connect")
            return subprocess.CompletedProcess(cmd, 0, self.readyz(act[1]), "")
        if act == "fail":
            out = "\n".join(COMPLETE) + "\n"
            return subprocess.CompletedProcess(cmd, 1, out, "Error response from daemon: read interrupted\n")
        return subprocess.CompletedProcess(cmd, 0, "", "\n".join(self.log) + "\n")

    def sleep(self, s: float) -> None:
        self.t += s


def drive(mod, world: World | None, argv: list[str], stdin: str = "") -> tuple[int | str, str]:
    """Run the helper's main() in the world; returns (exit status or a failure label, output)."""
    real = mod.subprocess, mod.time, sys.argv, sys.stdin
    if world is not None:
        mod.subprocess = types.SimpleNamespace(
            run=world.run, TimeoutExpired=subprocess.TimeoutExpired, CompletedProcess=subprocess.CompletedProcess
        )
        mod.time = types.SimpleNamespace(monotonic=lambda: world.t, sleep=world.sleep)
    sys.argv, sys.stdin = ["f064-readiness.py", *argv], io.StringIO(stdin)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                rc: int | str = mod.main()
            except Unbounded as e:
                rc = f"{e} started without a timeout (would hang)"
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 2
    finally:
        mod.subprocess, mod.time, sys.argv, sys.stdin = real
    return rc, buf.getvalue()


WAIT = ["wait", "--container", "aegis-app-1", "--attempts", "60", "--pause", "1", "--curl", "https://aegis.test/readyz"]


def attempts(out: str) -> int:
    return sum(1 for line in out.splitlines() if line.startswith("attempt "))


def cases(mod) -> list[tuple[str, str, bool, str]]:
    res: list[tuple[str, str, bool, str]] = []

    def case(cid: str, title: str, world: World, want: int, extra=None) -> None:
        rc, out = drive(mod, world, WAIT)
        ok = rc == want and (extra is None or extra(world, out))
        last = [line for line in out.splitlines() if line.strip()][-1:] or ["(no output)"]
        res.append((cid, title, ok, f"exit {rc}, {attempts(out)} attempts, {world.t:.1f}s; {last[0]}"))

    def bounded(world: World, _out: str) -> bool:
        return all(t is not None and 0 < t <= CALL_TIMEOUT for t in world.timeouts) and world.t <= DEADLINE

    # Valid control: one worker saw the outage and answers next: 200, log read, recovered.
    case("C1", "valid 200 with complete recovery: pass", World(2, [("w", 0)]).outage([0]), 0)

    # PO-012 replay: the log already shows one outage and its recovery, but the request fails.
    case("C2", "HTTP 503 (curl exit 0) with complete events: fails", World(2, ["503"]).outage([0]).heal(0), 1)
    case("C3", "curl exit 7 returning 000 with complete events: fails", World(2, ["exit7"]).outage([0]).heal(0), 1)

    # Worker 0 saw the outage, requests reach worker 1 only (real log incomplete), and the log
    # read fails with complete-looking partial output.
    case("C4", "failed log read with complete-looking output: fails", World(2, [("w", 1)], ["fail"]).outage([0]), 1)

    # Calls that hang: each gets its own timeout, the deadline bounds the whole wait.
    case("C5", "curl hangs: per-call timeout, deadline, fails", World(2, ["hang"]).outage([0]).heal(0), 1, bounded)
    w = World(2, [("w", 0)], ["hang"]).outage([0])
    case("C6", "docker logs hangs: per-call timeout, deadline, fails", w, 1, bounded)

    # Delayed recovery and later valid success: refused, proxy 503, a 200 from the other worker
    # with the outage worker not yet recovered and a failed read, a timeout, then valid.
    w = World(2, ["exit7", "503", ("w", 1), "hang", ("w", 0)], ["ok", "ok", "fail", "ok"]).outage([0, 1])
    case(
        "C7",
        "transport failure, 503, failed read, timeout, then valid: pass at 5",
        w,
        0,
        lambda _w, o: attempts(o) == 5,
    )

    # Persistent failure within the bound: the outage worker never answers again.
    case("C8", "persistent 503, recovery never logged: fails after 60", World(2, ["503"]).outage([0]), 1)

    # Missing events: no worker logged an outage; a 200 alone is no evidence.
    case("C9", "200 but no outage events: fails", World(2, [("w", 0), ("w", 1)]), 1)

    # Transient timeouts do not end the wait early.
    case("C10", "two curl timeouts, then valid: pass", World(2, ["hang", "hang", ("w", 0)]).outage([0]), 0, bounded)

    # DEV-092 cases, unchanged in substance.
    case(
        "R1", "both workers down, recover in turn: pass after 2", World(2, [("w", 0), ("w", 1)]).outage([0, 1, 0, 1]), 0
    )
    w = World(2, [("w", 1), ("w", 1), ("w", 1), ("w", 0)]).outage([0, 0, 0])
    case("R2", "delayed recovery of the outage worker: pass after 4", w, 0, lambda _w, o: attempts(o) == 4)
    case("R3", "missing recovery within the bound: fails", World(2, [("w", 1)]).outage([0]), 1)
    w = World(1, [("w", 0)])
    w.log.append(ev("unknown", "not-ready", ["update-open"]))
    w.state[0] = "not-ready"
    case("R6", "recovered but wrong reason class: fails", w, 1)
    case(
        "R7",
        "three recoveries exceed the limit of two: fails",
        World(3, [("w", 0), ("w", 1), ("w", 2)]).outage([0, 1, 2]),
        1,
    )

    # R5: the check alone on the job 159640625898 log (1 down, 0 recoveries, 3 events) fails.
    log = [ev("unknown", "ready", []), ev("ready", "not-ready", ["database-unavailable"]), ev("unknown", "ready", [])]
    rc, out = drive(mod, None, ["check"], "\n".join(log) + "\n")
    res.append(("R5", "job 159640625898 log: check fails", rc == 1, out.strip().splitlines()[-1]))
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--impl", type=Path, help="helper to test (default: f064-readiness.py beside this file)")
    a = ap.parse_args()
    mod = load(a.impl or Path(__file__).with_name("f064-readiness.py"))
    res = cases(mod)
    for cid, title, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'} {cid} {title}\n     {detail}")
    passed = sum(1 for r in res if r[2])
    print(f"f064 readiness evidence: {passed}/{len(res)} {'PASS' if passed == len(res) else 'FAIL'}")
    return 0 if passed == len(res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
