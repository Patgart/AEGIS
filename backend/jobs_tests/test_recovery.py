# SPDX-License-Identifier: AGPL-3.0-only
"""F-146: a killed worker's job is recovered by another worker's own loop, with no manual reconcile."""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from jobs import store
from jobs.worker import Worker

CHILD = Path(__file__).resolve().parent / "worker_child.py"
BACKEND = Path(__file__).resolve().parents[1]


def test_a_killed_worker_is_recovered_without_a_manual_reconcile(
    connect: Any, schema: str, tmp_path: Path
) -> None:
    setup = connect()
    job_id, _ = store.enqueue(setup, "slow", {}, queue_bound=10)
    marker = tmp_path / "started"
    child = subprocess.Popen(
        [sys.executable, str(CHILD), schema, str(marker)],
        cwd=BACKEND,
        env={**os.environ, "PYTHONPATH": str(BACKEND)},
    )
    try:
        deadline = time.time() + 30
        while not marker.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert marker.exists(), "the child worker never started the job"
        child.send_signal(signal.SIGKILL)
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()

    def quick(payload: Any, check: Any) -> dict[str, str]:
        check()
        return {"by": "survivor"}

    survivor = Worker(connect(), {"slow": quick}, lease_s=2, reconcile_every_s=0.2)
    stop = threading.Event()
    thread = threading.Thread(target=survivor.run, args=(stop,), kwargs={"idle_s": 0.05})
    thread.start()
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            row = setup.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()
            if row and row[0] == "succeeded":
                break
            time.sleep(0.1)
    finally:
        stop.set()
        thread.join(timeout=20)
    status, attempts = setup.execute(
        "SELECT status, attempts FROM jobs WHERE id = %s", (job_id,)
    ).fetchone()
    assert status == "succeeded"
    assert attempts == 2
    assert setup.execute("SELECT count(*) FROM job_results").fetchone()[0] == 1
    assert setup.execute("SELECT result FROM job_results").fetchone()[0] == {"by": "survivor"}
