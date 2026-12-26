# SPDX-License-Identifier: AGPL-3.0-only
"""WP-008 worker compatibility evidence: Celery 5.7 with Kombu's Redis transport against Valkey 8.1,
and a PostgreSQL-only runner. Disposable containers, synthetic payloads, no product data.

Run from this directory with: uv run --frozen python run_evidence.py [scenario ...]
Results are written to logs/results.json. Scenarios: versions, audit, redelivery, pgredelivery,
broker, bounded, throughput, pgthroughput.
"""

from __future__ import annotations

import importlib.metadata as md
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
import psycopg
import redis

HERE = Path(__file__).resolve().parent
LOGS = HERE / "logs"
VALKEY_CONTAINER = "wp008-valkey"
PG_CONTAINER = "wp008-pg"
VALKEY_URL = "redis://127.0.0.1:6390/0"
PG_DSN = "host=127.0.0.1 port=5439 dbname=postgres user=postgres password=evidence-only-pass connect_timeout=2"
RESULTS: dict[str, Any] = {}


def _run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kw)


def _wait(cond: Callable[[], bool], timeout: float, step: float = 0.2) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


def _kill_group(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=10)


def _spawn(cmd: list[str], env: dict[str, str], log: Path) -> subprocess.Popen[bytes]:
    fh = log.open("ab")
    return subprocess.Popen(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)


def _counts(marker_dir: Path, job_id: str) -> tuple[int, int]:
    def lines(name: str) -> int:
        p = marker_dir / name
        return len(p.read_text().splitlines()) if p.exists() else 0

    return lines(f"{job_id}.attempts"), lines(f"{job_id}.done")


def _valkey() -> redis.Redis:
    return redis.Redis.from_url(VALKEY_URL, socket_timeout=3)


def _worker_env(acks_late: bool, visibility: int = 15, tuned: bool = False) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        WP008_BROKER=VALKEY_URL,
        WP008_ACKS_LATE="1" if acks_late else "0",
        WP008_VISIBILITY=str(visibility),
        WP008_RESTORE_TUNED="1" if tuned else "0",
    )
    return env


def _worker_cmd() -> list[str]:
    return [
        sys.executable, "-m", "celery", "-A", "app_tasks", "worker", "--pool=prefork",
        "--concurrency=1", "-Q", "wp008", "--without-gossip", "--without-mingle",
        "--without-heartbeat", "--loglevel=WARNING",
    ]  # fmt: skip


