# SPDX-License-Identifier: AGPL-3.0-only
"""WP-015 hand-written cases (DEV-088). Each case builds its own synthetic run under the given
mutation switches and returns an observation string compared with `expect`. Kinds: "positive"
(the intended path), "failure" (a crash, loss or stall is recovered), "negative" (a refusal or
a limit holds)."""

from __future__ import annotations

from collections.abc import Callable

import job_model as m

CASES: list[dict] = []


def case(cid: str, req: str, kind: str, title: str, expect: str) -> Callable:
    def wrap(fn: Callable[[dict], str]) -> Callable:
        CASES.append(
            {"id": cid, "req": req.split(), "kind": kind, "title": title, "expect": expect}
            | {"fn": fn}
        )
        return fn

    return wrap


def sim(w: dict, workers: int = 2, copies: int = 1) -> m.Sim:
    s = m.Sim(weaken=dict(w), workers=workers)
    s.scheduler_copies = copies
    return s


def hist(s: m.Sim, jid: str) -> str:
    j = s.store.jobs.get(jid)
    if j is None:
        return f"{jid} missing"
    return f"{jid} " + " ".join(f"{st}@{t}" for t, st in j.history)


def results(s: m.Sim) -> str:
    return ",".join(f"{jid}@{t}" for jid, _, t, _ in s.store.results) or "none"


# -- CORE-006 / CORE-007 positive path -------------------------------------------------------


@case(
    "JC-01",
    "CORE-006 CORE-007",
    "positive",
    "On-demand job: queued, claimed, one result",
    "J1 queued@0 running@0 succeeded@2; results J1@2",
)
def jc01(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1")
    s.run(20)
    return f"{hist(s, 'J1')}; results {results(s)}"


@case(
    "JC-02",
    "CORE-007",
    "positive",
    "On-demand deduplication: the same key while the job is live returns the same job",
    "created J1; existing J1; jobs 1; results J1@2",
)
def jc02(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1")
    s.at(1, "submit", "a.example", "k1")
    s.run(20)
    answers = "; ".join(f"{a} {j}" for _, op, _, a, j in s.log if op == "submit")
    return f"{answers}; jobs {len(s.store.jobs)}; results {results(s)}"


# -- crash, loss, duplicate and stale workers (CORE-007, RSK-024) -----------------------------


@case(
    "JC-03",
    "CORE-007 RSK-024",
    "failure",
    "Worker crash before the result commit: the lease expires, the job is retried, one result",
    "J1 queued@0 running@0 queued@4 running@8 succeeded@11; attempts 2; results J1@11",
)
def jc03(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 3})
    s.at(1, "crash", "W1")
    s.run(30)
    return f"{hist(s, 'J1')}; attempts {s.store.jobs['J1'].attempts}; results {results(s)}"


@case(
    "JC-04",
    "CORE-007 RSK-024",
    "failure",
    "Worker crash after the result commit, before the acknowledgement: the message is "
    "redelivered, the claim is refused, no second run",
    "J1 queued@0 running@0 succeeded@2; starts 1; results J1@2",
)
def jc04(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1")
    s.at(0, "crash_after_commit", "W1")
    s.run(20)
    return f"{hist(s, 'J1')}; starts {len(s.store.starts)}; results {results(s)}"


@case(
    "JC-05",
    "CORE-007 RSK-024",
    "failure",
    "Duplicate delivery: two workers receive the same job; only one claim succeeds",
    "starts 1; results J1@3",
)
def jc05(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 3})
    s.at(0, "duplicate")
    s.run(20)
    return f"starts {len(s.store.starts)}; results {results(s)}"


@case(
    "JC-06",
    "CORE-007 RSK-024",
    "failure",
    "Broker loss: every message is gone; the reconciler re-sends wake-ups from the store",
    "J1 queued@0 running@4 succeeded@6; results J1@6",
)
def jc06(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1")
    s.at(0, "broker_loss")
    s.run(20)
    return f"{hist(s, 'J1')}; results {results(s)}"


@case(
    "JC-07",
    "CORE-007 RSK-024",
    "failure",
    "Lease expiry and stale worker return: the paused worker's renewal and commit are refused; "
    "the new holder publishes the only result",
    "J1 queued@0 running@0 queued@4 running@8 succeeded@11; results J1@11 token 2; "
    "stale commits 0; W1 abandoned",
)
def jc07(w: dict) -> str:
    s = sim(w, workers=2)
    s.at(0, "submit", "a.example", "k1", {"work": 3})
    s.at(1, "stall", "W1", 9)
    s.run(30)
    tokens = ",".join(str(k) for _, _, _, k in s.store.results)
    stale = [e for e in s.store.events if e[0] == "job.commit_refused"]
    w1 = s.pool[0]
    return (
        f"{hist(s, 'J1')}; results {results(s)} token {tokens}; stale commits {len(stale)}; "
        f"W1 {'abandoned' if w1.job is None else 'holding ' + str(w1.job)}"
    )


@case(
    "JC-08",
    "CORE-007 RSK-024",
    "failure",
    "Stalled worker resumes exactly when its lease ends: the lease is half-open, so its "
    "renewal is refused and it abandons the job",
    "renewal refused W1 token 1 at 4; results J1@11",
)
def jc08(w: dict) -> str:
    s = sim(w, workers=2)
    s.at(0, "submit", "a.example", "k1", {"work": 3})
    s.at(1, "stall", "W1", 3)
    s.run(30)
    refused = [e for e in s.store.events if e[0] == "job.renew_refused"]
    shown = ", ".join(f"W1 token {e[3]} at {e[1]}" for e in refused) or "none"
    return f"renewal refused {shown}; results {results(s)}"


# -- J6 retries --------------------------------------------------------------------------------


@case(
    "JC-09",
    "CORE-006 SEC-008",
    "failure",
    "Transient failures retry with exponential backoff and deterministic jitter, then succeed",
    "attempts 3; retry due after 2+2=4, 4+0=4; results J1@14",
)
def jc09(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"plan": ["transient", "transient", "ok"]})
    s.run(40)
    j = s.store.jobs["J1"]
    delays = [nb - t for e, t, _, _, nb in (x for x in s.store.events if x[0] == "job.retry")]
    parts = [
        f"{min(m.BACKOFF_CAP, m.BACKOFF_BASE**n)}+{m.jitter('J1', n, {})}={d}"
        for n, d in enumerate(delays, 1)
    ]
    return f"attempts {j.attempts}; retry due after {', '.join(parts)}; results {results(s)}"


@case(
    "JC-10",
    "CORE-006 SEC-008",
    "negative",
    "Retries are bounded: the third transient failure fails the job; no result, no trigger",
    "J1 failed transient; attempts 3; results none; children 0",
)
def jc10(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"plan": ["transient"], "triggers": ("c.example",)})
    s.run(60)
    j = s.store.jobs["J1"]
    kids = sum(x.origin == "triggered" for x in s.store.jobs.values()) + len(s.store.triggers)
    return (
        f"J1 {j.status} {j.problem}; attempts {j.attempts}; results {results(s)}; children {kids}"
    )


