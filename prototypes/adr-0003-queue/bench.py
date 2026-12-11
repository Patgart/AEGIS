#!/usr/bin/env python3
"""ADR-0003 / DR-006 prototype: leased PostgreSQL job table vs RabbitMQ.

Throwaway measurement code, not application code. Synthetic data only. Run it
through run.sh, which provisions disposable, run-owned containers.

Resource safety (PO-023, P2-01)
  * Targets must be loopback hosts. A database that holds an AEGIS schema
    (schema "aegis" or any alembic_version table) is refused before setup.
  * Every table lives in a new schema bench_<run id>; CREATE SCHEMA fails if
    it exists, so nothing pre-existing is reused. Cleanup drops only that schema.
  * The broker queue is bench.<run id>, declared only if it does not exist, and
    cleanup deletes only that queue.

Durable intake (P2-02)
  The intake transaction commits the intake row, the job row (pg mode) and the
  submitted bytes as a pending payload before the client is acknowledged. A
  worker parses the payload and, in one transaction, writes the analytics
  effect, deletes the payload and completes the job. A worker that dies after
  acknowledgment and before parsing leaves the payload and job; the job is
  reclaimed (pg: lease expiry) or redelivered (rabbit: no ack) and the effect
  is applied exactly once (primary key on intake id).

Variants
  pg      intake + job + payload in one transaction; workers claim with
          FOR UPDATE SKIP LOCKED under a lease.
  rabbit  intake + payload commit in PostgreSQL, then a persistent message is
          published to a durable quorum queue with publisher confirms; workers
          ack after the effect commits. Not atomic: a crash between commit and
          publish strands the job unless a transactional outbox relay is added.
          The relay is not modelled; its absence is a finding, not a result.

Exit status: 0 only if every check passes (no lost or double-applied report,
analytics total exact, no payload left, the crashed job recovered by another
worker, no producer or worker error). 3 = target refused before setup.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import random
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
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, sha256)
);
-- Bytes needed to (re)process an acknowledged submission. Deleted in the same
-- transaction that applies the analytics effect.
CREATE TABLE pending_payload (
  intake_id bigint PRIMARY KEY REFERENCES intake (id),
  body bytea NOT NULL
);
CREATE TABLE jobs (
  id bigint PRIMARY KEY REFERENCES intake (id),
  state text NOT NULL DEFAULT 'queued',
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


class Bench:
    def __init__(self, args: argparse.Namespace) -> None:
        self.a = args
        self.run_id = secrets.token_hex(6)
        self.schema = f"bench_{self.run_id}"
        self.queue = f"bench.{self.run_id}"
        self.owned_schema = False
        self.owned_queue = False
        self.ack_ms: list[float] = []
        self.dup_acks = 0
        self.errors: list[str] = []
        self.lock = threading.Lock()
        self.stop_probe = threading.Event()
        self.probe_ms: list[float] = []
        self.crash = {"done": False, "job": None, "recovered_by": None, "delivery": None}
        rnd = random.Random(7)
        self.tenants = [uuid.uuid4() for _ in range(args.tenants)]
        unique = []
        for i in range(args.reports):
            body = payload(i, rnd)
            unique.append((rnd.choice(self.tenants), body))
        dups = [rnd.choice(unique) for _ in range(int(args.reports * args.dup_share))]
        self.submissions = unique + dups
        rnd.shuffle(self.submissions)
        self.unique_count = len(unique)
        self.expected_messages = sum(
            r["count"] for _, b in unique for r in json.loads(b)["records"])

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
    def producer(self, items: list[tuple[uuid.UUID, bytes]]) -> None:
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
            for tenant, body in items:
                s = time.perf_counter()
                with c.transaction():
                    row = c.execute(
                        "INSERT INTO intake (tenant_id, sha256) VALUES (%s, %s) "
                        "ON CONFLICT (tenant_id, sha256) DO NOTHING RETURNING id",
                        (tenant, hashlib.sha256(body).digest())).fetchone()
                    job_id = row[0] if row else None
                    if job_id is not None:
                        c.execute("INSERT INTO pending_payload VALUES (%s, %s)", (job_id, body))
                        if publish is None:
                            c.execute("INSERT INTO jobs (id) VALUES (%s)", (job_id,))
                if job_id is not None and publish is not None:
                    publish(job_id)  # after commit; returns once the broker persisted it
                with self.lock:
                    self.ack_ms.append((time.perf_counter() - s) * 1000)
                    if job_id is None:
                        self.dup_acks += 1
        if self.a.mode == "rabbit":
            conn.close()

    # -- workers ---------------------------------------------------------------
    def crash_now(self, name: str, job_id: int) -> bool:
        """Worker w0 dies on its first job: acknowledged, payload stored, not parsed."""
        with self.lock:
            if name == "w0" and not self.crash["done"]:
                self.crash.update(done=True, job=job_id)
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
            messages = sum(r["count"] for r in json.loads(row[1])["records"])
            c.execute("INSERT INTO analytics (intake_id, tenant_id, messages, worker, delivery) "
                      "VALUES (%s, %s, %s, %s, %s)", (job_id, row[0], messages, name, delivery))
            c.execute("DELETE FROM pending_payload WHERE intake_id = %s", (job_id,))
            if self.a.mode == "pg":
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

    # -- run -------------------------------------------------------------------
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
        target = self.pg_worker if self.a.mode == "pg" else self.rabbit_worker
        workers = [self.guarded(target, f"w{i}", done) for i in range(self.a.workers)]
        start = time.perf_counter()
        for w in workers:
            w.start()
        chunks = [self.submissions[i:: self.a.producers] for i in range(self.a.producers)]
        producers = [self.guarded(self.producer, ch) for ch in chunks]
        for p in producers:
            p.start()
        for p in producers:
            p.join()
        intake_s = time.perf_counter() - start

        deadline = time.monotonic() + self.a.timeout
        with self.connect(autocommit=True) as c:
            while time.monotonic() < deadline and not self.errors:
                if c.execute("SELECT count(*) FROM analytics").fetchone()[0] >= self.unique_count:
                    break
                time.sleep(0.1)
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
            n_intake, n_analytics, total, pending = c.execute(
                "SELECT (SELECT count(*) FROM intake), (SELECT count(*) FROM analytics), "
                "(SELECT coalesce(sum(messages), 0) FROM analytics), "
                "(SELECT count(*) FROM pending_payload)").fetchone()
            done_in_intake = c.execute(
                "SELECT count(*) FROM analytics WHERE finished_at <= %s + make_interval(secs => %s)",
                (t0, intake_s)).fetchone()[0]
            crashed = self.crash["job"]
            rec = c.execute("SELECT worker, delivery FROM analytics WHERE intake_id = %s",
                            (crashed,)).fetchone() if crashed else None
            attempts = None
            if self.a.mode == "pg" and crashed:
                attempts = c.execute("SELECT attempts FROM jobs WHERE id = %s",
                                     (crashed,)).fetchone()[0]

        recovery = {"crashed_job": crashed, "crashed_worker": "w0",
                    "completed_by": rec[0] if rec else None,
                    "delivery_or_attempt": attempts if self.a.mode == "pg" else (rec[1] if rec else None)}
        checks = {
            "no_worker_or_producer_error": not self.errors,
            "every_unique_report_applied_once": n_analytics == self.unique_count == n_intake,
            "duplicates_acknowledged_without_work": self.dup_acks == len(self.submissions) - self.unique_count,
            "analytics_total_exact": int(total) == self.expected_messages,
            "no_pending_payload_left": pending == 0,
            "crashed_job_recovered_by_another_worker": bool(rec) and rec[0] != "w0"
                and (recovery["delivery_or_attempt"] or 0) >= 2,
        }
        return {
            "mode": self.a.mode, "run_id": self.run_id,
            "versions": {"psycopg": version("psycopg"),
                         "pika": version("pika") if self.a.mode == "rabbit" else None,
                         "python": sys.version.split()[0]},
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
            "recovery": recovery,
            "checks": checks,
            "errors": self.errors,
        }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["pg", "rabbit"])
    ap.add_argument("--pg", required=True)
    ap.add_argument("--amqp", default="")
    ap.add_argument("--reports", type=int, default=2000)
    ap.add_argument("--dup-share", type=float, default=0.1)
    ap.add_argument("--tenants", type=int, default=20)
    ap.add_argument("--producers", type=int, default=8)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--cost", type=float, default=20.0, help="processing ms per report")
    ap.add_argument("--lease", type=float, default=3.0, help="PG lease seconds")
    ap.add_argument("--poll", type=float, default=20.0, help="PG idle poll ms")
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--keep", action="store_true", help="keep the run's schema and queue")
    args = ap.parse_args()
    bench = Bench(args)
    try:
        bench.check_targets()
    except Refused as e:
        print(json.dumps({"refused": str(e)}))
        return 3
    try:
        bench.setup()
        result = bench.run()
    except Refused as e:
        print(json.dumps({"refused": str(e)}))
        return 3
    finally:
        bench.cleanup()
    print(json.dumps(result, indent=2))
    return 0 if all(result["checks"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