def scenario_versions() -> dict[str, Any]:
    names = ["celery", "kombu", "billiard", "vine", "redis", "valkey", "psutil", "psycopg",
             "psycopg-binary", "click", "python-dateutil"]  # fmt: skip
    out: dict[str, Any] = {"python": sys.version, "platform": platform.platform(), "packages": {}}
    for name in names:
        try:
            meta = md.metadata(name)
        except md.PackageNotFoundError:
            continue
        licence = meta.get("License-Expression") or meta.get("License") or ""
        classifiers = [c for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")]
        out["packages"][name] = {
            "version": meta["Version"],
            "licence": licence.strip()[:120],
            "classifiers": classifiers,
        }
    out["valkey_server"] = _run(["docker", "exec", VALKEY_CONTAINER, "valkey-server", "--version"]).stdout.strip()
    return out


def scenario_audit() -> dict[str, Any]:
    export = _run(["uv", "export", "--frozen", "--no-hashes", "--no-emit-project", "--no-header"], cwd=HERE)
    req = LOGS / "requirements.txt"
    req.write_text(export.stdout)
    venv = Path(tempfile.mkdtemp(prefix="wp008-audit-"))
    _run(["uv", "venv", "--python", "3.14", str(venv)])
    _run(["uv", "pip", "install", "--python", str(venv / "bin" / "python"), "pip-audit==2.10.1"])
    proc = _run([str(venv / "bin" / "pip-audit"), "-r", str(req), "--format", "json", "--progress-spinner", "off"])
    shutil.rmtree(venv, ignore_errors=True)
    (LOGS / "pip-audit.json").write_text(proc.stdout or proc.stderr)
    result: dict[str, Any] = {"exit_code": proc.returncode, "stderr_tail": proc.stderr[-400:]}
    try:
        deps = json.loads(proc.stdout)["dependencies"]
        result["vulnerable"] = {d["name"]: [v["id"] for v in d.get("vulns", [])] for d in deps if d.get("vulns")}
        result["packages_checked"] = len(deps)
    except (ValueError, KeyError):
        result["parsed"] = False
    return result


def scenario_redelivery(acks_late: bool, tuned: bool, wait_s: float, label: str) -> dict[str, Any]:
    """Kill the whole worker process group with SIGKILL while a 8 s job runs, then start a second."""
    r = _valkey()
    r.flushdb()
    marker = Path(tempfile.mkdtemp(prefix="wp008-marker-"))
    job = f"redeliver-{label}"
    env = _worker_env(acks_late, visibility=15, tuned=tuned)
    w1 = w2 = None
    try:
        from app_tasks import app as producer  # noqa: PLC0415 - producer only, worker is a subprocess

        w1 = _spawn(_worker_cmd(), env, LOGS / f"{job}-w1.log")
        time.sleep(4)
        producer.send_task("wp008.slow", args=[job, 8, str(marker)], queue="wp008")
        started = _wait(lambda: _counts(marker, job)[0] >= 1, 60)
        t_kill = time.time()
        _kill_group(w1)
        w2 = _spawn(_worker_cmd(), env, LOGS / f"{job}-w2.log")
        finished = _wait(lambda: _counts(marker, job)[1] >= 1, wait_s)
        t_done = time.time()
        attempts, done = _counts(marker, job)
        time.sleep(3)
        _, done_after = _counts(marker, job)
        return {
            "acks_late": acks_late,
            "restore_tuned": tuned,
            "waited_s": wait_s,
            "started_before_kill": started,
            "attempts": attempts,
            "done": done,
            "done_after_3s_settle": done_after,
            "seconds_kill_to_done": round(t_done - t_kill, 2) if finished else None,
            "visibility_timeout_s": 15,
        }
    finally:
        _kill_group(w1)
        _kill_group(w2)


def _stop_valkey_wait() -> None:
    _run(["docker", "start", VALKEY_CONTAINER])
    _wait(lambda: _ping(), 30)


def _ping() -> bool:
    try:
        return bool(_valkey().ping())
    except redis.RedisError:
        return False


def scenario_broker() -> dict[str, Any]:
    from app_tasks import app as producer  # noqa: PLC0415
    from kombu.exceptions import OperationalError  # noqa: PLC0415

    r = _valkey()
    r.flushdb()
    marker = Path(tempfile.mkdtemp(prefix="wp008-broker-"))
    env = _worker_env(acks_late=True)
    w = _spawn(_worker_cmd(), env, LOGS / "broker-worker.log")
    try:
        time.sleep(4)
        for i in range(5):
            producer.send_task("wp008.noop", args=[f"before-{i}", str(marker)], queue="wp008")
        before = _wait(lambda: sum(_counts(marker, f"before-{i}")[1] for i in range(5)) == 5, 60)
        _run(["docker", "stop", "-t", "2", VALKEY_CONTAINER])
        t0 = time.monotonic()
        try:
            producer.send_task(
                "wp008.noop", args=["during-0", str(marker)], queue="wp008",
                retry=True, retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.2, "interval_max": 0.5},
            )  # fmt: skip
            publish_error = None
        except OperationalError as exc:
            publish_error = type(exc).__name__
        except Exception as exc:  # noqa: BLE001 - the class name is the evidence
            publish_error = f"unexpected:{type(exc).__name__}"
        publish_seconds = round(time.monotonic() - t0, 2)
        _stop_valkey_wait()
        for i in range(5):
            producer.send_task("wp008.noop", args=[f"after-{i}", str(marker)], queue="wp008")
        after = _wait(lambda: sum(_counts(marker, f"after-{i}")[1] for i in range(5)) == 5, 90)
        dup = sum(1 for p in marker.iterdir() if p.name.endswith(".done") and len(p.read_text().splitlines()) > 1)
        return {
            "processed_before_outage": before,
            "publish_during_outage_error": publish_error,
            "publish_seconds_during_outage": publish_seconds,
            "processed_after_restart": after,
            "duplicate_done_markers": dup,
            "during_outage_job_reached_worker": _counts(marker, "during-0")[1] == 1,
        }
    finally:
        _kill_group(w)
        _stop_valkey_wait()


