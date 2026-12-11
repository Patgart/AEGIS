#!/usr/bin/env python3
"""ADR-0003 / DR-006 prototype: leased PostgreSQL job table vs RabbitMQ.

Throwaway measurement code, not application code. Synthetic data only. Run it
through run.sh, which provisions disposable, run-owned containers.

Resource safety (PO-023/PO-024, P2-01)
  * Targets must be loopback hosts. A database that holds an AEGIS schema
    (schema "aegis" or any alembic_version table) is refused before setup.
  * Every table lives in a new schema bench_<run id>; CREATE SCHEMA fails if
    it exists, so nothing pre-existing is reused. Cleanup drops only that schema.
  * The broker queue is bench.<run id>, declared only if it does not exist, and
    cleanup deletes only that queue.

Durable intake (P2-02)
  The intake transaction commits the intake row (state 'pending'), the job row
  (pg mode) and the submitted bytes as a pending payload before the client is
  acknowledged. A worker parses the payload and, in one transaction, writes the
  analytics effect, deletes the payload, sets the intake to 'applied' and
  completes the job.

Recovery after acknowledgment (P2-03)
  Worker w0 dies on the first job it receives whose acknowledgment to the
  client has already been recorded (intake committed and, in rabbit mode,
  publish confirmed). The job is reclaimed (pg: lease expiry) or redelivered
  (rabbit: no ack); the checks require another worker, attempt >= 2, the
  payload deleted, the intake applied, one effect and (rabbit) an empty queue.

Restore and resubmission (P2-05, pg only)
  restore-prepare  submits a deterministic workload, applies half of it and
                   keeps the schema so run.sh can back it up WITHOUT the
                   pending_payload table data (pending bytes are not backed up).
  restore-verify   runs against the restored copy. The operator recovery step
                   marks every 'pending' intake whose bytes did not survive as
                   'needs_resubmission' and parks its job. Workers run while
                   concurrent clients of the same tenant resubmit identical
                   bytes. The intake row lock admits exactly one transition
                   needs_resubmission -> pending (payload stored, job requeued,
                   requeue event recorded); every other resubmission is a
                   duplicate. A different tenant submitting the same bytes gets
                   its own intake and cannot touch the restored one.

Variants
  pg      intake + job + payload in one transaction; workers claim with
          FOR UPDATE SKIP LOCKED under a lease.
  rabbit  intake + payload commit in PostgreSQL, then a persistent message is
          published to a durable quorum queue with publisher confirms; workers
          ack after the effect commits. Not atomic: a crash between commit and
          publish strands the job unless a transactional outbox relay is added.
          The relay is not modelled; its absence is a finding, not a result.

Exit status: 0 only if every check passes. 3 = target refused before setup.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import ipaddress
import json
import os
import random
import re
import secrets
import sys
import threading
import time
import traceback
import uuid
from importlib.metadata import version

import psycopg
from psycopg.conninfo import conninfo_to_dict

LOOPBACK_NAMES = {"localhost"}

SCHEMA = """
CREATE TABLE intake (
  id bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL,
  sha256 bytea NOT NULL,
  state text NOT NULL DEFAULT 'pending'
    CHECK (state IN ('pending', 'applied', 'needs_resubmission')),
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, sha256)
);
-- Bytes needed to (re)process an acknowledged submission. Deleted in the same
-- transaction that applies the analytics effect. Never backed up.
CREATE TABLE pending_payload (
  intake_id bigint PRIMARY KEY REFERENCES intake (id),
  body bytea NOT NULL
);
CREATE TABLE jobs (
  id bigint PRIMARY KEY REFERENCES intake (id),
  state text NOT NULL DEFAULT 'queued'
    CHECK (state IN ('queued', 'running', 'done', 'parked')),
  attempts int NOT NULL DEFAULT 0,
  lease_until timestamptz,
  worker text
);
CREATE INDEX jobs_claimable ON jobs (id) WHERE state IN ('queued', 'running');
-- The analytics effect. Primary key on intake id: a reclaimed or redelivered
-- job cannot apply twice.
CREATE TABLE analytics (
  intake_id bigint PRIMARY KEY REFERENCES intake (id),
  tenant_id uuid NOT NULL,
  messages bigint NOT NULL,
  finished_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  worker text NOT NULL,
  delivery int NOT NULL
);
-- Audit of needs_resubmission -> pending transitions.
CREATE TABLE requeue_events (
  id bigserial PRIMARY KEY,
  intake_id bigint NOT NULL REFERENCES intake (id),
  tenant_id uuid NOT NULL,
  account text NOT NULL,
  at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE probe_domains (
  tenant_id uuid NOT NULL, name text NOT NULL, PRIMARY KEY (tenant_id, name)
);
"""

CLAIM = """
UPDATE jobs SET state = 'running', attempts = attempts + 1,
       lease_until = clock_timestamp() + make_interval(secs => %(lease)s), worker = %(w)s
WHERE id = (
  SELECT id FROM jobs
  WHERE state = 'queued' OR (state = 'running' AND lease_until < clock_timestamp())
  ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING id, attempts
"""


class Refused(Exception):
    """The target is unsuitable; nothing was created."""


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[max(0, min(len(s) - 1, round(p / 100 * len(s) + 0.5) - 1))], 2)


def summary(xs: list[float]) -> dict[str, float | None]:
    return {"p50": pct(xs, 50), "p95": pct(xs, 95), "p99": pct(xs, 99),
            "max": round(max(xs), 2) if xs else None}


def payload(i: int, rnd: random.Random) -> bytes:
    """A small synthetic aggregate-like report: records with message counts."""
    records = [{"source": f"192.0.2.{rnd.randint(1, 254)}", "count": rnd.randint(1, 500)}
               for _ in range(rnd.randint(1, 5))]
    return json.dumps({"report_id": f"synthetic-{i}", "records": records}).encode()


def messages_in(body: bytes) -> int:
    return sum(r["count"] for r in json.loads(body)["records"])


class Bench:
    def __init__(self, args: argparse.Namespace) -> None:
        self.a = args
        self.pg_jobs = args.mode != "rabbit"
        self.run_id = secrets.token_hex(6)
        self.schema = f"bench_{self.run_id}"
        self.queue = f"bench.{self.run_id}"
        self.owned_schema = False
        self.owned_queue = False
        self.ack_ms: list[float] = []
        self.dup_acks = 0
        self.acked: dict[int, float] = {}  # job id -> monotonic time the client was acknowledged
        self.errors: list[str] = []
        self.lock = threading.Lock()
        self.stop_probe = threading.Event()
        self.probe_ms: list[float] = []
        self.crash: dict[str, object] = {"done": False, "job": None, "acked_at": None,
                                         "crashed_at": None}
        # Deterministic workload (restore-verify regenerates what restore-prepare submitted).
        rnd = random.Random(7)
        self.tenants = [uuid.UUID(int=rnd.getrandbits(128), version=4) for _ in range(args.tenants)]
        self.unique = [(rnd.choice(self.tenants), payload(i, rnd)) for i in range(args.reports)]
        dups = [rnd.choice(self.unique) for _ in range(int(args.reports * args.dup_share))]
        self.submissions = self.unique + dups
        rnd.shuffle(self.submissions)
        self.unique_count = len(self.unique)
        self.expected_messages = sum(messages_in(b) for _, b in self.unique)

    # -- target checks and owned resources ------------------------------------
    def check_targets(self) -> None:
        pg = conninfo_to_dict(self.a.pg)
        if not is_loopback(pg.get("host")):
            raise Refused(f"PostgreSQL host {pg.get('host')!r} is not loopback")
        if self.a.mode == "rabbit":
            import pika
            host = pika.URLParameters(self.a.amqp).host
            if not is_loopback(host):
                raise Refused(f"broker host {host!r} is not loopback")
        with psycopg.connect(self.a.pg, autocommit=True, connect_timeout=5) as c:
            aegis = c.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'aegis') "
                "OR EXISTS (SELECT 1 FROM pg_class WHERE relname = 'alembic_version')"
            ).fetchone()[0]
            if aegis:
                raise Refused("target database holds an AEGIS schema; use a disposable one")

    def connect(self, **kw: object) -> psycopg.Connection:
        return psycopg.connect(self.a.pg, options=f"-c search_path={self.schema}", **kw)

    def setup(self) -> None:
        with psycopg.connect(self.a.pg, autocommit=True) as c:
            c.execute(f'CREATE SCHEMA "{self.schema}"')  # fails if it exists
        self.owned_schema = True
        with self.connect(autocommit=True) as c:
            c.execute(SCHEMA)
            c.execute(
                "INSERT INTO probe_domains SELECT t, 'd' || g || '.example' "
                "FROM unnest(%s::uuid[]) t, generate_series(1, 2000) g", (self.tenants,))
            c.execute("ANALYZE")
        if self.a.mode == "rabbit":
            import pika
            conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
            ch = conn.channel()
            try:
                ch.queue_declare(self.queue, passive=True)
                raise Refused(f"queue {self.queue} already exists")
            except pika.exceptions.ChannelClosedByBroker as e:
                if e.reply_code != 404:
                    raise
            ch = conn.channel()
            ch.queue_declare(self.queue, durable=True, arguments={"x-queue-type": "quorum"})
            self.owned_queue = True
            conn.close()

    def cleanup(self) -> None:
        if self.a.keep:
            return
        if self.owned_schema:  # only what this run created
            with psycopg.connect(self.a.pg, autocommit=True) as c:
                c.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        if self.owned_queue:
            import pika
            conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
            conn.channel().queue_delete(self.queue)
            conn.close()

    # -- threads report errors instead of dying silently ----------------------
    def guarded(self, fn, *args):  # type: ignore[no-untyped-def]
        def run() -> None:
            try:
                fn(*args)
            except Exception:  # noqa: BLE001 - recorded and turned into exit status
                with self.lock:
                    self.errors.append(traceback.format_exc(limit=3))
        return threading.Thread(target=run)

    # -- interactive probe -----------------------------------------------------
    def probe(self) -> None:
        t = self.tenants[0]
        with self.connect(autocommit=True) as c:
            while not self.stop_probe.is_set():
                s = time.perf_counter()
                c.execute("SELECT name FROM probe_domains WHERE tenant_id = %s AND name > %s "
                          "ORDER BY name LIMIT 51", (t, "d1000")).fetchall()
                self.probe_ms.append((time.perf_counter() - s) * 1000)
                time.sleep(0.05)

    # -- intake ----------------------------------------------------------------
    def submit(self, c: psycopg.Connection, tenant: uuid.UUID, body: bytes,
               account: str) -> tuple[str, int]:
        """One submission. Returns ('new'|'requeued'|'duplicate', intake id).

        The caller is already authorised to submit for `tenant`; the dedup key
        includes the tenant, so a submission can only ever match its own
        tenant's intake. A resubmission of a 'needs_resubmission' intake is
        the only path back to 'pending'; the row lock serialises concurrent
        resubmissions so exactly one of them stores the bytes and requeues.
        """
        digest = hashlib.sha256(body).digest()
        with c.transaction():
            row = c.execute(
                "INSERT INTO intake (tenant_id, sha256) VALUES (%s, %s) "
                "ON CONFLICT (tenant_id, sha256) DO NOTHING RETURNING id",
                (tenant, digest)).fetchone()
            if row is not None:
                c.execute("INSERT INTO pending_payload VALUES (%s, %s)", (row[0], body))
                if self.pg_jobs:
                    c.execute("INSERT INTO jobs (id) VALUES (%s)", (row[0],))
                return "new", row[0]
            intake_id, state = c.execute(
                "SELECT id, state FROM intake WHERE tenant_id = %s AND sha256 = %s FOR UPDATE",
                (tenant, digest)).fetchone()
            if state != "needs_resubmission":
                return "duplicate", intake_id
            c.execute("INSERT INTO pending_payload VALUES (%s, %s)", (intake_id, body))
            c.execute("UPDATE intake SET state = 'pending' WHERE id = %s", (intake_id,))
            if self.pg_jobs:
                c.execute("UPDATE jobs SET state = 'queued', lease_until = NULL, worker = NULL "
                          "WHERE id = %s AND state = 'parked'", (intake_id,))
            c.execute("INSERT INTO requeue_events (intake_id, tenant_id, account) "
                      "VALUES (%s, %s, %s)", (intake_id, tenant, account))
            return "requeued", intake_id

    def producer(self, items: list[tuple[uuid.UUID, bytes]], account: str = "submitter",
                 outcomes: dict | None = None, barrier: threading.Barrier | None = None) -> None:
        publish = None
        if self.a.mode == "rabbit":
            import pika
            conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
            ch = conn.channel()
            ch.confirm_delivery()
            props = pika.BasicProperties(delivery_mode=2)

            def publish(job_id: int) -> None:
                ch.basic_publish("", self.queue, str(job_id).encode(), props, mandatory=True)

        with self.connect() as c:
            if barrier is not None:
                barrier.wait()
            for tenant, body in items:
                s = time.perf_counter()
                outcome, job_id = self.submit(c, tenant, body, account)
                if outcome != "duplicate" and publish is not None:
                    publish(job_id)  # after commit; returns once the broker persisted it
                with self.lock:  # the client has its acknowledgment from here on
                    self.ack_ms.append((time.perf_counter() - s) * 1000)
                    if outcome == "duplicate":
                        self.dup_acks += 1
                    else:
                        self.acked.setdefault(job_id, time.monotonic())
                    if outcomes is not None:
                        outcomes[outcome][tenant, hashlib.sha256(body).digest()] += 1
        if self.a.mode == "rabbit":
            conn.close()

    # -- workers ---------------------------------------------------------------
    def crash_now(self, name: str, job_id: int) -> bool:
        """w0 dies on the first job whose client acknowledgment is recorded."""
        with self.lock:
            if name == "w0" and not self.crash["done"] and job_id in self.acked:
                self.crash.update(done=True, job=job_id, acked_at=self.acked[job_id],
                                  crashed_at=time.monotonic())
                return True
        return False

    def apply(self, c: psycopg.Connection, job_id: int, name: str, delivery: int) -> None:
        """Parse the pending payload; apply the effect and delete the bytes atomically."""
        with c.transaction():
            row = c.execute("SELECT i.tenant_id, p.body FROM pending_payload p "
                            "JOIN intake i ON i.id = p.intake_id WHERE p.intake_id = %s "
                            "FOR UPDATE OF p", (job_id,)).fetchone()
            if row is None:  # already applied by an earlier delivery
                return
            time.sleep(self.a.cost / 1000)  # stands in for bounded parsing cost
            c.execute("INSERT INTO analytics (intake_id, tenant_id, messages, worker, delivery) "
                      "VALUES (%s, %s, %s, %s, %s)",
                      (job_id, row[0], messages_in(row[1]), name, delivery))
            c.execute("DELETE FROM pending_payload WHERE intake_id = %s", (job_id,))
            c.execute("UPDATE intake SET state = 'applied' WHERE id = %s", (job_id,))
            if self.pg_jobs:
                c.execute("UPDATE jobs SET state = 'done' WHERE id = %s AND worker = %s",
                          (job_id, name))

    def pg_worker(self, name: str, done: threading.Event) -> None:
        with self.connect(autocommit=True) as c:
            while not done.is_set():
                row = c.execute(CLAIM, {"lease": self.a.lease, "w": name}).fetchone()
                if row is None:
                    time.sleep(self.a.poll / 1000)
                    continue
                if self.crash_now(name, row[0]):
                    return  # dies holding the lease
                self.apply(c, row[0], name, row[1])

    def rabbit_worker(self, name: str, done: threading.Event) -> None:
        import pika
        conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
        ch = conn.channel()
        ch.basic_qos(prefetch_count=1)
        with self.connect(autocommit=True) as c:
            for method, _props, body in ch.consume(self.queue, inactivity_timeout=0.2):
                if done.is_set():
                    break
                if method is None:
                    continue
                job_id = int(body)
                if self.crash_now(name, job_id):
                    conn.close()  # dies without ack
                    return
                self.apply(c, job_id, name, 2 if method.redelivered else 1)
                ch.basic_ack(method.delivery_tag)
        conn.close()

    def queue_depth(self) -> int:
        import pika
        conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
        n = conn.channel().queue_declare(self.queue, passive=True).method.message_count
        conn.close()
        return n

    def start_workers(self, done: threading.Event) -> list[threading.Thread]:
        target = self.pg_worker if self.pg_jobs else self.rabbit_worker
        workers = [self.guarded(target, f"w{i}", done) for i in range(self.a.workers)]
        for w in workers:
            w.start()
        return workers

    def wait_for(self, c: psycopg.Connection, n: int) -> None:
        deadline = time.monotonic() + self.a.timeout
        while time.monotonic() < deadline and not self.errors:
            if c.execute("SELECT count(*) FROM analytics").fetchone()[0] >= n:
                return
            time.sleep(0.1)

    def meta(self) -> dict[str, object]:
        return {
            "mode": self.a.mode, "run_id": self.run_id, "schema": self.schema,
            "source": {"revision": os.environ.get("BENCH_REVISION"),
                       "dirty": os.environ.get("BENCH_DIRTY")},
            "versions": {"psycopg": version("psycopg"),
                         "pika": version("pika") if self.a.mode == "rabbit" else None,
                         "python": sys.version.split()[0]},
        }

    # -- throughput run --------------------------------------------------------
    def run(self) -> dict[str, object]:
        self.probe_ms = []
        th = self.guarded(self.probe)
        th.start()
        time.sleep(5)
        self.stop_probe.set()
        th.join()
        idle = self.probe_ms

        self.probe_ms = []
        self.stop_probe.clear()
        probe = self.guarded(self.probe)
        probe.start()
        done = threading.Event()
        start = time.perf_counter()
        workers = self.start_workers(done)
        chunks = [self.submissions[i:: self.a.producers] for i in range(self.a.producers)]
        producers = [self.guarded(self.producer, ch) for ch in chunks]
        for p in producers:
            p.start()
        for p in producers:
            p.join()
        intake_s = time.perf_counter() - start

        with self.connect(autocommit=True) as c:
            self.wait_for(c, self.unique_count)
            drain_s = time.perf_counter() - start
            done.set()
            for w in workers:
                w.join(timeout=10)
            self.stop_probe.set()
            probe.join()
            t0 = c.execute("SELECT min(received_at) FROM intake").fetchone()[0]
            latency = [float(r[0]) for r in c.execute(
                "SELECT extract(epoch FROM a.finished_at - i.received_at) * 1000 "
                "FROM analytics a JOIN intake i ON i.id = a.intake_id").fetchall()]
            n_intake, n_analytics, total, pending, not_applied = c.execute(
                "SELECT (SELECT count(*) FROM intake), (SELECT count(*) FROM analytics), "
                "(SELECT coalesce(sum(messages), 0) FROM analytics), "
                "(SELECT count(*) FROM pending_payload), "
                "(SELECT count(*) FROM intake WHERE state <> 'applied')").fetchone()
            done_in_intake = c.execute(
                "SELECT count(*) FROM analytics WHERE finished_at <= %s + make_interval(secs => %s)",
                (t0, intake_s)).fetchone()[0]
            crashed = self.crash["job"]
            rec = c.execute(
                "SELECT a.worker, a.delivery, i.state, "
                "       EXISTS (SELECT 1 FROM pending_payload p WHERE p.intake_id = i.id), "
                "       (SELECT count(*) FROM analytics x WHERE x.intake_id = i.id) "
                "FROM intake i LEFT JOIN analytics a ON a.intake_id = i.id WHERE i.id = %s",
                (crashed,)).fetchone() if crashed else None
            job = c.execute("SELECT attempts, state FROM jobs WHERE id = %s",
                            (crashed,)).fetchone() if crashed and self.pg_jobs else None
        depth = self.queue_depth() if self.a.mode == "rabbit" else None

        acked_before = (crashed is not None
                        and self.crash["acked_at"] <= self.crash["crashed_at"])  # type: ignore[operator]
        recovery = {
            "crashed_job": crashed, "crashed_worker": "w0",
            "client_acknowledged_before_crash": acked_before,
            "completed_by": rec[0] if rec else None,
            "attempt_or_delivery": (job[0] if job else None) if self.pg_jobs
            else (rec[1] if rec else None),
            "job_state": job[1] if job else None,
            "intake_state": rec[2] if rec else None,
            "payload_left": rec[3] if rec else None,
            "effects": rec[4] if rec else None,
        }
        checks = {
            "no_worker_or_producer_error": not self.errors,
            "every_unique_report_applied_once": n_analytics == self.unique_count == n_intake,
            "duplicates_acknowledged_without_work":
                self.dup_acks == len(self.submissions) - self.unique_count,
            "analytics_total_exact": int(total) == self.expected_messages,
            "no_pending_payload_left": pending == 0,
            "every_intake_applied": not_applied == 0,
            "crash_after_recorded_acknowledgment": acked_before,
            "crashed_job_recovered_by_another_worker":
                bool(rec) and rec[0] not in (None, "w0")
                and (recovery["attempt_or_delivery"] or 0) >= 2,
            "crashed_job_one_effect_payload_deleted_applied":
                bool(rec) and rec[4] == 1 and rec[3] is False and rec[2] == "applied"
                and (job is None or job[1] == "done"),
        }
        if depth is not None:
            checks["broker_queue_empty_after_drain"] = depth == 0
        return {
            **self.meta(),
            "workload": {"submissions": len(self.submissions), "unique": self.unique_count,
                         "duplicates": len(self.submissions) - self.unique_count,
                         "producers": self.a.producers, "workers": self.a.workers,
                         "cost_ms": self.a.cost, "lease_s": self.a.lease, "poll_ms": self.a.poll},
            "windows_s": {"intake": round(intake_s, 2), "drain": round(drain_s, 2)},
            "rates_per_s": {
                "submitted_during_intake": round(len(self.submissions) / intake_s, 1),
                "unique_during_intake": round(self.unique_count / intake_s, 1),
                "completed_during_intake": round(done_in_intake / intake_s, 1),
                "completed_over_drain": round(n_analytics / drain_s, 1),
            },
            "ack_ms": summary(self.ack_ms),
            "submit_to_effect_ms": summary(latency),
            "probe_ms": {"idle": summary(idle), "under_load": summary(self.probe_ms)},
            "broker_queue_depth_after_drain": depth,
            "recovery": recovery,
            "checks": checks,
            "errors": self.errors,
        }

    # -- restore and resubmission (P2-05) --------------------------------------
    def restore_prepare(self) -> dict[str, object]:
        """Submit the workload, apply half, keep the schema for backup."""
        with self.connect() as c:
            for tenant, body in self.submissions:
                self.submit(c, tenant, body, "submitter")
        half = self.unique_count // 2
        with self.connect(autocommit=True) as c:
            for _ in range(half):
                job_id, attempt = c.execute(CLAIM, {"lease": 60, "w": "pre"}).fetchone()
                self.apply(c, job_id, "pre", attempt)
            states = dict(c.execute("SELECT state, count(*) FROM intake GROUP BY 1").fetchall())
            payloads = c.execute("SELECT count(*) FROM pending_payload").fetchone()[0]
        checks = {
            "half_applied": states.get("applied") == half,
            "rest_pending_with_payload":
                states.get("pending") == self.unique_count - half == payloads,
        }
        return {**self.meta(), "intake_states": states, "pending_payloads": payloads,
                "checks": checks, "errors": self.errors}

    def restore_verify(self) -> dict[str, object]:
        self.schema = self.a.schema
        self.crash["done"] = True  # no injected crash here
        with self.connect(autocommit=True) as c:
            restored_payloads = c.execute("SELECT count(*) FROM pending_payload").fetchone()[0]
            before = dict(c.execute("SELECT state, count(*) FROM intake GROUP BY 1").fetchall())
            applied_without_effect = c.execute(
                "SELECT count(*) FROM intake i WHERE state = 'applied' AND NOT EXISTS "
                "(SELECT 1 FROM analytics a WHERE a.intake_id = i.id)").fetchone()[0]
            # Operator recovery step after restore: bytes of pending intakes are
            # gone, so park them until the tenant resubmits identical bytes.
            with c.transaction():
                parked = {r[0]: (r[1], bytes(r[2])) for r in c.execute(
                    "UPDATE intake SET state = 'needs_resubmission' WHERE state = 'pending' "
                    "AND NOT EXISTS (SELECT 1 FROM pending_payload p WHERE p.intake_id = intake.id) "
                    "RETURNING id, tenant_id, sha256").fetchall()}
                c.execute("UPDATE jobs SET state = 'parked', lease_until = NULL, worker = NULL "
                          "WHERE id = ANY(%s)", (list(parked),))

            done = threading.Event()
            workers = self.start_workers(done)
            time.sleep(1.0)  # workers poll; parked jobs must stay unclaimed
            claimed_parked = c.execute(
                "SELECT count(*) FROM jobs WHERE id = ANY(%s) AND state <> 'parked'",
                (list(parked),)).fetchone()[0]

            # A different tenant submits the bytes of one parked intake.
            parked_keys = {v: k for k, v in parked.items()}
            owner, foreign_body = next((t, b) for t, b in self.unique
                                       if (t, hashlib.sha256(b).digest()) in parked_keys)
            foreign_intake = parked_keys[owner, hashlib.sha256(foreign_body).digest()]
            foreign_tenant = uuid.UUID(int=random.Random(11).getrandbits(128), version=4)

            # Concurrent clients of the owning tenants resubmit identical bytes,
            # all in the same order and released together, so they contend.
            outcomes: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
            barrier = threading.Barrier(self.a.clients)
            clients = []
            for k in range(self.a.clients):
                items = list(self.unique)
                if k == 0:
                    items.insert(len(items) // 2, (foreign_tenant, foreign_body))
                clients.append(self.guarded(self.producer, items, f"account-{k}", outcomes, barrier))
            for t in clients:
                t.start()
            for t in clients:
                t.join()
            expected_reports = self.unique_count + 1
            self.wait_for(c, expected_reports)
            done.set()
            for w in workers:
                w.join(timeout=10)

            n_intake, n_analytics, total, pending, not_applied, not_done = c.execute(
                "SELECT (SELECT count(*) FROM intake), (SELECT count(*) FROM analytics), "
                "(SELECT coalesce(sum(messages), 0) FROM analytics), "
                "(SELECT count(*) FROM pending_payload), "
                "(SELECT count(*) FROM intake WHERE state <> 'applied'), "
                "(SELECT count(*) FROM jobs WHERE state <> 'done')").fetchone()
            requeues = collections.Counter(r[0] for r in c.execute(
                "SELECT intake_id FROM requeue_events").fetchall())
            effects = collections.Counter(r[0] for r in c.execute(
                "SELECT intake_id FROM analytics WHERE intake_id = ANY(%s)",
                (list(parked),)).fetchall())
            foreign_row = c.execute(
                "SELECT i.id, i.state, (SELECT count(*) FROM analytics a WHERE a.intake_id = i.id) "
                "FROM intake i WHERE tenant_id = %s", (foreign_tenant,)).fetchall()
            foreign_original_requeues = requeues.get(foreign_intake, 0)

        n_parked = len(parked)
        requeued = sum(outcomes["requeued"].values())
        resubmissions = self.a.clients * self.unique_count
        checks = {
            "no_worker_or_client_error": not self.errors,
            "backup_held_no_pending_bytes": restored_payloads == 0,
            "restored_applied_intakes_have_effects": applied_without_effect == 0,
            "every_pending_intake_parked": n_parked == before.get("pending", 0) > 0,
            "parked_jobs_not_claimed_before_resubmission": claimed_parked == 0,
            "one_requeue_per_parked_intake":
                set(requeues) == set(parked) and set(requeues.values()) == {1},
            "requeued_outcomes_match_parked": requeued == n_parked,
            "other_resubmissions_acknowledged_as_duplicates":
                sum(outcomes["duplicate"].values()) == resubmissions - n_parked,
            "one_effect_per_parked_intake":
                set(effects) == set(parked) and set(effects.values()) == {1},
            "every_report_applied_once": n_analytics == expected_reports == n_intake,
            "analytics_total_exact":
                int(total) == self.expected_messages + messages_in(foreign_body),
            "no_pending_payload_left": pending == 0,
            "all_intakes_applied_all_jobs_done": not_applied == 0 and not_done == 0,
            "other_tenant_got_own_intake_and_did_not_requeue":
                len(foreign_row) == 1 and foreign_row[0][0] != foreign_intake
                and foreign_row[0][1:] == ("applied", 1) and foreign_original_requeues == 1,
        }
        return {
            **self.meta(),
            "workload": {"unique": self.unique_count, "clients": self.a.clients,
                         "workers": self.a.workers, "resubmissions": resubmissions,
                         "cost_ms": self.a.cost},
            "restored": {"intake_states": before, "pending_payload_rows": restored_payloads},
            "parked": n_parked,
            "outcomes": {k: sum(v.values()) for k, v in outcomes.items()},
            "max_requeue_events_per_intake": max(requeues.values(), default=0),
            "checks": checks,
            "errors": self.errors,
        }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["pg", "rabbit", "restore-prepare", "restore-verify"])
    ap.add_argument("--pg", required=True)
    ap.add_argument("--amqp", default="")
    ap.add_argument("--schema", default="", help="restore-verify: the restored bench schema")
    ap.add_argument("--reports", type=int, default=2000)
    ap.add_argument("--dup-share", type=float, default=0.1)
    ap.add_argument("--tenants", type=int, default=20)
    ap.add_argument("--producers", type=int, default=8)
    ap.add_argument("--clients", type=int, default=8, help="restore-verify resubmitting clients")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--cost", type=float, default=20.0, help="processing ms per report")
    ap.add_argument("--lease", type=float, default=3.0, help="PG lease seconds")
    ap.add_argument("--poll", type=float, default=20.0, help="PG idle poll ms")
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--keep", action="store_true", help="keep the run's schema and queue")
    args = ap.parse_args()
    if args.mode == "restore-prepare":
        args.keep = True  # run.sh backs the schema up, then drops it
    if args.mode == "restore-verify" and not re.fullmatch(r"bench_[0-9a-f]{12}", args.schema):
        print(json.dumps({"refused": "restore-verify needs --schema bench_<run id>"}))
        return 3
    bench = Bench(args)
    try:
        bench.check_targets()
    except Refused as e:
        print(json.dumps({"refused": str(e)}))
        return 3
    try:
        if args.mode == "restore-verify":
            result = bench.restore_verify()
        else:
            bench.setup()
            result = bench.restore_prepare() if args.mode == "restore-prepare" else bench.run()
    except Refused as e:
        print(json.dumps({"refused": str(e)}))
        return 3
    finally:
        bench.cleanup()
    print(json.dumps(result, indent=2, default=str))
    return 0 if all(result["checks"].values()) and not result["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