@case(
    "JC-11",
    "CORE-006",
    "negative",
    "A permanent failure is not retried",
    "J1 failed permanent; attempts 1",
)
def jc11(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"plan": ["permanent", "ok"]})
    s.run(30)
    j = s.store.jobs["J1"]
    return f"J1 {j.status} {j.problem}; attempts {j.attempts}"


# -- J7 limits (SEC-008, RSK-027) -------------------------------------------------------------


@case(
    "JC-12",
    "SEC-008 RSK-027",
    "negative",
    "Bounded queue: on-demand submissions beyond the bound are refused explicitly; every "
    "accepted job completes",
    "created 4, queue-full 2; accepted succeeded 4/4",
)
def jc12(w: dict) -> str:
    s = sim(w, workers=0)
    for i in range(6):
        s.at(0, "submit", f"t{i}.example", f"k{i}")
    s.run(1)
    s.pool = [m.Worker("W1"), m.Worker("W2")]
    s.run(60)
    answers = [a for t, op, _, a, _ in s.log if op == "submit" and t == 0]
    done = sum(j.status == "succeeded" for j in s.store.jobs.values())
    return (
        f"created {answers.count('created')}, queue-full {answers.count('queue-full')}; "
        f"accepted succeeded {done}/{len(s.store.jobs)}"
    )


@case(
    "JC-13",
    "SEC-008 RSK-027",
    "negative",
    "Concurrency bound: three idle workers, three jobs, at most two run at once",
    "max active 2; all succeeded",
)
def jc13(w: dict) -> str:
    s = sim(w, workers=3)
    for i in range(3):
        s.at(0, "submit", f"t{i}.example", f"k{i}", {"work": 4})
    s.run(30)
    peak = max(a for _, a, _ in s.trace)
    ok = all(j.status == "succeeded" for j in s.store.jobs.values())
    return f"max active {peak}; {'all succeeded' if ok else 'not all succeeded'}"