def scenario_bounded() -> dict[str, Any]:
    from app_tasks import app as producer  # noqa: PLC0415

    r = _valkey()
    r.flushdb()
    payload = "x" * 1024
    mem0 = r.info("memory")["used_memory"]
    for i in range(10000):
        producer.send_task("wp008.noop", args=[f"{payload}-{i}", "/nonexistent"], queue="wp008")
    mem1 = r.info("memory")["used_memory"]
    unbounded_len = r.llen("wp008")
    r.flushdb()
    limit = 1000
    accepted = refused = 0
    for i in range(3000):
        if r.llen("wp008") >= limit:  # producer-side bound: Kombu's Redis transport has no maxlen
            refused += 1
            continue
        producer.send_task("wp008.noop", args=[f"{payload}-{i}", "/nonexistent"], queue="wp008")
        accepted += 1
    return {
        "unbounded_queue_length_after_10000": unbounded_len,
        "bytes_per_message_1kib_payload": round((mem1 - mem0) / 10000),
        "bound_limit": limit,
        "accepted": accepted,
        "refused_by_producer_check": refused,
        "queue_length_final": r.llen("wp008"),
    }


def scenario_throughput() -> dict[str, Any]:
    from app_tasks import app as producer  # noqa: PLC0415

    r = _valkey()
    r.flushdb()
    marker = Path(tempfile.mkdtemp(prefix="wp008-thr-"))
    w = _spawn(_worker_cmd(), _worker_env(acks_late=True), LOGS / "throughput-worker.log")
    peak_rss = 0
    try:
        time.sleep(4)
        n = 500
        t0 = time.monotonic()
        for i in range(n):
            producer.send_task("wp008.noop", args=[f"thr-{i}", str(marker)], queue="wp008")
        proc = psutil.Process(w.pid)
        def done_all() -> bool:
            nonlocal peak_rss
            try:
                tree = [proc, *proc.children(recursive=True)]
                peak_rss = max(peak_rss, sum(p.memory_info().rss for p in tree))
            except psutil.Error:
                pass
            return sum(1 for p in marker.iterdir() if p.name.endswith(".done")) == n
        ok = _wait(done_all, 240, step=0.1)
        elapsed = time.monotonic() - t0
        return {
            "jobs": n,
            "completed": ok,
            "seconds": round(elapsed, 2),
            "jobs_per_second": round(n / elapsed, 1),
            "peak_worker_tree_rss_mib": round(peak_rss / 2**20, 1),
        }
    finally:
        _kill_group(w)


def _pg_run(cmd: list[str], **kw: Any) -> None:
    _run(cmd, **kw)


def _pg_connect(timeout: int = 2) -> psycopg.Connection[Any]:
    return psycopg.connect(PG_DSN.replace("connect_timeout=2", f"connect_timeout={timeout}"), autocommit=True)


def _pg_setup() -> None:
    _pg_run(["docker", "start", PG_CONTAINER])
    _wait(lambda: _pg_ping(), 60)
    with _pg_connect() as c:
        c.execute("DROP TABLE IF EXISTS wp008_jobs")
        c.execute(
            """CREATE TABLE wp008_jobs(id bigserial PRIMARY KEY, job_id text NOT NULL,
            kind text NOT NULL, payload_seconds real NOT NULL DEFAULT 0,
            state text NOT NULL DEFAULT 'queued', attempts int NOT NULL DEFAULT 0,
            lease_until timestamptz)"""
        )


def _pg_ping() -> bool:
    try:
        with _pg_connect() as c:
            c.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False


