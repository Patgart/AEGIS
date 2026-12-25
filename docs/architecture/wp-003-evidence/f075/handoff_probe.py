# SPDX-License-Identifier: AGPL-3.0-only
"""F-075 instrumentation (COORD-20261222-PO-025): the row-lock hand-off of
``test_successive_holders_of_a_job_do_not_extend_the_bound`` on a disposable PostgreSQL.

Run from ``backend/`` (needs psycopg and ``tests.pg_reference``)::

    AEGIS_TEST_PG_DSN=... uv run --no-sync python -I -B \\
        ../docs/architecture/wp-003-evidence/f075/handoff_probe.py --container <pg container>

Each trial repeats the test's sequence with real transactions: bob's request holds job J1
before COMMIT; alice's request (``FOR UPDATE SKIP LOCKED`` attempts until its 2 s deadline)
waits; a native ``SELECT ... FOR UPDATE`` queues behind bob. The probe records whether and
when the native transaction is queued (``pg_stat_activity`` lock wait), when bob commits,
when the native transaction has the row, and alice's outcome and elapsed time.

To widen the instant in which the lock passes from bob to the native transaction (bob's UPDATE
made a new row version that the woken transaction must still lock), the probe can suspend the
native backend with SIGSTOP for ``--stall`` seconds right after bob's COMMIT (``docker exec
<container> kill -STOP <pid>``; a disposable container only). Modes:

- ``as-before``: the test's sequence at ``c88e3b9`` (no gate);
- ``gated``: the corrected test's ``HandOff`` gate (alice's next attempt waits until the native
  transaction holds the row, never past her deadline).

Expected for ``lock=job``: with a stall, ``as-before`` lets alice take the new row version (202,
the F-075 failure) and ``gated`` always gives the 409 ``job-busy`` at the bound. ``lock=key``
repeats the key test's hand-off (advisory lock, first holder rolls back): PostgreSQL grants a
released heavyweight lock to the queued waiter at release time, so even a stalled waiter keeps
it and alice gets ``idempotency-key-in-use`` in both modes. Synthetic data only;
one throwaway schema per trial, dropped afterwards.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
import uuid
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

# The reference service lives in backend/tests (test-only); -I leaves the cwd off sys.path.
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[4] / "backend"))
from tests.pg_reference import (
    KEY_LOCK_CLASS,
    KEY_LOCK_SQL,
    PgCancelService,
    create_schema,
)

J1 = "00000000-0000-4000-8000-000000000001"


def signal_backend(container: str, sig: str, pid: int) -> None:
    # Fixed program and arguments; the container is the operator's disposable test server.
    subprocess.run(["docker", "exec", container, "kill", sig, str(pid)], check=True)  # noqa: S603, S607


def trial(dsn: str, container: str, stall: float, gated: bool, lock: str) -> dict[str, Any]:
    schema = f"f075_{uuid.uuid4().hex}"
    scoped = make_conninfo(dsn, application_name=schema)
    admin = psycopg.connect(scoped, autocommit=True)
    create_schema(admin, schema)
    admin.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    admin.execute("INSERT INTO principal VALUES ('alice', true), ('bob', true)")
    admin.execute("INSERT INTO job VALUES (%s, 'running')", [J1])
    admin.execute("INSERT INTO job_visibility VALUES (%s, 'alice'), (%s, 'bob')", [J1, J1])
    svc = PgCancelService(scoped, schema)
    reached, release = threading.Event(), threading.Event()
    marks: dict[str, float] = {}
    out: dict[str, Any] = {}

    def hold(_conn: Any) -> bool:
        reached.set()
        release.wait(30)
        return lock == "job"  # the key test's first holder rolls back, the job test's commits

    # job: bob holds the row of J1; key: alice holds her own key (as in the two tests)
    first_principal, first_key = ("bob", "k-bob") if lock == "job" else ("alice", "k-alice")

    def first() -> None:
        try:
            out["bob"] = svc.cancel(first_principal, J1, key=first_key, before_commit=hold).status
        except ConnectionAbortedError:
            out["bob"] = "rolled back"  # the key case: the first holder lets go by rollback
        marks["bob_committed"] = time.monotonic()

    waiting_now = threading.Event()

    def second() -> None:
        started = time.monotonic()
        key = "k-alice" if lock == "key" else "k-alice-2"
        res = svc.cancel("alice", J1, key=key, on_wait=lambda _p: waiting_now.set())
        out["alice"] = (res.status, res.body.get("code"))
        out["alice_elapsed"] = time.monotonic() - started

    native = svc.connect()
    native_pid = native.info.backend_pid

    def queue() -> None:
        if lock == "job":
            native.execute("SELECT 1 FROM job WHERE id = %s FOR UPDATE", [J1])
        else:
            blocking = KEY_LOCK_SQL.replace("pg_try_advisory_xact_lock", "pg_advisory_xact_lock")
            native.execute(blocking, [KEY_LOCK_CLASS, "alice", "k-alice"])
        marks["native_locked"] = time.monotonic()

    t1 = threading.Thread(target=first)
    t1.start()
    reached.wait(10)
    t2 = threading.Thread(target=second)
    t2.start()
    waiting_now.wait(5)
    t3 = threading.Thread(target=queue)
    t3.start()
    started = time.monotonic()
    queued = None
    while time.monotonic() - started < 5:
        row = admin.execute(
            "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [native_pid]
        ).fetchone()
        if row and row[0] == "Lock":
            queued = time.monotonic() - started
            break
        time.sleep(0.005)
    time.sleep(1.5)
    gate = threading.Event()
    gate.set()
    if gated:
        gate.clear()
        svc.attempt_gate = lambda deadline: gate.wait(max(0.0, deadline - time.monotonic()))
    if stall:
        signal_backend(container, "-STOP", native_pid)
    release.set()
    t1.join(10)
    if stall:
        time.sleep(stall)
        signal_backend(container, "-CONT", native_pid)
    t3.join(10)
    gate.set()
    svc.attempt_gate = None
    t2.join(10)
    native.rollback()
    native.close()
    admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    admin.close()
    hand_off = marks.get("native_locked", 0) - marks.get("bob_committed", 0)
    return {
        "queued_after_s": None if queued is None else round(queued, 3),
        "hand_off_s": round(hand_off, 3),
        "bob": out.get("bob"),
        "alice": out.get("alice"),
        "alice_elapsed_s": round(out.get("alice_elapsed", 0), 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--container", required=True)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--stalls", default="0,0.3")
    args = parser.parse_args()
    dsn = os.environ["AEGIS_TEST_PG_DSN"]
    failures = 0
    for lock in ("job", "key"):
        for stall in [float(s) for s in args.stalls.split(",")]:
            for mode in ("as-before", "gated"):
                outcomes = []
                for _ in range(args.trials):
                    result = trial(dsn, args.container, stall, mode == "gated", lock)
                    outcomes.append(result["alice"])
                    print(f"lock={lock} stall={stall} mode={mode} {result}", flush=True)
                n409 = sum(1 for o in outcomes if o and o[0] == 409)
                print(f"SUMMARY lock={lock} stall={stall} mode={mode}: 409 {n409}/{len(outcomes)}")
                if mode == "gated" and n409 != len(outcomes):
                    failures += 1
    print("F-075 hand-off probe:", "PASS" if failures == 0 else "FAIL")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