@case(
    "JC-14",
    "SEC-008 RSK-027",
    "negative",
    "Per-target rate: at most two starts per target in ten ticks; the third waits",
    "starts on a.example at 0,1,10",
)
def jc14(w: dict) -> str:
    s = sim(w, workers=2)
    for i in range(3):
        s.at(i, "submit", "a.example", f"k{i}", {"work": 1})
    s.run(40)
    starts = ",".join(str(t) for t, _, tg in s.store.starts if tg == "a.example")
    return f"starts on a.example at {starts}"


# -- J8 schedules (CORE-006) ------------------------------------------------------------------


def _scheduled(w: dict, copies: int = 1, outage: tuple[int, int] | None = None) -> m.Sim:
    s = sim(w, copies=copies)
    s.schedules = [m.Schedule("S1", "b.example", 5, 0), m.Schedule("S2", "c.example", 5, 0)]
    if outage:
        for c in range(copies):
            s.at(outage[0], "scheduler_down", c)
            s.at(outage[1], "scheduler_up", c)
    return s


def _slots(s: m.Sim, sid: str) -> str:
    created = [
        (t, d.split(":")[1])
        for t, op, d, a, _, *_ in s.log
        if op == "schedule" and a == "created" and d.startswith(sid)
    ]
    return ",".join(f"{slot}@{t}" for t, slot in created)


@case(
    "JC-15",
    "CORE-006",
    "positive",
    "Scheduled checks: one job per due slot, started at slot time plus deterministic jitter",
    "S1 slots 0@0,1@5,2@10; starts at slot + jitter: yes",
)
def jc15(w: dict) -> str:
    s = _scheduled(w)
    s.run(12)
    ok = all(
        j.not_before
        == int(j.dedup.split(":")[1]) * 5
        + m.jitter(j.dedup.split(":")[0], int(j.dedup.split(":")[1]), {})
        for j in s.store.jobs.values()
    )
    return f"S1 slots {_slots(s, 'S1')}; starts at slot + jitter: {'yes' if ok else 'no'}"


@case(
    "JC-16",
    "CORE-006 RSK-024",
    "failure",
    "Schedule reconciliation: after a scheduler outage of four slots only the latest due slot "
    "runs (one catch-up job), then the cadence resumes",
    "S1 slots 0@0,5@25,6@30",
)
def jc16(w: dict) -> str:
    s = _scheduled(w, outage=(1, 25))
    s.run(32)
    return f"S1 slots {_slots(s, 'S1')}"


@case(
    "JC-17",
    "CORE-006 CORE-007 RSK-024",
    "failure",
    "Two scheduler copies (failover overlap) create each slot once",
    "jobs per slot 1; S1 slots 0@0,1@5,2@10",
)
def jc17(w: dict) -> str:
    s = _scheduled(w, copies=2)
    s.run(12)
    per = {}
    for j in s.store.jobs.values():
        per[j.dedup] = per.get(j.dedup, 0) + 1
    return f"jobs per slot {max(per.values())}; S1 slots {_slots(s, 'S1')}"


@case(
    "JC-18",
    "CORE-006 SEC-008",
    "negative",
    "A full queue leaves the slot due; it is submitted once room returns",
    "S1:0 queue-full at 0; S1:0 created at 1",
)
def jc18(w: dict) -> str:
    s = sim(w, workers=0)
    s.schedules = [m.Schedule("S1", "b.example", 50, 0)]
    for i in range(4):
        s.store.submit(0, f"t{i}.example", f"k{i}")
    s.at(1, "cancel", "J1")
    s.run(2)
    rows = [f"{x[2]} {x[3]} at {x[0]}" for x in s.log if x[1] == "schedule"]
    return "; ".join(dict.fromkeys(rows))


# -- J9 dependency triggers -------------------------------------------------------------------


@case(
    "JC-19",
    "CORE-006 CORE-007",
    "positive",
    "Dependency trigger: a successful parent creates each child once, even when the parent's "
    "worker crashes after the commit and the message is redelivered",
    "children dep:J1:c.example x1; child succeeded",
)
def jc19(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"triggers": ("c.example",)})
    s.at(0, "crash_after_commit", "W1")
    s.run(30)
    kids = [j for j in s.store.jobs.values() if j.origin == "triggered"]
    names = ",".join(sorted({f"{k.dedup} x{sum(x.dedup == k.dedup for x in kids)}" for k in kids}))
    ok = all(k.status == "succeeded" for k in kids)
    return f"children {names or 'none'}; child {'succeeded' if kids and ok else 'missing'}"