def _pg_enqueue(job: str, kind: str, seconds: float) -> None:
    with _pg_connect() as c:
        c.execute("INSERT INTO wp008_jobs(job_id, kind, payload_seconds) VALUES (%s, %s, %s)", (job, kind, seconds))


def _pg_runner_cmd() -> list[str]:
    return [sys.executable, str(HERE / "pg_runner.py")]


def scenario_pgredelivery() -> dict[str, Any]:
    _pg_setup()
    marker = Path(tempfile.mkdtemp(prefix="wp008-pg-marker-"))
    env = dict(os.environ, WP008_PG_DSN=PG_DSN, WP008_PG_LEASE="10", WP008_MARKER_DIR=str(marker))
    job = "pg-redeliver"
    _pg_enqueue(job, "slow", 8)
    r1 = _spawn(_pg_runner_cmd(), env, LOGS / "pg-w1.log")
    try:
        started = _wait(lambda: _counts(marker, job)[0] >= 1, 60)
        t_kill = time.time()
        _kill_group(r1)
        r2 = _spawn(_pg_runner_cmd(), env, LOGS / "pg-w2.log")
        try:
            finished = _wait(lambda: _counts(marker, job)[1] >= 1, 90)
            t_done = time.time()
            attempts, done = _counts(marker, job)
        finally:
            _kill_group(r2)
        return {
            "started_before_kill": started,
            "attempts": attempts,
            "done": done,
            "seconds_kill_to_done": round(t_done - t_kill, 2) if finished else None,
            "lease_s": 10,
        }
    finally:
        _kill_group(r1)


def scenario_pgthroughput() -> dict[str, Any]:
    _pg_setup()
    marker = Path(tempfile.mkdtemp(prefix="wp008-pgthr-"))
    env = dict(os.environ, WP008_PG_DSN=PG_DSN, WP008_PG_LEASE="10", WP008_MARKER_DIR=str(marker))
    n = 500
    for i in range(n):
        _pg_enqueue(f"pgthr-{i}", "noop", 0)
    t0 = time.monotonic()
    r = _spawn(_pg_runner_cmd(), env, LOGS / "pg-thr.log")
    try:
        ok = _wait(lambda: sum(1 for p in marker.iterdir() if p.name.endswith(".done")) == n, 240, step=0.1)
        elapsed = time.monotonic() - t0
    finally:
        _kill_group(r)
    with _pg_connect() as c:
        row = c.execute("SELECT count(*) FILTER (WHERE state='done') FROM wp008_jobs").fetchone()
    return {"jobs": n, "completed": ok, "done_rows": row[0] if row else None,
            "seconds": round(elapsed, 2), "jobs_per_second": round(n / elapsed, 1)}  # fmt: skip


def main(argv: list[str]) -> int:
    LOGS.mkdir(exist_ok=True)
    wanted = argv or ["versions", "audit", "redelivery", "pgredelivery", "broker", "bounded",
                      "throughput", "pgthroughput"]  # fmt: skip
    marker_root = Path(tempfile.mkdtemp(prefix="wp008-root-"))
    results_path = LOGS / "results.json"
    results: dict[str, Any] = json.loads(results_path.read_text()) if results_path.exists() else {}
    for name in wanted:
        if name == "versions":
            res: Any = scenario_versions()
        elif name == "audit":
            res = scenario_audit()
        elif name == "redelivery":
            res = {
                "acks_late_default_sweep": scenario_redelivery(True, False, 200, "acks-default"),
                "acks_late_tuned_sweep": scenario_redelivery(True, True, 60, "acks-tuned"),
                "acks_late_off": scenario_redelivery(False, False, 120, "early"),
            }
        elif name == "pgredelivery":
            res = scenario_pgredelivery()
        elif name == "broker":
            res = scenario_broker()
        elif name == "bounded":
            res = scenario_bounded()
        elif name == "throughput":
            res = scenario_throughput()
        elif name == "pgthroughput":
            res = scenario_pgthroughput()
        else:
            raise SystemExit(f"unknown scenario {name}")
        RESULTS[name] = res
        results[name] = res
        results_path.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
        print(name, json.dumps(res)[:300], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
