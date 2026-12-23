# SPDX-License-Identifier: AGPL-3.0-only
"""F-027: same-key and same-job contention on a real PostgreSQL server.

Every request runs in its own connection and thread. Tests synchronise on observable
server state (``pg_stat_activity`` shows the waiting backend) and on events in the
request that is held open, never on sleeps alone. Time bounds use the contract's
contention bound plus the declared tolerance below.

Runs only when ``AEGIS_TEST_PG_DSN`` names a disposable server (synthetic data, one
throwaway schema per test). With ``AEGIS_TEST_PG_REQUIRED=1`` (CI) a missing DSN fails
instead of skipping.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from tests import contract_rules as rules
from tests.pg_reference import (
    CONTENTION_BOUND_SECONDS,
    RETRY_AFTER_SECONDS,
    PgCancelService,
    Response,
    create_schema,
)

DSN = os.environ.get("AEGIS_TEST_PG_DSN", "")
REQUIRED = os.environ.get("AEGIS_TEST_PG_REQUIRED") == "1"
# Declared tolerance for wall-clock bounds on shared CI runners.
TOLERANCE_SECONDS = 1.0
# How long a request that must not wait may take at most.
NO_WAIT_SECONDS = 0.5
# F-063: upper bounds for anything that is not itself under test. Every statement of the
# test's own connections ends within STATEMENT_TIMEOUT_MS (far above every wait the tests
# measure: at most the 5 s safety lock timeout); the clean-up waits at most CLEANUP_SECONDS
# for released transactions to end before it terminates them, and the schema drop is bounded
# by a lock timeout. A failed test can therefore never hang the run in its teardown.
STATEMENT_TIMEOUT_MS = 60_000
CLEANUP_SECONDS = 10.0
DROP_LOCK_TIMEOUT = "10s"
# F-063 demonstration only: fail the successive-holder tests while the second transaction
# still holds its lock (``tests/test_pg_contention_teardown.py`` sets it in a subprocess).
FORCE_FAILURE = os.environ.get("AEGIS_F063_FORCE_FAILURE") == "1"

if not DSN:
    if REQUIRED:
        raise RuntimeError("AEGIS_TEST_PG_REQUIRED=1 but AEGIS_TEST_PG_DSN is not set")
    pytest.skip("AEGIS_TEST_PG_DSN not set: no disposable PostgreSQL", allow_module_level=True)

J1 = "00000000-0000-4000-8000-000000000001"
J2 = "00000000-0000-4000-8000-000000000002"
KEY = "synthetic-key-0001"
KEY2 = "synthetic-key-0002"


@dataclass
class Db:
    admin: psycopg.Connection[Any]
    schema: str
    svc: PgCancelService
    held: list[Held] = field(default_factory=list)
    conns: list[psycopg.Connection[Any]] = field(default_factory=list)

    def q(self, query: str, *args: Any) -> list[tuple[Any, ...]]:
        self.admin.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        cur = self.admin.execute(query, args)
        return cur.fetchall() if cur.description is not None else []

    def one(self, query: str, *args: Any) -> Any:
        return self.q(query, *args)[0][0]

    def transitions(self, job: str | None = None) -> int:
        if job is None:
            return int(self.one("SELECT count(*) FROM job_transition"))
        return int(self.one("SELECT count(*) FROM job_transition WHERE job_id = %s", job))

    def records(self) -> list[tuple[str, str, str]]:
        rows = self.q(
            "SELECT principal_id, key, target_id::text FROM idempotency_record"
            " WHERE response IS NOT NULL ORDER BY 1, 2"
        )
        return [(str(a), str(b), str(c)) for a, b, c in rows]

    def status(self, job: str) -> str:
        return str(self.one("SELECT status FROM job WHERE id = %s", job))


def scoped_dsn(schema: str) -> str:
    """Every connection of a test carries the schema as its application name (so that the
    clean-up finds them) and a statement timeout (so that none can wait without bound)."""
    return make_conninfo(
        DSN, application_name=schema, options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}"
    )


def _backends(admin: psycopg.Connection[Any], schema: str) -> list[tuple[Any, ...]]:
    return admin.execute(
        "SELECT pid, state, wait_event_type, wait_event, left(query, 80) FROM pg_stat_activity"
        " WHERE application_name = %s AND pid <> pg_backend_pid() ORDER BY pid",
        [schema],
    ).fetchall()


def _clean_up(d: Db) -> None:
    """Release, close, then terminate whatever the test left open; bounded throughout."""
    for holder in d.held:
        holder.release.set()  # a held first request rolls back or commits at once
    for conn in d.conns:
        if not conn.closed:
            conn.close()  # the server rolls back an open transaction
    deadline = time.monotonic() + CLEANUP_SECONDS
    left = _backends(d.admin, d.schema)
    while left and time.monotonic() < deadline:
        time.sleep(0.1)
        left = _backends(d.admin, d.schema)
    if left:
        print(f"F-063 clean-up: terminating {len(left)} backend(s) still open: {left}")
        d.admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE application_name = %s AND pid <> pg_backend_pid()",
            [d.schema],
        )
    for holder in d.held:
        holder.call.join(CLEANUP_SECONDS)


@pytest.fixture
def db() -> Iterator[Db]:
    schema = f"f027_{uuid.uuid4().hex}"
    admin = psycopg.connect(scoped_dsn(schema), autocommit=True)
    create_schema(admin, schema)
    d = Db(admin, schema, PgCancelService(scoped_dsn(schema), schema))
    d.q("INSERT INTO principal VALUES ('alice', true), ('bob', true)")
    d.q("INSERT INTO job VALUES (%s, 'running'), (%s, 'running')", J1, J2)
    for job in (J1, J2):
        d.q("INSERT INTO job_visibility VALUES (%s, 'alice'), (%s, 'bob')", job, job)
    try:
        yield d
    finally:
        try:
            _clean_up(d)
            admin.execute(sql.SQL("SET lock_timeout = {}").format(sql.Literal(DROP_LOCK_TIMEOUT)))
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        finally:
            admin.close()


class Call(threading.Thread):
    """One request in its own thread and connection."""

    def __init__(self, fn: Callable[..., Response], *args: Any, **kw: Any) -> None:
        super().__init__(daemon=True)
        self.fn, self.args, self.kw = fn, args, kw
        self.pid = 0
        self.connected = threading.Event()
        self.waiting = threading.Event()
        self.waited_for: list[str] = []
        self.result: Response | None = None
        self.error: BaseException | None = None
        self.started_at = self.ended_at = 0.0

    def _on_connect(self, pid: int) -> None:
        self.pid = pid
        self.connected.set()

    def _on_wait(self, phase: str) -> None:
        self.waited_for.append(phase)
        self.waiting.set()

    def run(self) -> None:
        self.started_at = time.monotonic()
        try:
            self.result = self.fn(
                *self.args, on_connect=self._on_connect, on_wait=self._on_wait, **self.kw
            )
        except BaseException as exc:  # recorded for the test to inspect
            self.error = exc
        finally:
            self.ended_at = time.monotonic()

    @property
    def elapsed(self) -> float:
        return self.ended_at - self.started_at

    def response(self, timeout: float = 10) -> Response:
        self.join(timeout)
        assert not self.is_alive(), "request did not finish"
        assert self.error is None, self.error
        assert self.result is not None
        return self.result


class Held:
    """A first request that stops just before COMMIT until the test releases it."""

    def __init__(self, db: Db, principal: str, job: str, key: str | None) -> None:
        self.reached = threading.Event()
        self.release = threading.Event()
        self.commit = True
        self.commit_started = 0.0
        self.call = Call(db.svc.cancel, principal, job, key=key, before_commit=self._hold)
        db.held.append(self)
        self.call.start()
        assert self.reached.wait(10), "first request did not reach its commit point"

    def _hold(self, _conn: psycopg.Connection[Any]) -> bool:
        self.reached.set()
        assert self.release.wait(30)
        if not self.commit_started:
            self.commit_started = time.monotonic()
        return self.commit

    def end(self, *, commit: bool = True) -> None:
        self.commit = commit
        self.release.set()
        self.call.join(10)
        assert not self.call.is_alive()

    def interrupt(self, db: Db) -> None:
        """Lose the connection before COMMIT, as a crash or network loss would."""
        self.commit_started = time.monotonic()
        db.admin.execute("SELECT pg_terminate_backend(%s)", (self.call.pid,))
        self.release.set()
        self.call.join(10)
        assert self.call.error is not None  # the client never got a response


def wait_until_blocked(db: Db, call: Call, timeout: float = 5) -> None:
    """Return once the request has found its key or job taken and is waiting."""
    if not call.waiting.wait(timeout):
        raise AssertionError(f"request never waited: {call.result}")


# ------------------------------------------------------------ contract scenarios on PG


def contract_scenarios() -> list[dict[str, Any]]:
    op = rules.load_contract()["paths"]["/api/v1/jobs/{job_id}/cancel"]["post"]
    scenarios: list[dict[str, Any]] = op["x-aegis-idempotency"]["scenarios"]
    return scenarios


def test_reference_uses_the_contract_bound() -> None:
    op = rules.load_contract()["paths"]["/api/v1/jobs/{job_id}/cancel"]["post"]
    bound = op["x-aegis-idempotency"]["contention-bound"]
    assert (bound["seconds"], bound["retry-after"]) == (
        CONTENTION_BOUND_SECONDS,
        RETRY_AFTER_SECONDS,
    )


# Expected committed state after each scenario: transitions, stored records.
EXPECTED_STATE: dict[str, tuple[int, list[tuple[str, str, str]]]] = {
    "concurrent-repeat-committed": (1, [("alice", KEY, J1)]),
    "concurrent-repeat-rolled-back": (1, [("alice", KEY, J1)]),
    "concurrent-repeat-bound": (1, [("alice", KEY, J1)]),
    "concurrent-other-target": (1, [("alice", KEY, J1)]),
    "concurrent-other-principal": (2, [("alice", KEY, J1), ("bob", KEY, J2)]),
    "concurrent-job-lock-bound": (1, [("alice", KEY, J1)]),
    "concurrent-accumulated-bound": (1, [("bob", KEY2, J1)]),
    "key-reused-elsewhere": (1, [("alice", KEY, J1)]),
    "separate-principal": (1, [("alice", KEY, J1), ("bob", KEY, J1)]),
    "expired-record": (1, [("alice", KEY, J1)]),
}


def run_accumulated(db: Db) -> Response:
    key_holder = Held(db, "alice", J2, KEY)  # holds KEY (for J2)
    job_holder = Held(db, "bob", J1, KEY2)  # holds the row of J1
    waiting = Call(db.svc.cancel, "alice", J1, key=KEY)
    waiting.start()
    wait_until_blocked(db, waiting)
    time.sleep(FIRST_HOLDER_SECONDS)
    key_holder.end(commit=False)
    out = assert_bound_reached(waiting, "job-busy")
    assert waiting.waited_for == ["key", "job"]
    job_holder.end(commit=True)
    return out


def run_concurrent(db: Db, scenario: dict[str, Any]) -> Response:
    name, ending = scenario["name"], scenario["first-request"]
    if name == "concurrent-accumulated-bound":
        return run_accumulated(db)
    first = Held(db, "alice", J1, KEY)
    second_args: dict[str, tuple[str, str, str]] = {
        "concurrent-repeat-committed": ("alice", J1, KEY),
        "concurrent-repeat-rolled-back": ("alice", J1, KEY),
        "concurrent-repeat-bound": ("alice", J1, KEY),
        "concurrent-other-target": ("alice", J2, KEY),
        "concurrent-other-principal": ("bob", J2, KEY),
        "concurrent-job-lock-bound": ("alice", J1, KEY2),
    }
    principal, job, key = second_args[name]
    second = Call(db.svc.cancel, principal, job, key=key)
    second.start()
    if ending == "stays-open":
        out = second.response(CONTENTION_BOUND_SECONDS + TOLERANCE_SECONDS + 5)
        assert first.call.is_alive(), "the first request must still be open"
        if out.status == 409:
            assert second.elapsed >= CONTENTION_BOUND_SECONDS - 0.05
            assert second.elapsed <= CONTENTION_BOUND_SECONDS + TOLERANCE_SECONDS
        else:
            assert second.elapsed <= NO_WAIT_SECONDS  # never waited for A's key
        first.end(commit=True)
        assert first.call.response().status == 202  # the open request is unaffected
        return out
    wait_until_blocked(db, second)
    assert db.records() == [] and db.transitions() == 0  # nothing visible yet
    if ending == "commits":
        first.end(commit=True)
        assert first.call.response().status == 202
    else:
        first.interrupt(db)
    out = second.response()
    # Response ordering: the waiting request was answered only after the first ended.
    assert second.ended_at >= first.commit_started
    assert second.elapsed <= CONTENTION_BOUND_SECONDS + TOLERANCE_SECONDS
    return out


def run_sequential(db: Db, name: str) -> Response:
    first = db.svc.cancel("alice", J1, key=KEY)
    assert (first.status, first.replayed) == (202, False)
    cancel = db.svc.cancel
    match name:
        case "allowed-replay":
            return cancel("alice", J1, key=KEY)
        case "revoked-permission":
            db.q("UPDATE principal SET can_cancel = false WHERE id = 'alice'")
            return cancel("alice", J1, key=KEY)
        case "changed-scope":
            db.q("DELETE FROM job_visibility WHERE principal_id = 'alice' AND job_id = %s", J1)
            return cancel("alice", J1, key=KEY)
        case "unauthenticated":
            return cancel(None, J1, key=KEY)
        case "csrf-failed":
            return cancel("alice", J1, key=KEY, csrf_ok=False)
        case "separate-principal":
            return cancel("bob", J1, key=KEY)
        case "separate-principal-denied":
            db.q("UPDATE principal SET can_cancel = false WHERE id = 'bob'")
            return cancel("bob", J1, key=KEY)
        case "key-reused-elsewhere":
            return cancel("alice", J2, key=KEY)
        case "restored-authorisation":
            db.q("UPDATE principal SET can_cancel = false WHERE id = 'alice'")
            assert cancel("alice", J1, key=KEY).status == 403
            db.q("UPDATE principal SET can_cancel = true WHERE id = 'alice'")
            db.q("UPDATE idempotency_record SET completed_at = now() - interval '23 hours 59 min'")
            return cancel("alice", J1, key=KEY)
        case "expired-record":
            db.q("UPDATE idempotency_record SET completed_at = now() - interval '24 hours 1 s'")
            return cancel("alice", J1, key=KEY)
    raise AssertionError(name)


@pytest.mark.parametrize("scenario", contract_scenarios(), ids=lambda s: s["name"])
def test_contract_scenarios_hold_on_postgresql(db: Db, scenario: dict[str, Any]) -> None:
    name = scenario["name"]
    concurrent = "first-request" in scenario
    out = run_concurrent(db, scenario) if concurrent else run_sequential(db, name)
    assert out.status == scenario["status"]
    assert out.replayed == scenario["replayed"]
    assert out.code == scenario.get("code")
    assert out.retry_after == scenario.get("retry-after")
    if out.status >= 400:
        assert out.body["status"] == out.status
        assert out.body["request_id"] == out.headers["X-Request-ID"]
    transitions, records = EXPECTED_STATE.get(name, (1, [("alice", KEY, J1)]))
    assert db.transitions() == transitions
    assert db.records() == records
    assert db.transitions(J1) == 1  # one committed transition for the job, whatever happened


# --------------------------------------------------------------- rollback and retry


def test_interrupted_request_leaves_nothing_and_the_retry_is_a_first_use(db: Db) -> None:
    first = Held(db, "alice", J1, KEY)
    first.interrupt(db)
    assert (db.transitions(), db.records(), db.status(J1)) == (0, [], "running")
    assert db.one("SELECT count(*) FROM idempotency_record") == 0  # no stale reservation
    retry = db.svc.cancel("alice", J1, key=KEY)
    assert (retry.status, retry.replayed, retry.body["status"]) == (202, False, "cancelling")
    assert (db.transitions(), db.records()) == (1, [("alice", KEY, J1)])


def test_explicit_rollback_releases_a_waiting_request_for_another_target(db: Db) -> None:
    first = Held(db, "alice", J1, KEY)
    second = Call(db.svc.cancel, "alice", J2, key=KEY)
    second.start()
    wait_until_blocked(db, second)
    first.end(commit=False)
    assert isinstance(first.call.error, ConnectionAbortedError)
    out = second.response()
    assert (out.status, out.replayed) == (202, False)
    assert db.records() == [("alice", KEY, J2)]  # the waiting request took the key
    assert (db.transitions(J1), db.transitions(J2), db.status(J1)) == (0, 1, "running")


def test_non_202_results_are_not_stored(db: Db) -> None:
    db.q("UPDATE job SET status = 'succeeded' WHERE id = %s", J1)
    out = db.svc.cancel("alice", J1, key=KEY)
    assert (out.status, out.code) == (409, "job-finished")
    assert db.one("SELECT count(*) FROM idempotency_record") == 0
    assert db.transitions() == 0


def test_many_concurrent_repeats_commit_one_transition(db: Db) -> None:
    db.q("UPDATE job SET status = 'queued' WHERE id = %s", J1)
    first = Held(db, "alice", J1, KEY)
    repeats = [Call(db.svc.cancel, "alice", J1, key=KEY) for _ in range(4)]
    for call in repeats:
        call.start()
    for call in repeats:
        wait_until_blocked(db, call)
    first.end(commit=True)
    outs = [call.response() for call in repeats]
    assert {(o.status, o.replayed, o.body["status"]) for o in outs} == {(202, True, "cancelled")}
    assert (db.transitions(), db.records()) == (1, [("alice", KEY, J1)])


# ----------------------------------------------------------------- other principals


def test_other_principal_same_job_waits_for_the_job_lock_not_the_key(db: Db) -> None:
    first = Held(db, "alice", J1, KEY)
    second = Call(db.svc.cancel, "bob", J1, key=KEY)
    second.start()
    wait_until_blocked(db, second)
    assert second.waited_for == ["job"]  # the job row held by A, not the key
    first.end(commit=True)
    out = second.response()
    assert (out.status, out.replayed, out.body["status"]) == (202, False, "cancelling")
    assert db.transitions() == 1  # B found the job already cancelling
    assert db.records() == [("alice", KEY, J1), ("bob", KEY, J1)]


# ------------------------------------------------------------------- retention start


def test_retention_starts_when_the_202_is_completed(db: Db) -> None:
    db_now = db.one("SELECT clock_timestamp()")
    first = Held(db, "alice", J1, KEY)
    time.sleep(1.0)  # the request stays open for a measurable time before it completes
    first.end(commit=True)
    completed = db.one("SELECT completed_at FROM idempotency_record")
    assert (completed - db_now).total_seconds() >= 0.9


# --------------------------------------------------------------- denial equivalence


@pytest.mark.parametrize(
    "deny",
    ["revoked-permission", "changed-scope", "unauthenticated", "csrf-failed"],
)
def test_denials_are_identical_with_or_without_a_stored_record(db: Db, deny: str) -> None:
    """A denied caller learns nothing about keys: responses match once request IDs are
    normalised, for the bound target and for another target (no 422 leak)."""

    def denied(target: str) -> Response:
        match deny:
            case "unauthenticated":
                return db.svc.cancel(None, target, key=KEY)
            case "csrf-failed":
                return db.svc.cancel("alice", target, key=KEY, csrf_ok=False)
        return db.svc.cancel("alice", target, key=KEY)

    def deny_now() -> None:
        if deny == "revoked-permission":
            db.q("UPDATE principal SET can_cancel = false WHERE id = 'alice'")
        if deny == "changed-scope":
            db.q("DELETE FROM job_visibility WHERE principal_id = 'alice'")

    deny_now()
    without = [denied(J1).normalised(), denied(J2).normalised()]
    db.q("UPDATE principal SET can_cancel = true WHERE id = 'alice'")
    db.q(
        "INSERT INTO job_visibility VALUES (%s, 'alice'), (%s, 'alice') ON CONFLICT DO NOTHING",
        J1,
        J2,
    )
    assert db.svc.cancel("alice", J1, key=KEY).status == 202
    deny_now()
    with_record = [denied(J1).normalised(), denied(J2).normalised()]
    assert without == with_record
    assert all("Idempotent-Replayed" not in h for _, _, h in with_record)


def test_denied_caller_does_not_wait_for_an_open_request(db: Db) -> None:
    first = Held(db, "alice", J1, KEY)
    db.q("UPDATE principal SET can_cancel = false WHERE id = 'alice'")
    out = Call(db.svc.cancel, "alice", J1, key=KEY)
    out.start()
    res = out.response()
    assert (res.status, res.code) == (403, "permission-denied")
    assert out.elapsed <= NO_WAIT_SECONDS
    first.end(commit=True)


def test_server_version_is_reported(db: Db) -> None:
    version = db.one("SHOW server_version")
    print(f"PostgreSQL server_version={version}")
    assert int(str(version).split(".")[0]) >= 16


# --------------------------------------------- one deadline across waits (F-027, rev. 5)

# The first holder ends this long after the waiting request started to wait. A per-wait
# timer (the revision 4 lock_timeout design) would then allow another full bound, so the
# request would take about 1.5 s + 2 s and fail the upper limit below.
FIRST_HOLDER_SECONDS = 1.5


def assert_bound_reached(call: Call, code: str) -> Response:
    out = call.response(CONTENTION_BOUND_SECONDS + TOLERANCE_SECONDS + 5)
    assert (out.status, out.code, out.retry_after) == (409, code, RETRY_AFTER_SECONDS)
    assert call.elapsed >= CONTENTION_BOUND_SECONDS - 0.05
    assert call.elapsed <= CONTENTION_BOUND_SECONDS + TOLERANCE_SECONDS
    return out


def test_waits_for_the_key_and_the_job_share_one_deadline(db: Db) -> None:
    key_holder = Held(db, "alice", J2, KEY2)  # holds KEY2 (for J2)
    job_holder = Held(db, "bob", J1, KEY)  # holds the row of J1
    waiting = Call(db.svc.cancel, "alice", J1, key=KEY2)
    waiting.start()
    wait_until_blocked(db, waiting)
    time.sleep(FIRST_HOLDER_SECONDS)
    key_holder.end(commit=False)  # KEY2 is free; J1 is still held
    assert_bound_reached(waiting, "job-busy")
    assert waiting.waited_for == ["key", "job"]
    job_holder.end(commit=True)
    # Clean rollback: only the job holder's transition and record exist.
    assert (db.transitions(), db.records()) == (1, [("bob", KEY, J1)])
    assert db.one("SELECT count(*) FROM idempotency_record") == 1
    # After release, the same retry succeeds as a first use of KEY2.
    retry = db.svc.cancel("alice", J1, key=KEY2)
    assert (retry.status, retry.replayed, retry.body["status"]) == (202, False, "cancelling")
    assert (db.transitions(), db.records()) == (1, [("alice", KEY2, J1), ("bob", KEY, J1)])


def _native_waiter(db: Db, statement: str, *args: Any) -> tuple[psycopg.Connection[Any], Call]:
    """A plain SQL transaction that queues on a lock the PostgreSQL way (blocking)."""
    conn = db.svc.connect()
    db.conns.append(conn)  # closed by the fixture even if an assertion fails first

    def run(**_: Any) -> Response:
        conn.execute(statement, args)
        return Response(200, {})

    call = Call(run)
    call.start()
    return conn, call


def wait_until_queued(db: Db, conn: psycopg.Connection[Any], timeout: float = 5) -> float:
    """F-075: prove the native transaction is waiting in PostgreSQL's lock queue (its backend
    reports a heavyweight lock wait) before the first holder lets go. Returns the time it
    took to get there."""
    pid = conn.info.backend_pid
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        row = db.admin.execute(
            "SELECT wait_event_type, wait_event FROM pg_stat_activity WHERE pid = %s", [pid]
        ).fetchone()
        if row is not None and row[0] == "Lock":
            return time.monotonic() - started
        time.sleep(0.005)
    raise AssertionError(f"the second holder never queued: {_backends(db.admin, db.schema)}")


class HandOff:
    """F-075: holds the waiting request's next non-blocking attempt for the instant in which
    the lock passes from the first holder to the queued native transaction, so the request
    cannot take the lock in between. For a row lock that instant exists: the first holder's
    UPDATE made a new row version, and the queued transaction must wake and lock that new
    version, while a SKIP LOCKED attempt can lock it first. The gate delays an attempt as the
    scheduler could; it never holds past the request's deadline."""

    def __init__(self, db: Db) -> None:
        self.db = db
        self.open = threading.Event()
        self.open.set()
        self.closed_for = 0.0

    def gate(self, deadline: float) -> None:
        self.open.wait(max(0.0, deadline - time.monotonic()))

    def __enter__(self) -> HandOff:
        self.db.svc.attempt_gate = self.gate
        self.open.clear()
        self._closed_at = time.monotonic()
        return self

    def __exit__(self, *_: object) -> None:
        self.closed_for = time.monotonic() - self._closed_at
        self.open.set()
        self.db.svc.attempt_gate = None