@case(
    "JC-20",
    "CORE-006 CORE-007 SEC-008",
    "failure",
    "Trigger rows are durable: with the queue full the child waits and is admitted later",
    "trigger pending at 2; child created at 4",
)
def jc20(w: dict) -> str:
    s = sim(w, workers=1)
    s.at(0, "submit", "a.example", "k0", {"triggers": ("c.example",)})
    for i in range(1, 5):
        s.at(1, "submit", f"t{i}.example", f"k{i}", {"work": 30})
    s.run(3)
    pending = "pending at 2" if s.store.triggers else "not pending"
    s.at(4, "cancel", "J2")
    s.run(5)
    s.events.clear()
    kids = [j for j in s.store.jobs.values() if j.origin == "triggered"]
    return f"trigger {pending}; child created at {kids[0].created if kids else '-'}"


@case(
    "JC-21",
    "CORE-006",
    "negative",
    "No trigger on cancellation",
    "J1 cancelled; children 0",
)
def jc21(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 5, "triggers": ("c.example",)})
    s.at(2, "cancel", "J1")
    s.run(30)
    kids = sum(x.origin == "triggered" for x in s.store.jobs.values()) + len(s.store.triggers)
    return f"J1 {s.store.jobs['J1'].status}; children {kids}"


# -- J10 cancellation (ADR-014) and J4 scope recheck --------------------------------------------


@case(
    "JC-22",
    "CORE-007",
    "negative",
    "ADR-014 cancellation table: queued, running, cancelling, cancelled, succeeded",
    "202 cancelled; 202 cancelling; 202 cancelling; 202 cancelled; 409 job-finished",
)
def jc22(w: dict) -> str:
    s = sim(w, workers=1)
    s.at(0, "submit", "a.example", "k1", {"work": 6})
    s.at(0, "submit", "b.example", "k2")
    s.at(0, "submit", "c.example", "k3", {"work": 1})
    s.at(1, "cancel", "J2")  # queued (one worker busy with J1)
    s.at(2, "cancel", "J1")  # running
    s.at(2, "cancel", "J1")  # cancelling
    s.at(5, "cancel", "J1")  # cancelled
    s.at(20, "cancel", "J3")  # succeeded
    s.run(25)
    return "; ".join(a for _, op, _, a in (x[:4] for x in s.log if x[1] == "cancel"))


@case(
    "JC-23",
    "CORE-007 RSK-024",
    "negative",
    "Cancellation during the run: the worker sees it at its next renewal (the same tick); "
    "no result",
    "J1 cancelling@2 cancelled@2; results none",
)
def jc23(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 5})
    s.at(2, "cancel", "J1")
    s.run(30)
    h = " ".join(f"{st}@{t}" for t, st in s.store.jobs["J1"].history if st.startswith("cancel"))
    return f"J1 {h}; results {results(s)}"


@case(
    "JC-24",
    "CORE-007 RSK-024",
    "negative",
    "Cancellation while the worker is stalled: cancelled by the next reconciliation without "
    "the worker (F-090 stop bound); the stale return publishes nothing",
    "J1 cancelling@2 cancelled@2; results none; stale commits 0",
)
def jc24(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 3})
    s.at(1, "stall", "W1", 6)
    s.at(2, "cancel", "J1")
    s.run(30)
    h = " ".join(f"{st}@{t}" for t, st in s.store.jobs["J1"].history if st.startswith("cancel"))
    stale = [e for e in s.store.events if e[0] == "job.commit_refused"]
    return f"J1 {h}; results {results(s)}; stale commits {len(stale)}"


@case(
    "JC-25",
    "CORE-007 SEC-008",
    "negative",
    "Cancellation request in the tick of the final commit: the stop check before that tick of "
    "work sees it; no result",
    "J1 cancelled; results none",
)
def jc25(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 2})
    s.at(2, "cancel", "J1")
    s.run(20)
    return f"J1 {s.store.jobs['J1'].status}; results {results(s)}"


@case(
    "JC-26",
    "CORE-007 RSK-027",
    "negative",
    "Scope revoked while queued: refused at the claim, failed scope-stopped, never started",
    "J1 failed scope-stopped; starts 0; results none",
)
def jc26(w: dict) -> str:
    s = sim(w, workers=0)
    s.at(0, "submit", "a.example", "k1")
    s.at(1, "revoke", "a.example")
    s.run(2)
    s.pool = [m.Worker("W1")]
    s.run(20)
    j = s.store.jobs["J1"]
    return f"J1 {j.status} {j.problem}; starts {len(s.store.starts)}; results {results(s)}"


