# SPDX-License-Identifier: AGPL-3.0-only
"""PO-019 evidence (F-126 and the PostgreSQL runner gaps). Disposable containers, synthetic data.

Scenarios: pg_lease_matrix (two competing runners, lease shorter than the job: renewal and
fencing on or off), pg_competing (two runners, many short jobs: exactly-once commit),
pg_bounded (enforced queue limit in the enqueue transaction), pg_outage (PostgreSQL stopped
during an enqueue, then restarted), beat (Celery Beat: one scheduler, duplicate schedulers).
Run from this directory: uv run --frozen python po019.py [scenario ...]. Output: logs/po019.json.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psycopg

import run_evidence as E

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"
RESULTS_PATH = LOGS / "po019.json"


def _pg_env(marker: Path, lease: int, renew: bool, fence: bool) -> dict[str, str]:
    return dict(
        os.environ,
        WP008_PG_DSN=E.PG_DSN,
        WP008_PG_LEASE=str(lease),
        WP008_MARKER_DIR=str(marker),
        WP008_PG_RENEW="1" if renew else "0",
        WP008_PG_FENCE="1" if fence else "0",
        WP008_PG_IDLE="20",
    )


def _count_files(marker: Path, suffix: str) -> int:
    return sum(1 for p in marker.iterdir() if p.name.endswith(suffix))


def _lines(marker: Path, name: str) -> int:
    p = marker / name
    return len(p.read_text().splitlines()) if p.exists() else 0


def scenario_pg_lease_matrix() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label, renew, fence in [
        ("no_renew_no_fence", False, False),
        ("no_renew_fence", False, True),
        ("renew_fence", True, True),
    ]:
        E._pg_setup()
        marker = Path(tempfile.mkdtemp(prefix=f"po019-{label}-"))
        env = _pg_env(marker, lease=2, renew=renew, fence=fence)
        E._pg_enqueue("long", "slow", 6)
        runners = [E._spawn(E._pg_runner_cmd(), env, LOGS / f"po019-{label}-r{i}.log") for i in (1, 2)]
        try:
            time.sleep(14)  # long enough for both claims (the second after the 2 s lease) to finish
        finally:
            for r in runners:
                E._kill_group(r)
        with E._pg_connect() as c:
            attempts = c.execute("SELECT attempts FROM wp008_jobs WHERE job_id='long'").fetchone()
        out[label] = {
            "renew": renew,
            "fence": fence,
            "lease_s": 2,
            "job_s": 6,
            "attempts": attempts[0] if attempts else None,
            "side_effect_starts": _lines(marker, "long.attempts"),
            "committed_done_markers": _lines(marker, "long.done"),
            "fenced_stale_commits": _count_files(marker, ".fenced"),
        }
    return out


def scenario_pg_competing() -> dict[str, Any]:
    E._pg_setup()
    marker = Path(tempfile.mkdtemp(prefix="po019-competing-"))
    env = _pg_env(marker, lease=10, renew=True, fence=True)
    n = 300
    for i in range(n):
        E._pg_enqueue(f"cmp-{i}", "noop", 0)
    runners = [E._spawn(E._pg_runner_cmd(), env, LOGS / f"po019-competing-r{i}.log") for i in (1, 2)]
    t0 = time.monotonic()
    try:
        ok = E._wait(lambda: _count_files(marker, ".done") == n, 240, step=0.1)
        elapsed = time.monotonic() - t0
    finally:
        for r in runners:
            E._kill_group(r)
    dup = sum(1 for i in range(n) if _lines(marker, f"cmp-{i}.done") != 1)
    with E._pg_connect() as c:
        row = c.execute("SELECT count(*) FILTER (WHERE state='done'), max(attempts) FROM wp008_jobs").fetchone()
    return {
        "jobs": n,
        "runners": 2,
        "completed": ok,
        "jobs_without_exactly_one_commit": dup,
        "done_rows": row[0] if row else None,
        "max_attempts": row[1] if row else None,
        "seconds": round(elapsed, 2),
    }


def scenario_pg_bounded() -> dict[str, Any]:
    E._pg_setup()
    limit = 1000
    accepted = refused = 0
    with E._pg_connect() as c:
        for i in range(3000):
            with c.transaction():
                c.execute("SELECT pg_advisory_xact_lock(19)")  # serialise the count and the insert
                queued = c.execute(
                    "SELECT count(*) FROM wp008_jobs WHERE state = 'queued'"
                ).fetchone()[0]  # type: ignore[index]
                if queued >= limit:
                    refused += 1
                    continue
                c.execute(
                    "INSERT INTO wp008_jobs(job_id, kind) VALUES (%s, 'noop')", (f"bnd-{i}",)
                )
                accepted += 1
        final = c.execute("SELECT count(*) FROM wp008_jobs WHERE state='queued'").fetchone()[0]  # type: ignore[index]
    return {"limit": limit, "attempts": 3000, "accepted": accepted, "refused": refused, "queued_final": final}


def scenario_pg_outage() -> dict[str, Any]:
    E._pg_setup()
    marker = Path(tempfile.mkdtemp(prefix="po019-outage-"))
    env = _pg_env(marker, lease=10, renew=True, fence=True)
    for i in range(5):
        E._pg_enqueue(f"pre-{i}", "noop", 0)
    runner = E._spawn(E._pg_runner_cmd(), env, LOGS / "po019-outage-runner.log")
    try:
        before = E._wait(lambda: _count_files(marker, ".done") == 5, 60)
        E._run(["docker", "stop", "-t", "2", E.PG_CONTAINER])
        t0 = time.monotonic()
        try:
            E._pg_enqueue("during", "noop", 0)
            error = None
        except psycopg.OperationalError as exc:
            error = type(exc).__name__
        seconds = round(time.monotonic() - t0, 2)
        E._run(["docker", "start", E.PG_CONTAINER])
        E._wait(lambda: E._pg_ping(), 60)
        for i in range(5):
            E._pg_enqueue(f"post-{i}", "noop", 0)
        after = E._wait(lambda: _count_files(marker, ".done") == 10, 90)
        with E._pg_connect() as c:
            lost = c.execute("SELECT count(*) FROM wp008_jobs WHERE state <> 'done'").fetchone()[0]  # type: ignore[index]
    finally:
        E._kill_group(runner)
    return {
        "processed_before_outage": before,
        "enqueue_error_during_outage": error,
        "enqueue_seconds_during_outage": seconds,
        "processed_after_restart": after,
        "rows_not_done_at_end": lost,
    }


def scenario_beat() -> dict[str, Any]:
    E._valkey().flushdb()
    marker = Path(tempfile.mkdtemp(prefix="po019-beat-"))
    schedules = Path(tempfile.mkdtemp(prefix="po019-sched-"))
    env = dict(E._worker_env(acks_late=True), WP008_BEAT_MARKER=str(marker))
    worker = E._spawn(E._worker_cmd(), env, LOGS / "po019-beat-worker.log")

    def beat_cmd(name: str) -> list[str]:
        return [sys.executable, "-m", "celery", "-A", "app_tasks", "beat", "--loglevel=WARNING",
                f"--schedule={schedules / name}"]  # fmt: skip

    procs: list[Any] = []
    try:
        E._wait(lambda: False, 4)
        b1 = E._spawn(beat_cmd("b1.db"), env, LOGS / "po019-beat-1.log")
        procs.append(b1)
        E._wait(lambda: False, 15)
        single_15s = _lines(marker, "beat-tick.done")
        E._kill_group(b1)
        procs.remove(b1)
        E._wait(lambda: False, 10)
        after_kill = _lines(marker, "beat-tick.done")
        b2 = E._spawn(beat_cmd("b2.db"), env, LOGS / "po019-beat-2.log")
        b3 = E._spawn(beat_cmd("b3.db"), env, LOGS / "po019-beat-3.log")
        procs.extend([b2, b3])
        base = _lines(marker, "beat-tick.done")
        E._wait(lambda: False, 15)
        duplicate_15s = _lines(marker, "beat-tick.done") - base
    finally:
        for p in procs:
            E._kill_group(p)
        E._kill_group(worker)
    return {
        "interval_s": 2,
        "one_scheduler_runs_in_15s": single_15s,
        "runs_while_no_scheduler_running_10s": after_kill - single_15s,
        "two_schedulers_runs_in_15s": duplicate_15s,
        "note": "Beat does not backfill missed ticks and has no leader election: two instances enqueue twice.",
    }


def scenario_pg_outage_inflight() -> dict[str, Any]:
    """Database stopped while a 6 s job runs (lease 3 s, renewal and fencing on), restarted later."""
    E._pg_setup()
    marker = Path(tempfile.mkdtemp(prefix="po019-inflight-"))
    env = _pg_env(marker, lease=3, renew=True, fence=True)
    E._pg_enqueue("inflight", "slow", 6)
    runner = E._spawn(E._pg_runner_cmd(), env, LOGS / "po019-inflight-runner.log")
    try:
        started = E._wait(lambda: _lines(marker, "inflight.attempts") >= 1, 60)
        time.sleep(1)
        E._run(["docker", "stop", "-t", "1", E.PG_CONTAINER])
        time.sleep(8)  # longer than the job and the lease: the completion write fails
        E._run(["docker", "start", E.PG_CONTAINER])
        E._wait(lambda: E._pg_ping(), 60)
        t_up = time.time()
        finished = E._wait(lambda: _lines(marker, "inflight.done") >= 1, 90)
        t_done = time.time()
        with E._pg_connect() as c:
            row = c.execute("SELECT state, attempts FROM wp008_jobs WHERE job_id='inflight'").fetchone()
    finally:
        E._kill_group(runner)
    return {
        "started_before_outage": started,
        "lease_s": 3,
        "job_s": 6,
        "outage_s": 8,
        "side_effect_starts": _lines(marker, "inflight.attempts"),
        "committed_done_markers": _lines(marker, "inflight.done"),
        "row_state": row[0] if row else None,
        "row_attempts": row[1] if row else None,
        "runner_reconnects": _lines(marker, "runner.reconnects"),
        "seconds_restart_to_done": round(t_done - t_up, 2) if finished else None,
        "completed": finished,
    }


SCENARIOS = {
    "pg_lease_matrix": scenario_pg_lease_matrix,
    "pg_competing": scenario_pg_competing,
    "pg_bounded": scenario_pg_bounded,
    "pg_outage": scenario_pg_outage,
    "pg_outage_inflight": scenario_pg_outage_inflight,
    "beat": scenario_beat,
}


def main(argv: list[str]) -> int:
    LOGS.mkdir(exist_ok=True)
    results: dict[str, Any] = json.loads(RESULTS_PATH.read_text()) if RESULTS_PATH.exists() else {}
    for name in argv or list(SCENARIOS):
        results[name] = SCENARIOS[name]()
        RESULTS_PATH.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
        print(name, json.dumps(results[name])[:300], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
