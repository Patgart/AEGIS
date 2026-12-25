# SPDX-License-Identifier: AGPL-3.0-only
"""WP-015 offline matrix check (COORD-20261224-PO-003, DEV-088; corrected for PO-007 F-089 and
F-090 in DEV-090). Standard library only.

Runs the hand-written cases, the properties below and every mutation (counterexample), checks
that every requirement is traced, that the matrix is identical under two string hash seeds and
that the committed case-matrix.md is current.

Invariants (checked after every run of every property):
- I1 no lost durable intent: every accepted job is terminal at the horizon, no trigger row is
  left, every schedule has submitted its latest due slot; a refused submission was answered
  "queue-full" (nothing silently dropped).
- I2 no duplicate committed result: at most one result per job and per dedup key; a job has a
  result exactly when it succeeded.
- I3 no stale publication: no result under a superseded token or after its lease expired, after
  a cancellation request, or at or after the scope revocation of its target.
- I4 limits: at most CONCURRENCY jobs active and QUEUE_BOUND queued at every tick, at most
  QUEUE_BOUND accepted unfinished jobs (F-089 reservation), at most RATE starts per target in
  any RATE_WINDOW.
- I5 retries: at most MAX_ATTEMPTS attempts; every retry is due exactly at the backoff (base,
  cap) plus the jitter of an independent oracle.
- I6 cancellation: every answer matches the ADR-014 table for the state at the request; every
  accepted cancellation of running work ends within STOP_BOUND ticks (F-090, was LEASE +
  RECONCILE) and no tick of work on it starts at or after the request.
- I7 schedules: at most one job per slot; at most one job per schedule per tick (no catch-up
  burst); every scheduled job is due at its slot time plus the oracle jitter.
- I8 dependency triggers: exactly one child per trigger of a succeeded parent, none otherwise.
- I9 bounded stop (F-090): after a scope revocation at t, every job of that target unfinished at
  t is terminal within STOP_BOUND ticks; no claim, renewal or tick of work on such a job at or
  after t.

Properties:
- FX fault injection: a workload of three on-demand jobs (one with a transient first attempt and
  a dependent child), one schedule run by two scheduler copies and three workers, with every
  single fault of 13 at every tick 0..14 and every ordered pair of faults at ticks 0, 4, 8
  and 12.
- CS cancellation sweep: a cancellation at every tick 0..20 of a job, alone, with a stalled
  worker and with a crashed worker.
- SR schedule reconciliation: scheduler outages of every start 0..10 and length 1..20, with one
  and two scheduler copies.
- QF full queue (F-089): the queue filled with parents (transient first attempts, two triggers
  each) while running jobs hold their slots, submissions at every tick refused, all workers
  crashing at the same tick 0..7 (simultaneous lease expiry) with or without duplicate
  delivery and a third contending worker.
- ST stop timing (F-090): a revocation at every tick 0..20 of a long job's target with a second
  queued job of that target, alone, with the holder stalled across the revocation and with the
  holder crashed.

Golden replay: a SHA-256 digest of every run's event log and trace per property is compared with
golden.json (`--update-golden` rewrites it), under hash seeds 0 and 1.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import job_cases as c  # noqa: E402
import job_model as m  # noqa: E402

REQUIRED = ("CORE-006", "CORE-007", "SEC-008", "RSK-024", "RSK-027")
PROPERTY_REQ = {
    "FX": "CORE-006 CORE-007 SEC-008 RSK-024 RSK-027",
    "CS": "CORE-007 RSK-024",
    "SR": "CORE-006 RSK-024",
    "QF": "CORE-006 CORE-007 SEC-008 RSK-027",
    "ST": "CORE-007 SEC-008 RSK-027",
}
DIGESTS: dict[str, hashlib._Hash] = {}  # golden replay, filled while properties run unmutated


def _record(name: str, s: m.Sim, weaken: dict) -> None:
    if weaken:
        return
    h = DIGESTS.setdefault(name, hashlib.sha256())
    h.update(repr((s.store.events, s.trace, s.log, s.store.results)).encode())


def oracle_jitter(key: str, n: int) -> int:
    return int(hashlib.sha256(f"{key}:{n}".encode()).hexdigest(), 16) % m.JITTER


# -- invariants -------------------------------------------------------------------------------


def invariants(s: m.Sim, horizon: int) -> list[str]:
    st, bad = s.store, []
    # I1
    for j in st.jobs.values():
        if j.status not in m.TERMINAL:
            bad.append(f"I1 {j.id} left {j.status}")
    if st.triggers:
        bad.append(f"I1 trigger rows left {len(st.triggers)}")
    for sc in s.schedules:
        due = (min(horizon, s.schedule_until) - sc.phase) // sc.interval
        if sc.last_slot != due:
            bad.append(f"I1 {sc.id} last slot {sc.last_slot} != due {due}")
    for x in s.log:
        if x[1] == "submit" and x[3] not in ("created", "existing", "queue-full"):
            bad.append(f"I1 submission answered {x[3]}")
    # I2
    per_job: dict[str, int] = {}
    per_key: dict[str, int] = {}
    for jid, key, _, _ in st.results:
        per_job[jid] = per_job.get(jid, 0) + 1
        per_key[key] = per_key.get(key, 0) + 1
    bad += [f"I2 {k} has {n} results" for k, n in {**per_job, **per_key}.items() if n > 1]
    for j in st.jobs.values():
        if (j.status == "succeeded") != (j.id in per_job):
            bad.append(f"I2 {j.id} {j.status} with {per_job.get(j.id, 0)} results")
    # I3
    starts = [e for e in st.events if e[0] == "job.started"]
    expired = [e for e in st.events if e[0] == "job.lease_expired"]
    cancels = {x[2]: x[0] for x in s.log if x[1] == "cancel" and x[3].startswith("202")}
    for jid, _, t, tok in st.results:
        if any(e[2] == jid and e[4] > tok and e[1] <= t for e in starts):
            bad.append(f"I3 {jid} result under superseded token {tok} at {t}")
        if any(e[2] == jid and e[3] == tok and e[1] <= t for e in expired):
            bad.append(f"I3 {jid} result after its lease {tok} expired at {t}")
        if jid in cancels and cancels[jid] <= t:
            bad.append(f"I3 {jid} result at {t} after cancellation at {cancels[jid]}")
        target = st.jobs[jid].target
        if target in st.revoked and t >= st.revoked[target]:
            bad.append(f"I3 {jid} result at {t} after scope revocation")
    # I4
    for t, active, queued in s.trace:
        if active > m.CONCURRENCY:
            bad.append(f"I4 {active} active at {t}")
        if queued > m.QUEUE_BOUND:
            bad.append(f"I4 {queued} queued at {t}")
    for t, unfinished in s.unfinished:
        if unfinished > m.QUEUE_BOUND:
            bad.append(f"I4 {unfinished} unfinished at {t}")
    for t0, _, target in st.starts:
        n = sum(1 for t, _, g in st.starts if g == target and t0 <= t < t0 + m.RATE_WINDOW)
        if n > m.RATE:
            bad.append(f"I4 {n} starts on {target} from {t0}")
    # I5
    for j in st.jobs.values():
        if j.attempts > m.MAX_ATTEMPTS:
            bad.append(f"I5 {j.id} {j.attempts} attempts")
    for e in st.events:
        if e[0] == "job.retry":
            _, t, jid, n, due = e
            want = t + min(m.BACKOFF_CAP, m.BACKOFF_BASE**n) + oracle_jitter(jid, n)
            if due != want:
                bad.append(f"I5 {jid} retry {n} due {due}, oracle {want}")
    # I6
    for x in s.log:
        if x[1] != "cancel":
            continue
        t, _, jid, answer = x[:4]
        before = x[4] if len(x) > 4 else None
        want = {
            "queued": "202 cancelled",
            "running": "202 cancelling",
            "cancelling": "202 cancelling",
            "cancelled": "202 cancelled",
            "succeeded": "409 job-finished",
            "failed": "409 job-finished",
        }.get(str(before), "404 not-found")
        if answer != want:
            bad.append(f"I6 cancel {jid} in {before}: {answer}, want {want}")
        if answer == "202 cancelling":
            end = next(
                (tt for tt, stt in st.jobs[jid].history if tt >= t and stt in m.TERMINAL), None
            )
            if end is None or end > t + m.STOP_BOUND:
                bad.append(f"I6 cancel {jid} at {t} ended at {end}")
            if any(e[0] == "job.work" and e[2] == jid and e[1] >= t for e in st.events):
                bad.append(f"I6 cancel {jid} at {t}: work started afterwards")
    # I7
    slots: dict[str, int] = {}
    ticks: dict[tuple[str, int], int] = {}
    for j in st.jobs.values():
        if j.origin != "scheduled":
            continue
        slots[j.dedup] = slots.get(j.dedup, 0) + 1
        sid, slot = j.dedup.split(":")
        ticks[(sid, j.created)] = ticks.get((sid, j.created), 0) + 1
        sc = next(x for x in s.schedules if x.id == sid)
        want = max(j.created, sc.phase + int(slot) * sc.interval + oracle_jitter(sid, int(slot)))
        if j.due != want:
            bad.append(f"I7 {j.dedup} due {j.due}, oracle {want}")
    bad += [f"I7 slot {k} has {n} jobs" for k, n in slots.items() if n > 1]
    bad += [f"I7 {k[0]} burst of {n} at {k[1]}" for k, n in ticks.items() if n > 1]
    # I8
    for j in st.jobs.values():
        for child in j.triggers:
            n = sum(x.dedup == f"dep:{j.id}:{child}" for x in st.jobs.values())
            want = 1 if j.status == "succeeded" else 0
            if n != want:
                bad.append(f"I8 {j.id} ({j.status}) has {n} children for {child}")
    # I9
    for target, tr in st.revoked.items():
        for j in st.jobs.values():
            if j.target != target:
                continue
            state = [x for tt, x in j.history if tt < tr]
            if j.created >= tr or (state and state[-1] in m.TERMINAL):
                continue
            end = next((tt for tt, x in j.history if tt >= tr and x in m.TERMINAL), None)
            if end is None or end > tr + m.STOP_BOUND:
                bad.append(f"I9 {j.id} of revoked {target} (at {tr}) ended at {end}")
        for e in st.events:
            after = e[0] in ("job.work", "job.renewed", "job.started") and e[1] >= tr
            if after and st.jobs[e[2]].target == target:
                bad.append(f"I9 {e[0]} {e[2]} at {e[1]} after revocation of {target} at {tr}")
    return bad


# -- FX ---------------------------------------------------------------------------------------

FAULTS: dict[str, list[tuple]] = {
    "crash W1": [("crash", "W1")],
    "crash W2": [("crash", "W2")],
    "crash W1 after commit": [("crash_after_commit", "W1")],
    "crash W2 after commit": [("crash_after_commit", "W2")],
    "stall W1 6": [("stall", "W1", 6)],
    "stall W2 9": [("stall", "W2", 9)],
    "broker loss": [("broker_loss",)],
    "duplicate delivery": [("duplicate",)],
    "cancel J1": [("cancel", "J1")],
    "cancel J2": [("cancel", "J2")],
    "revoke a.example": [("revoke", "a.example")],
    "scheduler 0 down 13": [("scheduler_down", 0)],
    "both schedulers down 13": [("scheduler_down", 0), ("scheduler_down", 1)],
}
FX_HORIZON = 90


def _workload(weaken: dict) -> m.Sim:
    s = m.Sim(weaken=dict(weaken), workers=3)
    s.scheduler_copies = 2
    s.schedules = [m.Schedule("S1", "b.example", 6, 1)]
    s.schedule_until = 50
    s.at(
        0,
        "submit",
        "a.example",
        "k1",
        {"work": 3, "plan": ["transient", "ok"], "triggers": ("c.example",)},
    )
    s.at(0, "submit", "a.example", "k2", {"work": 2})
    s.at(1, "submit", "b.example", "k3", {"work": 4})
    return s


def _inject(s: m.Sim, t: int, name: str) -> None:
    for op in FAULTS[name]:
        s.at(t, *op)
        if op[0] == "scheduler_down":
            s.at(t + 13, "scheduler_up", op[1])


def check_faults(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    plans = [((t, f),) for f in FAULTS for t in range(15)]
    plans += [
        ((t1, f1), (t2, f2))
        for f1, f2 in itertools.product(FAULTS, repeat=2)
        for t1, t2 in itertools.product(range(0, 13, 4), repeat=2)
    ]
    for plan in plans:
        n += 1
        s = _workload(weaken)
        for t, f in plan:
            _inject(s, t, f)
        try:
            s.run(FX_HORIZON)
            bad = invariants(s, FX_HORIZON)
            _record("FX", s, weaken)
        except Exception as exc:  # a mutation may break the model; that counts as a detection
            bad = [f"error {type(exc).__name__}"]
        failures += [f"FX {plan}: {b}" for b in bad]
    return failures, n


# -- CS ---------------------------------------------------------------------------------------


def check_cancellation(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for t, extra in itertools.product(range(21), ("alone", "stall", "crash")):
        n += 1
        s = m.Sim(weaken=dict(weaken), workers=2)
        s.at(0, "submit", "a.example", "k1", {"work": 6, "triggers": ("c.example",)})
        if extra == "stall":
            s.at(1, "stall", "W1", 7)
        if extra == "crash":
            s.at(2, "crash", "W1")
        s.at(t, "cancel", "J1")
        try:
            s.run(60)
            bad = invariants(s, 60)
            _record("CS", s, weaken)
        except Exception as exc:
            bad = [f"error {type(exc).__name__}"]
        failures += [f"CS t={t} {extra}: {b}" for b in bad]
    return failures, n


# -- SR ---------------------------------------------------------------------------------------


def check_schedules(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for start, length, copies in itertools.product(range(11), range(1, 21), (1, 2)):
        n += 1
        s = m.Sim(weaken=dict(weaken), workers=2)
        s.scheduler_copies = copies
        s.schedules = [m.Schedule("S1", "b.example", 4, 0), m.Schedule("S2", "c.example", 7, 2)]
        s.schedule_until = 40
        for cp in range(copies):
            s.at(start, "scheduler_down", cp)
            s.at(start + length, "scheduler_up", cp)
        try:
            s.run(90)
            bad = invariants(s, 90)
            _record("SR", s, weaken)
        except Exception as exc:
            bad = [f"error {type(exc).__name__}"]
        failures += [f"SR {start}+{length} x{copies}: {b}" for b in bad]
    return failures, n


# -- QF (F-089) -------------------------------------------------------------------------------


def check_full_queue(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for crash_at, dup, workers in itertools.product(range(8), (False, True), (2, 3)):
        n += 1
        s = m.Sim(weaken=dict(weaken), workers=workers)
        for i in range(m.QUEUE_BOUND + 2):  # more than the bound: the last ones are refused
            s.at(
                0,
                "submit",
                f"p{i}.example",
                f"p{i}",
                {
                    "work": 3,
                    "plan": ["transient", "ok"],
                    "triggers": (f"c{i}.example", "d.example"),
                },
            )
        for t in range(1, 30):  # repeated pressure: refused while full, accepted when room
            s.at(t, "submit", f"x{t}.example", f"x{t}")
        for w in range(workers):
            s.at(crash_at, "crash", f"W{w + 1}")
        if dup:
            s.at(crash_at + 1, "duplicate")
        try:
            s.run(200)
            bad = invariants(s, 200)
            answers = {x[3] for x in s.log if x[1] == "submit"}
            if "queue-full" not in answers:
                bad.append("QF no backpressure: nothing was refused")
            _record("QF", s, weaken)
        except Exception as exc:
            bad = [f"error {type(exc).__name__}"]
        failures += [f"QF crash@{crash_at} dup={dup} workers={workers}: {b}" for b in bad]
    return failures, n


# -- ST (F-090) -------------------------------------------------------------------------------


def check_stop_timing(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for t, extra in itertools.product(range(21), ("alone", "stall", "crash")):
        n += 1
        s = m.Sim(weaken=dict(weaken), workers=2)
        s.at(0, "submit", "a.example", "k1", {"work": 12, "triggers": ("c.example",)})
        s.at(0, "submit", "a.example", "k2", {"work": 2, "plan": ["transient", "ok"]})
        s.at(0, "submit", "b.example", "k3", {"work": 4})
        if extra == "stall":
            s.at(max(0, t - 1), "stall", "W1", 6)
        if extra == "crash":
            s.at(max(0, t - 1), "crash", "W1")
        s.at(t, "revoke", "a.example")
        try:
            s.run(80)
            bad = invariants(s, 80)
            _record("ST", s, weaken)
        except Exception as exc:
            bad = [f"error {type(exc).__name__}"]
        failures += [f"ST t={t} {extra}: {b}" for b in bad]
    return failures, n


# -- evaluation, matrix -----------------------------------------------------------------------


def run_cases(weaken: dict) -> dict[str, str]:
    out = {}
    for x in c.CASES:
        try:
            out[x["id"]] = x["fn"](weaken)
        except Exception as exc:  # a mutation may break a case; that counts as a detection
            out[x["id"]] = f"error {type(exc).__name__}"
    return out


PROPERTIES = {
    "FX": check_faults,
    "CS": check_cancellation,
    "SR": check_schedules,
    "QF": check_full_queue,
    "ST": check_stop_timing,
}
GOLDEN = HERE / "golden.json"


def golden_digests() -> dict[str, str]:
    """Run the unmutated properties and cases and return their replay digests."""
    DIGESTS.clear()
    for fn in PROPERTIES.values():
        fn({})
    out = {name: h.hexdigest() for name, h in sorted(DIGESTS.items())}
    cases = hashlib.sha256(repr(sorted(run_cases({}).items())).encode()).hexdigest()
    return {"cases": cases, **out}


def evaluate(weaken: dict) -> tuple[list[str], list[str], dict[str, int]]:
    observed = run_cases(weaken)
    case_fail = [x["id"] for x in c.CASES if observed[x["id"]] != x["expect"]]
    prop_fail: list[str] = []
    counts: dict[str, int] = {}
    for name, fn in PROPERTIES.items():
        f, n = fn(weaken)
        prop_fail += f
        counts[name] = n
    return case_fail, prop_fail, counts


def mutation_table() -> list[tuple[str, str, list[str], int]]:
    rows = []
    for flag, what in m.MUTATIONS.items():
        cf, pf, _ = evaluate({flag: True})
        rows.append((flag, what, cf, len(pf)))
    return rows


def matrix(rows: list[tuple[str, str, list[str], int]] | None = None) -> str:
    rows = rows if rows is not None else mutation_table()
    observed = run_cases({})
    lines = [
        "<!-- SPDX-License-Identifier: AGPL-3.0-only -->",
        "# WP-015 case matrix (generated by check_wp015.py --markdown; do not edit)",
        "",
        "Synthetic, offline: no broker, no worker process, no target. Kinds: positive, failure, "
        "negative.",
        "",
        "| ID | Requirements | Kind | Case | Expected | Observed |",
        "|---|---|---|---|---|---|",
    ]
    for x in c.CASES:
        ok = "as expected" if observed[x["id"]] == x["expect"] else f"DIFFERS: {observed[x['id']]}"
        lines.append(
            f"| {x['id']} | {' '.join(x['req'])} | {x['kind']} | {x['title']} | "
            f"`{x['expect']}` | {ok} |"
        )
    lines += [
        "",
        "## Requirement trace",
        "",
        "| Requirement | Positive | Failure | Negative | Properties | Counterexamples |",
        "|---|---|---|---|---|---|",
    ]
    detected: dict[str, set[str]] = {r: set() for r in REQUIRED}
    for flag, _, cf, _pv in rows:
        for x in c.CASES:
            if x["id"] in cf:
                for r in x["req"]:
                    detected.setdefault(r, set()).add(flag)
    for r in REQUIRED:
        k = {
            kind: sum(r in x["req"] and x["kind"] == kind for x in c.CASES)
            for kind in ("positive", "failure", "negative")
        }
        props = " ".join(p for p, req in PROPERTY_REQ.items() if r in req.split())
        lines.append(
            f"| {r} | {k['positive']} | {k['failure']} | {k['negative']} | {props} | "
            f"{len(detected[r])} |"
        )
    lines += [
        "",
        "## Counterexamples (mutations)",
        "",
        "| Switch | Weakened rule | Cases that fail | Property violations |",
        "|---|---|---|---|",
    ]
    for flag, what, cf, pv in rows:
        lines.append(f"| `{flag}` | {what} | {', '.join(cf) or '-'} | {pv} |")
    return "\n".join(lines) + "\n"


def run_seeded(seed: str, *args: str) -> str:
    """F-085 pattern: a child whose string hash seed really is `seed`, without user site,
    PYTHONPATH or startup file, writing UTF-8."""
    env = {"PYTHONHASHSEED": seed, "PYTHONIOENCODING": "utf-8"}
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return subprocess.run(  # noqa: S603  (this script, fixed arguments)
        [sys.executable, "-s", "-B", str(Path(__file__)), *args],
        env=env,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")


def seed_control() -> tuple[bool, str]:
    a, b, d = (run_seeded(s, "--hash-probe").strip() for s in ("0", "0", "1"))
    return a == b != d and a.startswith("hash_randomization=0 "), f"seed 0: {a}; seed 1: {d}"


def main(argv: list[str]) -> int:
    if argv[1:] == ["--hash-probe"]:
        print(f"hash_randomization={sys.flags.hash_randomization} hash={hash('aegis-wp015')}")
        return 0
    if argv[1:] == ["--markdown"]:
        sys.stdout.write(matrix())
        return 0
    if argv[1:] == ["--golden"]:
        print(json.dumps(golden_digests(), indent=1, sort_keys=True))
        return 0
    if argv[1:] == ["--update-golden"]:
        GOLDEN.write_text(json.dumps(golden_digests(), indent=1, sort_keys=True) + "\n")
        print(f"wrote {GOLDEN.name}")
        return 0
    cf, pf, counts = evaluate({})
    print(f"cases: {len(c.CASES) - len(cf)}/{len(c.CASES)} as expected")
    for i in cf:
        print("FAIL case", i)
    print(
        f"properties: FX {counts['FX']} fault plans, CS {counts['CS']} cancellation runs, "
        f"SR {counts['SR']} scheduler outages, QF {counts['QF']} full-queue runs, "
        f"ST {counts['ST']} stop-timing runs: {len(pf)} invariant violations"
    )
    for f in pf[:10]:
        print("FAIL", f)
    ok = not cf and not pf
    for r in REQUIRED:
        k = {
            kind: sum(r in x["req"] and x["kind"] == kind for x in c.CASES)
            for kind in ("positive", "failure", "negative")
        }
        print(
            f"trace {r}: {k['positive']} positive, {k['failure']} failure, {k['negative']} negative"
        )
        ok = ok and sum(k.values()) > 0
    rows = mutation_table()
    caught = 0
    for flag, what, mcf, pv in rows:
        found = bool(mcf) or pv > 0
        caught += found
        verdict = "PASS" if found else "FAIL"
        print(f"{verdict} mutation {flag} ({what}): {len(mcf)} cases, {pv} invariant violations")
    print(f"mutations: {caught}/{len(rows)} detected")
    ok = ok and caught == len(rows)
    seeded, seen = seed_control()
    print(f"seed control effective: {seeded} ({seen})")
    current = matrix(rows)
    outs = {run_seeded(s, "--markdown") for s in ("0", "1")}
    same = seeded and outs == {current}
    path = HERE / "case-matrix.md"
    committed = path.read_text(encoding="utf-8") if path.exists() else ""
    print(
        f"determinism: matrix identical under hash seeds 0 and 1: {same}; "
        f"committed case-matrix.md current: {committed == current}"
    )
    ok = ok and same and committed == current
    replays = {run_seeded(s, "--golden") for s in ("0", "1")}
    want = GOLDEN.read_text(encoding="utf-8") if GOLDEN.exists() else ""
    replay_ok = len(replays) == 1 and json.loads(replays.pop()) == json.loads(want or "{}")
    print(
        "golden replay: digests identical under hash seeds 0 and 1 and equal to golden.json: "
        f"{replay_ok}"
    )
    ok = ok and replay_ok
    print(f"WP-015 durable job check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    raise SystemExit(main(sys.argv))
