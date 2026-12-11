#!/usr/bin/env python3
"""ADR-0003 / DR-006 prototype: leased PostgreSQL job table vs RabbitMQ.

Throwaway measurement code, not application code. Synthetic data only.

Both variants share the same intake contract: a report is identified by
(tenant_id, sha256 of its raw bytes); a duplicate submission is acknowledged
without creating new work (idempotent intake). They differ in how work is
scheduled:

  pg      intake row and job row commit in one transaction; workers claim with
          FOR UPDATE SKIP LOCKED and a lease, so a crashed worker's job is
          reclaimed after the lease expires.
  rabbit  intake row commits in PostgreSQL, then a persistent message is
          published to a durable quorum queue with publisher confirms; workers
          ack after recording the result, so an unacked job is redelivered.
          (Not atomic: a crash between commit and publish loses the job unless a
          transactional outbox relay is added. Measured without the relay.)

Workload: P producers submit N reports in a burst (a share of them duplicates),
W workers process each in COST ms, one worker crashes mid-job, and a probe runs
an indexed interactive query every 50 ms throughout. Prints one JSON result.

Usage: bench.py pg|rabbit --pg DSN [--amqp URL] [--reports N] ...
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import threading
import time
import uuid

import psycopg

SCHEMA = """
DROP TABLE IF EXISTS results, jobs, intake, probe_domains;
CREATE TABLE intake (
  id bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL,
  sha256 bytea NOT NULL,
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, sha256)
);
CREATE TABLE jobs (
  id bigint PRIMARY KEY REFERENCES intake (id),
  state text NOT NULL DEFAULT 'queued',
  attempts int NOT NULL DEFAULT 0,
  lease_until timestamptz,
  worker text
);
CREATE INDEX jobs_claimable ON jobs (id) WHERE state IN ('queued', 'running');
-- Idempotent apply: a redelivered or reclaimed job cannot record twice.
CREATE TABLE results (
  intake_id bigint PRIMARY KEY REFERENCES intake (id),
  finished_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  worker text NOT NULL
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
RETURNING id
"""


def pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[max(0, min(len(s) - 1, round(p / 100 * len(s) + 0.5) - 1))], 2)


def summary(xs: list[float]) -> dict[str, float | None]:
    return {
        "p50": pct(xs, 50),
        "p95": pct(xs, 95),
        "p99": pct(xs, 99),
        "max": round(max(xs), 2) if xs else None,
    }


class Bench:
    def __init__(self, args: argparse.Namespace) -> None:
        self.a = args
        self.ack_ms: list[float] = []
        self.dup_acks = 0
        self.lock = threading.Lock()
        self.stop_probe = threading.Event()
        self.probe_ms: list[float] = []
        self.crashed = threading.Event()
        self.tenants = [uuid.uuid4() for _ in range(args.tenants)]
        rnd = random.Random(7)
        unique = [
            (rnd.choice(self.tenants), hashlib.sha256(f"report-{i}".encode()).digest())
            for i in range(args.reports)
        ]
        dups = [rnd.choice(unique) for _ in range(int(args.reports * args.dup_share))]
        self.submissions = unique + dups
        rnd.shuffle(self.submissions)
        self.unique_count = len(set(unique))

    # -- setup -----------------------------------------------------------------
    def setup(self) -> None:
        with psycopg.connect(self.a.pg, autocommit=True) as c:
            c.execute(SCHEMA)
            c.execute(
                "INSERT INTO probe_domains SELECT t, 'd' || g || '.example' "
                "FROM unnest(%s::uuid[]) t, generate_series(1, 2000) g",
                (self.tenants,),
            )
            c.execute("ANALYZE")

    # -- interactive probe -----------------------------------------------------
    def probe(self) -> None:
        t = self.tenants[0]
        with psycopg.connect(self.a.pg, autocommit=True) as c:
            while not self.stop_probe.is_set():
                s = time.perf_counter()
                c.execute(
                    "SELECT name FROM probe_domains WHERE tenant_id = %s AND name > %s "
                    "ORDER BY name LIMIT 51",
                    (t, "d1000"),
                ).fetchall()
                self.probe_ms.append((time.perf_counter() - s) * 1000)
                time.sleep(0.05)

    def baseline_probe(self, seconds: float) -> list[float]:
        self.probe_ms = []
        self.stop_probe.clear()
        th = threading.Thread(target=self.probe)
        th.start()
        time.sleep(seconds)
        self.stop_probe.set()
        th.join()
        return self.probe_ms

    # -- intake ----------------------------------------------------------------
    def intake(self, c: psycopg.Connection, tenant: uuid.UUID, digest: bytes) -> int | None:
        row = c.execute(
            "INSERT INTO intake (tenant_id, sha256) VALUES (%s, %s) "
            "ON CONFLICT (tenant_id, sha256) DO NOTHING RETURNING id",
            (tenant, digest),
        ).fetchone()
        return row[0] if row else None

    def producer(self, items: list[tuple[uuid.UUID, bytes]]) -> None:
        publish = None
        if self.a.mode == "rabbit":
            import pika

            conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
            ch = conn.channel()
            ch.confirm_delivery()
            props = pika.BasicProperties(delivery_mode=2)

            def publish(job_id: int) -> None:
                ch.basic_publish("", "reports", str(job_id).encode(), props, mandatory=True)

        with psycopg.connect(self.a.pg) as c:
            for tenant, digest in items:
                s = time.perf_counter()
                with c.transaction():
                    job_id = self.intake(c, tenant, digest)
                    if job_id is not None and publish is None:
                        c.execute("INSERT INTO jobs (id) VALUES (%s)", (job_id,))
                if job_id is not None and publish is not None:
                    publish(job_id)  # after commit; confirm returns when persisted
                with self.lock:
                    self.ack_ms.append((time.perf_counter() - s) * 1000)
                    if job_id is None:
                        self.dup_acks += 1
        if self.a.mode == "rabbit":
            conn.close()

    # -- workers ---------------------------------------------------------------
    def record(self, c: psycopg.Connection, job_id: int, name: str) -> None:
        c.execute(
            "INSERT INTO results (intake_id, worker) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (job_id, name),
        )

    def should_crash(self, name: str) -> bool:
        if name == "w0" and not self.crashed.is_set():
            self.crashed.set()
            return True
        return False

    def pg_worker(self, name: str, done: threading.Event) -> None:
        with psycopg.connect(self.a.pg, autocommit=True) as c:
            while not done.is_set():
                row = c.execute(CLAIM, {"lease": self.a.lease, "w": name}).fetchone()
                if row is None:
                    time.sleep(self.a.poll / 1000)
                    continue
                if self.should_crash(name):
                    return  # dies holding the lease; the job is reclaimed after expiry
                time.sleep(self.a.cost / 1000)
                with c.transaction():
                    self.record(c, row[0], name)
                    c.execute(
                        "UPDATE jobs SET state = 'done' WHERE id = %s AND worker = %s",
                        (row[0], name),
                    )

    def rabbit_worker(self, name: str, done: threading.Event) -> None:
        import pika

        conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
        ch = conn.channel()
        ch.basic_qos(prefetch_count=1)
        with psycopg.connect(self.a.pg, autocommit=True) as c:
            for method, _props, body in ch.consume("reports", inactivity_timeout=0.2):
                if done.is_set():
                    break
                if method is None:
                    continue
                if self.should_crash(name):
                    conn.close()  # dies without ack; the broker redelivers
                    return
                time.sleep(self.a.cost / 1000)
                self.record(c, int(body), name)
                ch.basic_ack(method.delivery_tag)
        conn.close()

    # -- run -------------------------------------------------------------------
    def run(self) -> dict[str, object]:
        self.setup()
        if self.a.mode == "rabbit":
            import pika

            conn = pika.BlockingConnection(pika.URLParameters(self.a.amqp))
            ch = conn.channel()
            ch.queue_delete("reports")
            ch.queue_declare("reports", durable=True, arguments={"x-queue-type": "quorum"})
            conn.close()
        idle = self.baseline_probe(5)

        self.probe_ms = []
        self.stop_probe.clear()
        probe = threading.Thread(target=self.probe)
        probe.start()
        done = threading.Event()
        target = self.pg_worker if self.a.mode == "pg" else self.rabbit_worker
        workers = [
            threading.Thread(target=target, args=(f"w{i}", done)) for i in range(self.a.workers)
        ]
        start = time.perf_counter()
        for w in workers:
            w.start()
        chunks = [self.submissions[i :: self.a.producers] for i in range(self.a.producers)]
        producers = [threading.Thread(target=self.producer, args=(ch,)) for ch in chunks]
        for p in producers:
            p.start()
        for p in producers:
            p.join()
        intake_s = time.perf_counter() - start

        deadline = time.monotonic() + self.a.timeout
        with psycopg.connect(self.a.pg, autocommit=True) as c:
            while time.monotonic() < deadline:
                n = c.execute("SELECT count(*) FROM results").fetchone()[0]
                if n >= self.unique_count:
                    break
                time.sleep(0.1)
            drain_s = time.perf_counter() - start
            done.set()
            for w in workers:
                w.join(timeout=5)
            self.stop_probe.set()
            probe.join()
            latency = [
                r[0]
                for r in c.execute(
                    "SELECT extract(epoch FROM r.finished_at - i.received_at) * 1000 "
                    "FROM results r JOIN intake i ON i.id = r.intake_id"
                ).fetchall()
            ]
            counts = c.execute(
                "SELECT (SELECT count(*) FROM intake), (SELECT count(*) FROM results)"
            ).fetchone()
            reprocessed = 0
            if self.a.mode == "pg":
                reprocessed = c.execute("SELECT count(*) FROM jobs WHERE attempts > 1").fetchone()[0]
        return {
            "mode": self.a.mode,
            "submissions": len(self.submissions),
            "unique_reports": self.unique_count,
            "duplicates_acknowledged": self.dup_acks,
            "intake_rows": counts[0],
            "results": counts[1],
            "lost": self.unique_count - counts[1],
            "reclaimed_or_redelivered": reprocessed if self.a.mode == "pg" else "see broker",
            "producers": self.a.producers,
            "workers": self.a.workers,
            "cost_ms": self.a.cost,
            "intake_seconds": round(intake_s, 2),
            "intake_rate_per_s": round(len(self.submissions) / intake_s, 1),
            "drain_seconds": round(drain_s, 2),
            "ack_ms": summary(self.ack_ms),
            "submit_to_result_ms": summary([float(x) for x in latency]),
            "probe_idle_ms": summary(idle),
            "probe_under_load_ms": summary(self.probe_ms),
            "probe_mean_idle_ms": round(statistics.fmean(idle), 3),
            "probe_mean_load_ms": round(statistics.fmean(self.probe_ms), 3),
        }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["pg", "rabbit"])
    ap.add_argument("--pg", required=True)
    ap.add_argument("--amqp", default="amqp://guest:guest@127.0.0.1:5672/%2F")
    ap.add_argument("--reports", type=int, default=2000)
    ap.add_argument("--dup-share", type=float, default=0.1)
    ap.add_argument("--tenants", type=int, default=20)
    ap.add_argument("--producers", type=int, default=8)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--cost", type=float, default=20.0, help="processing ms per report")
    ap.add_argument("--lease", type=float, default=3.0, help="PG lease seconds")
    ap.add_argument("--poll", type=float, default=20.0, help="PG idle poll ms")
    ap.add_argument("--timeout", type=float, default=300.0)
    args = ap.parse_args()
    print(json.dumps(Bench(args).run(), indent=2))


if __name__ == "__main__":
    main()