def _end_native(conn: psycopg.Connection[Any], call: Call) -> None:
    """Roll back and close the second holder on every path (F-063). If its statement is
    still waiting, close at once (the server rolls back) instead of waiting for the
    connection's lock."""
    if not call.is_alive():
        conn.rollback()
    conn.close()


def test_successive_holders_of_a_key_do_not_extend_the_bound(db: Db) -> None:
    from tests.pg_reference import KEY_LOCK_CLASS, KEY_LOCK_SQL

    first = Held(db, "alice", J1, KEY)
    waiting = Call(db.svc.cancel, "alice", J1, key=KEY)
    waiting.start()
    wait_until_blocked(db, waiting)
    blocking_sql = KEY_LOCK_SQL.replace("pg_try_advisory_xact_lock", "pg_advisory_xact_lock")
    second_holder, queued = _native_waiter(db, blocking_sql, KEY_LOCK_CLASS, "alice", KEY)
    try:
        queued_after = wait_until_queued(db, second_holder)
        time.sleep(FIRST_HOLDER_SECONDS)
        with HandOff(db) as hand_off:
            first.end(commit=False)  # the queued transaction takes the key lock at once
            queued.response()
        assert not FORCE_FAILURE, "F-063 forced failure while the second holder holds the key"
        assert_bound_reached(waiting, "idempotency-key-in-use")
        print(
            f"F-063/F-075 key: second holder queued after {queued_after:.3f} s, hand-off "
            f"{hand_off.closed_for:.3f} s, waited {waiting.elapsed:.3f} s "
            f"(bound {CONTENTION_BOUND_SECONDS} s)"
        )
    finally:
        _end_native(second_holder, queued)
    assert (db.transitions(), db.one("SELECT count(*) FROM idempotency_record")) == (0, 0)
    retry = db.svc.cancel("alice", J1, key=KEY)
    assert (retry.status, retry.replayed) == (202, False)
    assert (db.transitions(), db.records()) == (1, [("alice", KEY, J1)])


