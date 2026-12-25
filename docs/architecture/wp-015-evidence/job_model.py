# SPDX-License-Identifier: AGPL-3.0-only
"""WP-015 reference model: durable jobs and adaptive scheduling (CORE-006, CORE-007, SEC-008;
RSK-024, RSK-027). Offline design aid for COORD-20261224-PO-003 (DEV-088), corrected for
COORD-20261224-PO-007 F-089 and F-090 (DEV-090). Standard library only.

Not product code. Nothing here opens a socket or starts a process: the job store stands for
PostgreSQL tables changed in single transactions (ADR-001, ADR-005), the broker is a list of
messages that can be lost, duplicated or redelivered, workers are state machines that can
crash, stall and restart, time is an integer clock and every target is a reserved example name.
The WP-014 scope guard is a synthetic outcome (`World.revoked`), as PO-003 allows.

Rules (numbered as in WP-015-durable-jobs-design.md section 3):
- J1 durable intent: a job exists once its row is committed; the broker only carries wake-up
  messages. Admission is explicit and reserves capacity (F-089, DEV-090): a submission is
  accepted only while fewer than QUEUE_BOUND accepted jobs are unfinished (queued, running or
  cancelling), so a running job keeps its queue slot for its retry or lease-expiry return and the
  queue can never exceed QUEUE_BOUND. Otherwise it is refused ("queue-full") and nothing is
  stored; schedule slots and trigger rows stay durable and due (backpressure). An accepted job
  is never lost.
- J2 deduplication: every job has a dedup key (on demand: the caller's key; scheduled:
  schedule and slot; triggered: parent and child). A second submission with a live or
  succeeded key returns the existing job; at most one result per job and per key.
- J3 leases with fencing: a worker claims a queued job in one transaction (status running,
  lease token + 1, lease until now + LEASE), renews it before every tick of work and commits
  the result only if its token is current and the lease unexpired. A stale worker's renewal or
  commit is refused and it abandons the work. The renewal is also a stop check (F-090): it
  re-reads the cancellation request and the scope guard and ends the job (cancelled, or failed
  "scope-stopped") instead of extending the lease, so no tick of work starts after a
  cancellation or revocation is visible.
- J4 commit rechecks (WP-014 D-9, ADR-014 cancellation): the commit transaction re-reads the
  cancellation request and the scope guard; either refuses the result (cancelled, or failed
  with "scope-stopped") and nothing is published.
- J5 reconciliation: every RECONCILE ticks the reconciler (any worker's housekeeping) first
  stops, independently of any worker's renewal (F-090), every unfinished job whose target's
  scope is revoked (failed "scope-stopped") and every cancelling job (cancelled), then re-sends
  a wake-up for queued jobs not dispatched for REDISPATCH ticks, returns expired leases to the
  queue (an attempt is spent; the slot is reserved) or cancels them when cancellation was
  requested, and admits durable trigger rows while admission accepts them.
- J6 retries: a transient failure or an expired lease retries with exponential backoff (base
  BACKOFF_BASE, cap BACKOFF_CAP) plus a deterministic jitter below JITTER, at most
  MAX_ATTEMPTS attempts; then failed. A permanent failure is failed at once.
- J7 limits (SEC-008, RSK-027): at most CONCURRENCY jobs running, at most RATE starts per
  target within RATE_WINDOW ticks, at most QUEUE_BOUND unfinished accepted jobs (so at most
  QUEUE_BOUND queued at any time, retries included); claims that would exceed a limit leave the
  job queued.
- J8 schedules: a schedule submits only its latest due slot (missed slots coalesce into one
  catch-up job) with a deterministic jitter; the slot's dedup key makes concurrent or
  repeated scheduler ticks harmless. A full queue leaves the slot due.
- J9 dependency triggers: a successful commit writes its trigger rows in the same transaction;
  they are admitted (deduplicated) by the reconciler, never on failure or cancellation.
- J10 cancellation (ADR-014 table): queued -> cancelled; running -> cancelling, then cancelled
  by the worker's next stop check or at the latest by the next reconciliation (within
  RECONCILE ticks, whether or not the worker renews); cancelling and cancelled unchanged;
  succeeded and failed answer "job-finished".
- Stop bound (F-090): a revoked target's queued and running jobs, and a cancelled running job,
  are terminal in the store within STOP_BOUND ticks; no tick of work starts at or after the
  tick the request becomes visible; any later renewal or commit of the old holder is refused.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

LEASE = 4  # ticks a claim or renewal is valid
RECONCILE = 2  # reconciler period
REDISPATCH = 3  # ticks before a queued job gets another wake-up message
QUEUE_BOUND = 4  # queued jobs
CONCURRENCY = 2  # running or cancelling jobs
RATE, RATE_WINDOW = 2, 10  # starts per target per window
MAX_ATTEMPTS = 3
BACKOFF_BASE, BACKOFF_CAP, JITTER = 2, 16, 3
RESTART = 2  # ticks until a crashed worker process is running again
STOP_BOUND = RECONCILE  # ticks until a revoked or cancelled job is terminal in the store
TERMINAL = ("succeeded", "failed", "cancelled")

MUTATIONS: dict[str, str] = {
    "no_fencing": "J3: commit accepts a stale token or an expired lease",
    "broker_authoritative": "J1/J5: no re-dispatch; the broker message is the only record",
    "no_lease_expiry": "J5: expired leases are never returned to the queue",
    "no_dedup": "J2: submissions do not check the dedup key",
    "catch_up_all": "J8: every missed schedule slot is submitted after an outage",
    "no_cancel_recheck": "J4: the commit ignores a cancellation request",
    "no_scope_recheck": "J4: the commit ignores the scope guard",
    "unbounded_retry": "J6: no attempt limit",
    "no_backoff": "J6: a retry is due at once",
    "no_jitter": "J6/J8: no jitter on retries and schedules",
    "unbounded_queue": "J1/J7: on-demand submissions are never refused",
    "no_concurrency_limit": "J7: claims ignore the running bound",
    "no_rate_limit": "J7: claims ignore the per-target rate",
    "trigger_on_failure": "J9: dependants are triggered by failure and cancellation too",
    "trigger_not_durable": "J9: triggers are submitted directly and lost when the queue is full",
    "redelivery_reexecutes": "J3: a claim does not check that the job is still queued",
    "ack_before_commit_lost": "J1: a worker crash after claim loses the job (no lease expiry)",
    # DEV-090 (COORD-20261224-PO-007): the DEV-088 behaviour behind F-089 and F-090
    "no_reservation": "J1/J7 (F-089): admission counts only queued jobs; retries can overfill",
    "no_renew_stop": "J3 (F-090): a renewal ignores the scope guard; a revoked job keeps running",
    "no_reconcile_stop": "J5/J10 (F-090): no store-side stop; only renewals and commits stop jobs",
}
LEGACY = ("no_reservation", "no_renew_stop", "no_reconcile_stop")  # DEV-088 behaviour


def jitter(key: str, n: int, weaken: dict) -> int:
    """Deterministic jitter in [0, JITTER): independent of PYTHONHASHSEED and of the clock."""
    if weaken.get("no_jitter"):
        return 0
    return int(hashlib.sha256(f"{key}:{n}".encode()).hexdigest(), 16) % JITTER


def backoff(job_id: str, attempts: int, weaken: dict) -> int:
    if weaken.get("no_backoff"):
        return 0
    return min(BACKOFF_CAP, BACKOFF_BASE**attempts) + jitter(job_id, attempts, weaken)


@dataclass
class Job:
    id: str
    target: str
    dedup: str
    origin: str  # on-demand, scheduled, triggered
    work: int  # ticks of work per attempt
    plan: list[str]  # outcome per attempt: ok, transient, permanent
    triggers: tuple[str, ...] = ()  # child targets triggered on success
    status: str = "queued"
    problem: str = ""
    attempts: int = 0
    not_before: int = 0
    token: int = 0
    lease_until: int = -1
    cancel_requested: bool = False
    dispatched_at: int = -(10**6)
    created: int = 0
    due: int = 0  # first not_before (slot time plus jitter for scheduled jobs)
    history: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class Store:
    """The authoritative job store; every public method is one transaction."""

    weaken: dict
    jobs: dict[str, Job] = field(default_factory=dict)
    by_dedup: dict[str, str] = field(default_factory=dict)
    results: list[tuple[str, str, int, int]] = field(default_factory=list)  # job, key, t, token
    triggers: list[tuple[str, str, str]] = field(default_factory=list)  # dedup, target, parent
    starts: list[tuple[int, str, str]] = field(default_factory=list)  # t, job, target
    revoked: dict[str, int] = field(default_factory=dict)  # target -> time scope ended
    events: list[tuple] = field(default_factory=list)
    seq: int = 0

    # -- J1, J2 admission ----------------------------------------------------------------------
    def queued(self) -> int:
        return sum(j.status == "queued" for j in self.jobs.values())

    def unfinished(self) -> int:
        """Accepted jobs holding a queue slot (J1/J7): queued, running or cancelling."""
        return sum(j.status not in TERMINAL for j in self.jobs.values())

    def full(self) -> bool:
        used = self.queued() if self.weaken.get("no_reservation") else self.unfinished()
        return used >= QUEUE_BOUND

    def submit(
        self,
        t: int,
        target: str,
        dedup: str,
        origin: str = "on-demand",
        work: int = 2,
        plan: list[str] | None = None,
        triggers: tuple[str, ...] = (),
        not_before: int = 0,
    ) -> tuple[str, str]:
        """-> (answer, job id): created, existing (dedup) or queue-full."""
        if not self.weaken.get("no_dedup") and dedup in self.by_dedup:
            old = self.jobs[self.by_dedup[dedup]]
            if old.status not in ("failed", "cancelled"):
                return "existing", old.id
        if self.full() and not (self.weaken.get("unbounded_queue") and origin == "on-demand"):
            self.events.append(("job.refused", t, dedup, "queue-full"))
            return "queue-full", ""
        self.seq += 1
        jid = f"J{self.seq}"
        job = Job(jid, target, dedup, origin, work, list(plan or ["ok"]), triggers)
        job.created, job.not_before = t, max(t, not_before)
        job.due = job.not_before
        job.history.append((t, "queued"))
        self.jobs[jid] = job
        self.by_dedup[dedup] = jid
        self.events.append(("job.created", t, jid, origin))
        return "created", jid

    # -- J3 leases -----------------------------------------------------------------------------
    def scope_ok(self, target: str, t: int) -> bool:
        return target not in self.revoked or t < self.revoked[target]

    def active(self) -> int:
        return sum(j.status in ("running", "cancelling") for j in self.jobs.values())

    def claim(self, jid: str, t: int) -> int | None:
        """A worker takes a job: -> lease token, or None (the message is simply dropped)."""
        j = self.jobs.get(jid)
        if j is None:
            return None
        if j.status != "queued" and not (
            self.weaken.get("redelivery_reexecutes") and j.status == "succeeded"
        ):
            return None
        if t < j.not_before:
            return None
        if self.active() >= CONCURRENCY and not self.weaken.get("no_concurrency_limit"):
            return None
        recent = [s for s in self.starts if s[2] == j.target and s[0] > t - RATE_WINDOW]
        if len(recent) >= RATE and not self.weaken.get("no_rate_limit"):
            return None
        if not self.scope_ok(j.target, t):  # WP-014 guard at start
            self._end(j, t, "failed", "scope-stopped")
            return None
        j.status, j.attempts, j.token = "running", j.attempts + 1, j.token + 1
        j.lease_until = t + LEASE
        j.history.append((t, "running"))
        self.starts.append((t, jid, j.target))
        self.events.append(("job.started", t, jid, j.attempts, j.token))
        return j.token

    def valid(self, j: Job, token: int, t: int) -> bool:
        return self.weaken.get("no_fencing") or (j.token == token and t < j.lease_until)

    def renew(self, jid: str, token: int, t: int) -> str:
        """-> continue, cancel (stop and acknowledge) or stale (abandon)."""
        j = self.jobs[jid]
        if j.status not in ("running", "cancelling") or not self.valid(j, token, t):
            self.events.append(("job.renew_refused", t, jid, token))
            return "stale"
        if j.cancel_requested:
            self._end(j, t, "cancelled", "")
            return "cancel"
        if not self.scope_ok(j.target, t) and not self.weaken.get("no_renew_stop"):
            self._end(j, t, "failed", "scope-stopped")
            return "scope-stopped"
        j.lease_until = t + LEASE
        self.events.append(("job.renewed", t, jid, token))
        return "continue"

    # -- J4 commit -----------------------------------------------------------------------------
    def commit(self, jid: str, token: int, t: int, outcome: str) -> str:
        j = self.jobs[jid]
        if j.status not in ("running", "cancelling") or not self.valid(j, token, t):
            self.events.append(("job.commit_refused", t, jid, token, "stale"))
            return "stale"
        if j.cancel_requested and not self.weaken.get("no_cancel_recheck"):
            self._end(j, t, "cancelled", "")
            return "cancelled"
        if not self.scope_ok(j.target, t) and not self.weaken.get("no_scope_recheck"):
            self._end(j, t, "failed", "scope-stopped")
            return "scope-stopped"
        if outcome == "ok":
            self.results.append((jid, j.dedup, t, token))
            self._end(j, t, "succeeded", "")
            for child in j.triggers:
                self._trigger(t, f"dep:{jid}:{child}", child, jid)
            return "succeeded"
        if outcome == "transient" and (
            j.attempts < MAX_ATTEMPTS or self.weaken.get("unbounded_retry")
        ):
            self._retry(j, t, "transient")
            return "retry"
        self._end(j, t, "failed", outcome)
        if self.weaken.get("trigger_on_failure"):
            for child in j.triggers:
                self._trigger(t, f"dep:{jid}:{child}", child, jid)
        return "failed"

    def _trigger(self, t: int, dedup: str, target: str, parent: str) -> None:
        if self.weaken.get("trigger_not_durable"):
            self.submit(t, target, dedup, "triggered")
        else:
            self.triggers.append((dedup, target, parent))

    def _retry(self, j: Job, t: int, why: str) -> None:
        j.status, j.problem = "queued", why
        j.not_before = t + backoff(j.id, j.attempts, self.weaken)
        j.lease_until = -1
        j.history.append((t, "queued"))
        self.events.append(("job.retry", t, j.id, j.attempts, j.not_before))

    def _end(self, j: Job, t: int, status: str, problem: str) -> None:
        j.status, j.problem, j.lease_until = status, problem, -1
        j.history.append((t, status))
        self.events.append((f"job.{status}", t, j.id, problem))
        if self.weaken.get("trigger_on_failure") and status == "cancelled":
            for child in j.triggers:
                self._trigger(t, f"dep:{j.id}:{child}", child, j.id)

    # -- J10 cancellation ----------------------------------------------------------------------
    def cancel(self, jid: str, t: int) -> str:
        """ADR-014: -> 202 with the resulting state, or 409 job-finished."""
        j = self.jobs.get(jid)
        if j is None:
            return "404 not-found"
        if j.status == "queued":
            self._end(j, t, "cancelled", "")
            return "202 cancelled"
        if j.status == "running":
            j.cancel_requested, j.status = True, "cancelling"
            j.history.append((t, "cancelling"))
            return "202 cancelling"
        if j.status in ("cancelling", "cancelled"):
            return f"202 {j.status}"
        return "409 job-finished"

    # -- J5 reconciliation ---------------------------------------------------------------------
    def reconcile(self, t: int, broker: Broker) -> None:
        w = self.weaken
        if not w.get("no_reconcile_stop"):  # F-090: stop checks independent of renewal
            for j in sorted(self.jobs.values(), key=lambda x: x.id):
                if j.status in TERMINAL:
                    continue
                if j.status == "cancelling":
                    self._end(j, t, "cancelled", "")
                elif not self.scope_ok(j.target, t):
                    self._end(j, t, "failed", "scope-stopped")
        if not w.get("no_lease_expiry") and not w.get("ack_before_commit_lost"):
            for j in sorted(self.jobs.values(), key=lambda x: x.id):
                if j.status in ("running", "cancelling") and j.lease_until <= t:
                    self.events.append(("job.lease_expired", t, j.id, j.token))
                    if j.cancel_requested:
                        self._end(j, t, "cancelled", "")
                    elif j.attempts < MAX_ATTEMPTS or w.get("unbounded_retry"):
                        self._retry(j, t, "lease-expired")
                    else:
                        self._end(j, t, "failed", "lease-expired")
        for dedup, target, _parent in list(self.triggers):
            if self.submit(t, target, dedup, "triggered")[0] == "queue-full":
                break  # the row stays: admitted at a later reconciliation
            self.triggers.remove((dedup, target, _parent))
        if w.get("broker_authoritative"):
            return
        for j in sorted(self.jobs.values(), key=lambda x: x.id):
            if j.status == "queued" and t >= j.not_before and t - j.dispatched_at >= REDISPATCH:
                j.dispatched_at = t
                broker.send(j.id)


@dataclass
class Broker:
    """Non-authoritative wake-up channel. Messages can be lost (all at once), duplicated or
    redelivered when the worker holding them crashes before acknowledging."""

    ready: list[str] = field(default_factory=list)
    held: dict[str, list[str]] = field(default_factory=dict)  # worker -> unacknowledged

    def send(self, jid: str) -> None:
        self.ready.append(jid)

    def take(self, worker: str) -> str | None:
        if not self.ready:
            return None
        jid = self.ready.pop(0)
        self.held.setdefault(worker, []).append(jid)
        return jid

    def ack(self, worker: str, jid: str) -> None:
        if jid in self.held.get(worker, []):
            self.held[worker].remove(jid)

    def worker_lost(self, worker: str) -> None:
        self.ready.extend(self.held.pop(worker, []))  # redelivery

    def lose_all(self) -> None:
        self.ready.clear()
        self.held.clear()


@dataclass
class Worker:
    id: str
    job: str | None = None
    token: int = 0
    remaining: int = 0
    message: str | None = None
    down_until: int = -1  # crashed: process restarts at this tick
    stalled_until: int = -1  # paused: resumes at this tick with its memory intact
    crash_after_commit: bool = False


@dataclass
class Schedule:
    id: str
    target: str
    interval: int
    phase: int = 0
    last_slot: int = -1  # durable: stored with the schedule row


@dataclass
class Sim:
    weaken: dict = field(default_factory=dict)
    workers: int = 2
    store: Store = field(init=False)
    broker: Broker = field(default_factory=Broker)
    pool: list[Worker] = field(init=False)
    schedules: list[Schedule] = field(default_factory=list)
    schedulers_down: set[int] = field(default_factory=set)
    scheduler_copies: int = 1
    schedule_until: int = 10**9  # no slot after this tick (a due slot is still submitted)
    events: dict[int, list[tuple]] = field(default_factory=dict)
    races: dict[tuple[int, str], list[tuple]] = field(default_factory=dict)  # (t, job) -> ops
    trace: list[tuple[int, int, int]] = field(default_factory=list)  # t, active, queued
    unfinished: list[tuple[int, int]] = field(default_factory=list)  # t, accepted unfinished
    log: list[tuple] = field(default_factory=list)
    now: int = 0

    def __post_init__(self) -> None:
        self.store = Store(dict(self.weaken))
        self.pool = [Worker(f"W{i + 1}") for i in range(self.workers)]

    def at(self, t: int, op: str, *args: object) -> None:
        self.events.setdefault(t, []).append((op, *args))

    def race(self, t: int, jid: str, op: str, *args: object) -> None:
        """Apply `op` at tick t after the worker's stop check and before its commit of `jid`."""
        self.races.setdefault((t, jid), []).append((op, *args))

    # -- external operations -------------------------------------------------------------------
    def _apply(self, t: int, op: str, *args: object) -> None:
        s = self.store
        if op == "submit":
            target, dedup, *rest = args
            kw = rest[0] if rest else {}
            answer, jid = s.submit(t, target, dedup, **kw)  # type: ignore[arg-type]
            self.log.append((t, "submit", dedup, answer, jid))
            if answer == "created":
                s.jobs[jid].dispatched_at = t
                self.broker.send(jid)
        elif op == "cancel":
            j = s.jobs.get(str(args[0]))
            before = j.status if j else "missing"
            self.log.append((t, "cancel", args[0], s.cancel(str(args[0]), t), before))
        elif op == "revoke":
            s.revoked[str(args[0])] = t
        elif op == "broker_loss":
            self.broker.lose_all()
        elif op == "duplicate":
            for jid in list(self.broker.ready):
                self.broker.send(jid)
        elif op == "crash":
            w = self._worker(str(args[0]))
            w.down_until = t + RESTART
            w.job, w.message = None, None
            self.broker.worker_lost(w.id)
        elif op == "crash_after_commit":
            self._worker(str(args[0])).crash_after_commit = True
        elif op == "stall":
            self._worker(str(args[0])).stalled_until = t + int(args[1])  # type: ignore[call-overload]
        elif op == "scheduler_down":
            self.schedulers_down.add(int(args[0]))  # type: ignore[call-overload]
        elif op == "scheduler_up":
            self.schedulers_down.discard(int(args[0]))  # type: ignore[call-overload]

    def _worker(self, wid: str) -> Worker:
        return next(w for w in self.pool if w.id == wid)

    # -- J8 schedules --------------------------------------------------------------------------
    def _schedule(self, t: int, copy: int) -> None:
        now = min(t, self.schedule_until)  # no slot after schedule_until; due ones still run
        for sc in self.schedules:
            if now < sc.phase:
                continue
            due = (now - sc.phase) // sc.interval
            if due <= sc.last_slot:
                continue
            slots = range(sc.last_slot + 1, due + 1) if self.weaken.get("catch_up_all") else [due]
            for slot in slots:
                at = sc.phase + slot * sc.interval + jitter(sc.id, slot, self.weaken)
                answer, jid = self.store.submit(
                    t, sc.target, f"{sc.id}:{slot}", "scheduled", not_before=at
                )
                self.log.append((t, "schedule", f"{sc.id}:{slot}", answer, jid, copy))
                if answer == "queue-full":
                    return  # the slot stays due
                if answer == "created":
                    self.store.jobs[jid].dispatched_at = t
                    self.broker.send(jid)
                sc.last_slot = slot

    # -- workers -------------------------------------------------------------------------------
    def _work(self, t: int, w: Worker) -> None:
        s = self.store
        if t < w.down_until or t < w.stalled_until:
            return
        if w.job is not None:
            j = s.jobs[w.job]
            # J3/F-090: renew (the stop check) before every tick of work, the last one included
            if s.renew(w.job, w.token, t) != "continue":
                self._release(w)
                return
            w.remaining -= 1
            s.events.append(("job.work", t, w.job, w.token))
            if w.remaining > 0:
                return
            # requests that land between the last stop check and the commit transaction (a
            # race the commit's own rechecks must catch, J4)
            for op in self.races.pop((t, w.job), []):
                self._apply(t, *op)
            # the final tick: the commit transaction itself checks lease, cancel and scope
            outcome = j.plan[min(j.attempts - 1, len(j.plan) - 1)]
            s.commit(w.job, w.token, t, outcome)
            if w.crash_after_commit:  # the result is committed; the message is never acked
                w.crash_after_commit = False
                w.down_until, w.job = t + RESTART, None
                self.broker.worker_lost(w.id)
                return
            self._release(w)
            return
        jid = self.broker.take(w.id)
        if jid is None:
            return
        token = s.claim(jid, t)
        if token is None:
            self.broker.ack(w.id, jid)  # nothing to do: the store, not the message, decides
            return
        w.job, w.token, w.remaining, w.message = jid, token, s.jobs[jid].work, jid
        if self.weaken.get("ack_before_commit_lost"):
            self.broker.ack(w.id, jid)

    def _release(self, w: Worker) -> None:
        if w.message is not None:
            self.broker.ack(w.id, w.message)
        w.job, w.message = None, None

    def run(self, horizon: int) -> Sim:
        """Advance the clock from where the last run stopped up to and including `horizon`."""
        for t in range(self.now, horizon + 1):
            for op in self.events.get(t, []):
                self._apply(t, *op)  # type: ignore[arg-type]
            for copy in range(self.scheduler_copies):
                if copy not in self.schedulers_down:
                    self._schedule(t, copy)
            if t % RECONCILE == 0:
                self.store.reconcile(t, self.broker)
            for w in self.pool:
                self._work(t, w)
            self.trace.append((t, self.store.active(), self.store.queued()))
            self.unfinished.append((t, self.store.unfinished()))
        self.now = max(self.now, horizon + 1)
        return self