@case(
    "JC-27",
    "CORE-007 RSK-027",
    "negative",
    "Scope revoked during the run: the next stop check ends the job; no result",
    "J1 failed scope-stopped; results none",
)
def jc27(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 3})
    s.at(2, "revoke", "a.example")
    s.run(20)
    j = s.store.jobs["J1"]
    return f"J1 {j.status} {j.problem}; results {results(s)}"


@case(
    "JC-28",
    "CORE-007 RSK-024",
    "failure",
    "Stale worker returns on its final tick: its stop check (renewal) is fenced and refused "
    "before any work; the new holder publishes the only result",
    "renewal refused token 1 at 10; commits refused 0; results J1@12 token 2",
)
def jc28(w: dict) -> str:
    s = sim(w, workers=2)
    s.at(0, "submit", "a.example", "k1", {"work": 2})
    s.at(2, "stall", "W1", 8)
    s.run(30)
    renew = [e for e in s.store.events if e[0] == "job.renew_refused"]
    shown = ", ".join(f"token {e[3]} at {e[1]}" for e in renew) or "none"
    commits = [e for e in s.store.events if e[0] == "job.commit_refused"]
    tokens = ",".join(str(k) for _, _, _, k in s.store.results)
    return (
        f"renewal refused {shown}; commits refused {len(commits)}; results {results(s)} "
        f"token {tokens}"
    )


# -- DEV-090 (COORD-20261224-PO-007): F-089 reserved capacity, F-090 bounded stop ---------------


def _full_store(w: dict) -> tuple[m.Store, int, list[str]]:
    """F-089 reproduction (PO-007): submit and claim one job at tick 0, then fill the queue."""
    st = m.Store(dict(w))
    st.submit(0, "a.example", "k0")
    token = st.claim("J1", 0)
    answers = [st.submit(0, f"t{i}.example", f"k{i}")[0] for i in range(1, 5)]
    return st, token or 0, answers


@case(
    "JC-29",
    "SEC-008 RSK-027 CORE-007",
    "negative",
    "F-089: a transient commit of a running job while the queue is full returns it to its "
    "reserved slot; the queue never exceeds the bound",
    "submissions created,created,created,queue-full; commit retry; queued 4/4; unfinished 4",
)
def jc29(w: dict) -> str:
    st, token, answers = _full_store(w)
    st.jobs["J1"].plan = ["transient", "ok"]
    answer = st.commit("J1", token, 1, "transient")
    return (
        f"submissions {','.join(answers)}; commit {answer}; queued {st.queued()}/"
        f"{m.QUEUE_BOUND}; unfinished {st.unfinished()}"
    )


@case(
    "JC-30",
    "SEC-008 RSK-027 CORE-007",
    "negative",
    "F-089: a lease expiring at LEASE while the queue is full is returned to its reserved slot; "
    "the queue never exceeds the bound",
    "submissions created,created,created,queue-full; J1 queued lease-expired; queued 4/4",
)
def jc30(w: dict) -> str:
    st, _token, answers = _full_store(w)
    st.reconcile(m.LEASE, m.Broker())
    j = st.jobs["J1"]
    return (
        f"submissions {','.join(answers)}; J1 {j.status} {j.problem}; queued {st.queued()}/"
        f"{m.QUEUE_BOUND}"
    )


@case(
    "JC-31",
    "CORE-007 RSK-024",
    "negative",
    "Commit fencing in the commit transaction itself: a superseded token is refused, the "
    "current holder commits the only result",
    "old token stale; new token succeeded; results J1 token 2",
)
def jc31(w: dict) -> str:
    st = m.Store(dict(w))
    st.submit(0, "a.example", "k1")
    old = st.claim("J1", 0) or 0
    st.reconcile(m.LEASE, m.Broker())  # lease expired: back to the queue (attempt spent)
    new = st.claim("J1", st.jobs["J1"].not_before) or 0
    a = st.commit("J1", old, st.jobs["J1"].not_before + 1, "ok")
    b = st.commit("J1", new, st.jobs["J1"].not_before + 1, "ok")
    tokens = ",".join(str(k) for _, _, _, k in st.results)
    return f"old token {a}; new token {b}; results J1 token {tokens}"