def test_successive_holders_of_a_job_do_not_extend_the_bound(db: Db) -> None:
    first = Held(db, "bob", J1, KEY)
    waiting = Call(db.svc.cancel, "alice", J1, key=KEY2)
    waiting.start()
    wait_until_blocked(db, waiting)
    second_holder, queued = _native_waiter(db, "SELECT 1 FROM job WHERE id = %s FOR UPDATE", J1)
    try:
        queued_after = wait_until_queued(db, second_holder)
        time.sleep(FIRST_HOLDER_SECONDS)
        with HandOff(db) as hand_off:
            # The queued transaction wakes and locks the new row version; the gate keeps the
            # waiting request's SKIP LOCKED attempt out of that instant (F-075).
            first.end(commit=True)
            queued.response()
        assert not FORCE_FAILURE, "F-063 forced failure while the second holder holds the row"
        assert_bound_reached(waiting, "job-busy")
        print(
            f"F-063/F-075 job: second holder queued after {queued_after:.3f} s, hand-off "
            f"{hand_off.closed_for:.3f} s, waited {waiting.elapsed:.3f} s "
            f"(bound {CONTENTION_BOUND_SECONDS} s)"
        )
    finally:
        _end_native(second_holder, queued)
    assert (db.transitions(), db.records()) == (1, [("bob", KEY, J1)])
    retry = db.svc.cancel("alice", J1, key=KEY2)
    assert (retry.status, retry.replayed, retry.body["status"]) == (202, False, "cancelling")
    assert db.transitions() == 1