@case(
    "JC-32",
    "CORE-007 SEC-008 RSK-027",
    "negative",
    "F-090 (PO-007 reproduction): 30 ticks of work claimed at 0, scope revoked at 1, renewals "
    "at 1 to 15: the first renewal stops the job, later ones are refused, no result",
    "renew@1 scope-stopped; renew@2..15 stale x14; J1 failed scope-stopped@1; commit@16 stale; "
    "results none",
)
def jc32(w: dict) -> str:
    st = m.Store(dict(w))
    st.submit(0, "a.example", "k1", work=30)
    token = st.claim("J1", 0) or 0
    st.revoked["a.example"] = 1
    answers = [st.renew("J1", token, t) for t in range(1, 16)]
    rest = set(answers[1:])
    commit = st.commit("J1", token, 16, "ok")
    j = st.jobs["J1"]
    end = next((t for t, x in j.history if x in m.TERMINAL), None)
    return (
        f"renew@1 {answers[0]}; renew@2..15 {'/'.join(sorted(rest))} x{len(answers) - 1}; "
        f"J1 {j.status} {j.problem}@{end}; commit@16 {commit}; "
        f"results {','.join(r[0] for r in st.results) or 'none'}"
    )


@case(
    "JC-33",
    "CORE-007 SEC-008 RSK-027",
    "failure",
    "F-090: revocation while the holder is stalled: the reconciler stops the job without the "
    "worker within STOP_BOUND; no work after the revocation; the returning worker is refused",
    "J1 failed scope-stopped@4; work after revoke 0; renewal refused at 9; results none",
)
def jc33(w: dict) -> str:
    s = sim(w, workers=1)
    s.at(0, "submit", "a.example", "k1", {"work": 12})
    s.at(2, "stall", "W1", 7)
    s.at(3, "revoke", "a.example")
    s.run(30)
    j = s.store.jobs["J1"]
    end = next((t for t, x in j.history if x in m.TERMINAL), None)
    work = [e for e in s.store.events if e[0] == "job.work" and e[1] >= 3]
    refused = ",".join(str(e[1]) for e in s.store.events if e[0] == "job.renew_refused")
    return (
        f"J1 {j.status} {j.problem}@{end}; work after revoke {len(work)}; "
        f"renewal refused at {refused or 'none'}; results {results(s)}"
    )


@case(
    "JC-34",
    "CORE-007 SEC-008",
    "negative",
    "Race: cancellation lands after the last stop check and before the commit transaction; "
    "the commit recheck refuses the result",
    "commit cancelled; J1 cancelled; results none",
)
def jc34(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 2})
    s.race(2, "J1", "cancel", "J1")
    s.run(20)
    j = s.store.jobs["J1"]
    seen = (
        "cancelled" if any(e[0] == "job.cancelled" and e[1] == 2 for e in s.store.events) else "?"
    )
    return f"commit {seen}; J1 {j.status}; results {results(s)}"


@case(
    "JC-35",
    "CORE-007 SEC-008 RSK-027",
    "negative",
    "Race: scope revoked after the last stop check and before the commit transaction; the "
    "commit recheck refuses the result",
    "J1 failed scope-stopped; results none",
)
def jc35(w: dict) -> str:
    s = sim(w)
    s.at(0, "submit", "a.example", "k1", {"work": 2})
    s.race(2, "J1", "revoke", "a.example")
    s.run(20)
    j = s.store.jobs["J1"]
    return f"J1 {j.status} {j.problem}; results {results(s)}"


@case(
    "JC-36",
    "CORE-006 SEC-008 RSK-027",
    "failure",
    "Backpressure with repeated triggers: parents succeed while the queue is full; their "
    "trigger rows wait durably and each child is admitted exactly once",
    "children 4 (one per trigger); trigger rows left 0; max queued 4; all terminal",
)
def jc36(w: dict) -> str:
    s = sim(w, workers=2)
    for i in range(4):
        s.at(0, "submit", f"p{i}.example", f"p{i}", {"work": 3, "triggers": (f"c{i}.example",)})
    for t in range(1, 12):
        s.at(t, "submit", f"x{t}.example", f"x{t}")
    s.at(4, "duplicate")
    s.run(120)
    kids = sum(j.origin == "triggered" for j in s.store.jobs.values())
    peak = max(q for _, _, q in s.trace)
    done = all(j.status in m.TERMINAL for j in s.store.jobs.values())
    return (
        f"children {kids} (one per trigger); trigger rows left {len(s.store.triggers)}; "
        f"max queued {peak}; {'all terminal' if done else 'not all terminal'}"
    )