def test_a_request_past_its_deadline_still_takes_a_free_lock(db: Db) -> None:
    """At least one attempt is made at each step; no spurious 409 after a long key wait."""
    holder = Held(db, "alice", J2, KEY2)
    waiting = Call(db.svc.cancel, "alice", J1, key=KEY2)
    waiting.start()
    wait_until_blocked(db, waiting)
    time.sleep(CONTENTION_BOUND_SECONDS - 0.1)
    holder.end(commit=False)
    out = waiting.response()
    assert (out.status, out.replayed) == (202, False)
    assert waiting.elapsed <= CONTENTION_BOUND_SECONDS + TOLERANCE_SECONDS
    assert db.records() == [("alice", KEY2, J1)]


# ------------------------------------------- contention stays distinct from failures


def test_unrelated_query_failures_are_not_reported_as_contention(db: Db) -> None:
    db.q("ALTER TABLE job_transition RENAME TO job_transition_moved")
    with pytest.raises(psycopg.errors.UndefinedTable):
        db.svc.cancel("alice", J1, key=KEY)
    assert db.one("SELECT count(*) FROM idempotency_record") == 0  # rolled back


def test_an_unexpected_lock_wait_is_an_error_not_a_409(db: Db) -> None:
    """A blocking wait outside the two contention steps hits the safety lock_timeout and
    fails as an internal error. Contention is only a failed attempt at the deadline."""
    from tests.pg_reference import SAFETY_LOCK_TIMEOUT_MS

    blocker = db.svc.connect()
    db.conns.append(blocker)
    blocker.execute("LOCK TABLE idempotency_record IN SHARE MODE")
    call = Call(db.svc.cancel, "alice", J1, key=KEY)
    call.start()
    call.join(SAFETY_LOCK_TIMEOUT_MS / 1000 + 5)
    blocker.rollback()
    blocker.close()
    assert isinstance(call.error, psycopg.errors.LockNotAvailable)
    assert call.result is None
    assert call.elapsed >= SAFETY_LOCK_TIMEOUT_MS / 1000 - 0.05
    assert (db.transitions(), db.one("SELECT count(*) FROM idempotency_record")) == (0, 0)
