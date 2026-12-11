"""WP-008-03 evidence: leased worker, retries, pending cap and restore parking.

Real PostgreSQL with the runtime role (worker) and the migrator role (park-pending).
Synthetic reports only (DR-002). World from test_identity: Tenant A (admin alice),
Tenant B (admin bob).
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.core.config import Settings
from app.core.database import create_db_engine
from app.reports import processing, worker
from app.reports.worker import Worker
from tests.integration import test_identity
from tests.integration.test_identity import World, audit_rows, login, run_cli, settings_for
from tests.integration.test_report_processing import add_domain, final_state, one
from tests.integration.test_reports import client_for, submit, synthetic

world = test_identity.world


def worker_settings(world: World, **overrides: Any) -> Settings:
    values: dict[str, Any] = {"report_intake_enabled": True, "report_worker_retry_seconds": 1}
    values.update(overrides)
    return settings_for(world.db, **values)


@pytest.fixture
def engine(world: World) -> Iterator[Engine]:
    e = create_db_engine(worker_settings(world))
    yield e
    e.dispose()


@pytest.fixture
def clients(world: World) -> Iterator[dict[uuid.UUID, tuple[TestClient, str]]]:
    add_domain(world, world.tenant_a, "example.com")
    add_domain(world, world.tenant_b, "example.com")
    with client_for(world) as a, client_for(world) as b:
        yield {world.tenant_a: (a, login(a, "alice")), world.tenant_b: (b, login(b, "bob"))}


def put(clients: dict[uuid.UUID, tuple[TestClient, str]], tenant: uuid.UUID, n: int) -> uuid.UUID:
    client, csrf = clients[tenant]
    r = submit(client, csrf, tenant, synthetic(n))
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


def su(world: World, sql: str, *args: object) -> None:
    with test_identity.superuser(world.db) as c:
        c.execute(sql, args)


def job(world: World, intake: uuid.UUID) -> tuple[object, ...]:
    return one(
        world,
        "SELECT state, attempts, worker, last_error_code FROM aegis.report_jobs "
        "WHERE intake_id = %s",
        intake,
    )


def effects(world: World, intake: uuid.UUID) -> int:
    count = one(world, "SELECT count(*) FROM aegis.aggregate_reports WHERE intake_id = %s", intake)
    return int(count[0])  # type: ignore[call-overload]


def expire_lease(world: World, intake: uuid.UUID) -> None:
    su(
        world,
        "UPDATE aegis.report_jobs SET lease_until = now() - interval '1 second' "
        "WHERE intake_id = %s",
        intake,
    )


def make_due(world: World, intake: uuid.UUID) -> None:
    su(
        world,
        "UPDATE aegis.report_jobs SET available_at = now() - interval '1 second' "
        "WHERE intake_id = %s",
        intake,
    )


def test_worker_applies_one_job_and_then_idles(world: World, engine: Engine, clients) -> None:  # type: ignore[no-untyped-def]
    intake = put(clients, world.tenant_a, 1)
    w = Worker(engine, worker_settings(world), "w1")
    assert w.run_once() is True
    assert final_state(world, intake) == ("applied", None, "done", 0)
    assert job(world, intake) == ("done", 1, "w1", None)
    assert effects(world, intake) == 1
    assert w.run_once() is False
    events = audit_rows(world, "report.processed")
    assert [(e[1], e[3], e[4]) for e in events] == [
        ("system", world.tenant_a, {"outcome": "applied"})
    ]


def test_runtime_role_sees_only_its_tenant_jobs_and_claims_return_ids_only(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
) -> None:
    put(clients, world.tenant_a, 1)
    put(clients, world.tenant_b, 2)
    with engine.connect() as conn, conn.begin():
        # The migrator-only policies do not apply to the runtime role.
        assert conn.execute(text("SELECT count(*) FROM report_jobs")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM report_pending_payloads")).scalar_one() == 0
        conn.execute(
            text("SELECT set_config('aegis.tenant_id', :t, true)"), {"t": str(world.tenant_a)}
        )
        assert conn.execute(text("SELECT count(*) FROM report_jobs")).scalar_one() == 1
    w = Worker(engine, worker_settings(world), "w1")
    claims = [w.claim(), w.claim(), w.claim()]
    assert claims[2] is None
    assert {c.tenant_id for c in claims if c} == {world.tenant_a, world.tenant_b}
    with engine.connect() as conn:
        cols = conn.execute(text("SELECT * FROM report_job_claim('x', 5)")).keys()
    assert list(cols) == ["claimed_intake", "claimed_tenant", "attempt"]


def test_dead_worker_lease_is_reclaimed_with_one_effect_and_fenced(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
) -> None:
    intake = put(clients, world.tenant_a, 1)
    settings = worker_settings(world)
    dead, alive = Worker(engine, settings, "dead"), Worker(engine, settings, "alive")
    stale = dead.claim()  # the worker dies holding the lease
    assert stale is not None
    assert alive.run_once() is False  # lease still valid: not claimable
    expire_lease(world, intake)
    assert alive.run_once() is True
    assert job(world, intake) == ("done", 2, "alive", None)
    assert effects(world, intake) == 1
    # The first worker resumes with its stale claim: fenced by the attempt number.
    with engine.connect() as conn, conn.begin():
        dead._begin(conn, stale)
        assert dead._owns(conn, stale) is False
    assert effects(world, intake) == 1


def test_lease_expiry_during_processing_does_not_hand_the_job_to_another_worker(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
) -> None:
    intake = put(clients, world.tenant_a, 1)
    settings = worker_settings(world)
    slow, other = Worker(engine, settings, "slow"), Worker(engine, settings, "other")
    claim = slow.claim()
    assert claim is not None
    expire_lease(world, intake)  # slow worker: the lease ran out before it locked the job
    with engine.connect() as conn, conn.begin():
        slow._begin(conn, claim)
        assert slow._owns(conn, claim)  # still its attempt; row lock held until commit
        assert other.claim() is None  # SKIP LOCKED: the expired lease is not stealable
        assert processing.process_intake(conn, settings, claim.intake_id) is not None
    assert other.run_once() is False
    assert job(world, intake) == ("done", 1, "slow", None)
    assert effects(world, intake) == 1


def test_concurrent_workers_apply_each_report_exactly_once(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
) -> None:
    intakes = [put(clients, t, n) for n in range(12) for t in (world.tenant_a, world.tenant_b)]
    settings = worker_settings(world)
    barrier = threading.Barrier(4)
    errors: list[BaseException] = []

    def drain(name: str) -> None:
        try:
            w = Worker(engine, settings, name)
            barrier.wait()
            while w.run_once():
                pass
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=drain, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    for intake in intakes:
        assert final_state(world, intake) == ("applied", None, "done", 0)
        assert effects(world, intake) == 1
    assert one(world, "SELECT count(*), sum(attempts) FROM aegis.report_jobs") == (24, 24)
    assert len(audit_rows(world, "report.processed")) == 24


def test_failure_is_retried_with_backoff_then_applied(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    intake = put(clients, world.tenant_a, 1)
    real = processing.decide
    calls = {"n": 0}

    def flaky(*args: Any, **kwargs: Any) -> processing.Outcome:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient")
        return real(*args, **kwargs)

    monkeypatch.setattr(processing, "decide", flaky)
    w = Worker(engine, worker_settings(world, report_worker_retry_seconds=600), "w1")
    assert w.run_once() is True
    assert job(world, intake) == ("queued", 1, None, "RuntimeError")
    assert final_state(world, intake)[:2] == ("pending", None)
    assert one(
        world,
        "SELECT available_at > now() + interval '590 seconds' FROM aegis.report_jobs "
        "WHERE intake_id = %s",
        intake,
    ) == (True,)
    assert w.run_once() is False  # backoff
    make_due(world, intake)
    assert w.run_once() is True
    assert final_state(world, intake) == ("applied", None, "done", 0)
    assert job(world, intake) == ("done", 2, "w1", None)
    assert effects(world, intake) == 1


def test_retries_exhausted_quarantines_and_deletes_bytes(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    intake = put(clients, world.tenant_a, 1)

    def broken(*args: Any, **kwargs: Any) -> processing.Outcome:
        raise RuntimeError("always")

    monkeypatch.setattr(processing, "decide", broken)
    w = Worker(engine, worker_settings(world, report_worker_max_attempts=2), "w1")
    assert w.run_once() is True
    assert job(world, intake)[:2] == ("queued", 1)
    make_due(world, intake)
    assert w.run_once() is True
    assert final_state(world, intake) == ("quarantined", "retries_exhausted", "done", 0)
    assert effects(world, intake) == 0
    events = audit_rows(world, "report.processed")
    assert [e[4] for e in events] == [{"outcome": "quarantined", "reason": "retries_exhausted"}]


def test_input_that_kills_workers_is_quarantined_after_max_claims(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
) -> None:
    intake = put(clients, world.tenant_a, 1)
    settings = worker_settings(world, report_worker_max_attempts=2)
    for name in ("crash1", "crash2"):
        assert Worker(engine, settings, name).claim() is not None  # dies mid-processing
        expire_lease(world, intake)
    w = Worker(engine, settings, "w3")
    assert w.run_once() is True  # attempt 3 > 2: not processed again
    assert final_state(world, intake) == ("quarantined", "retries_exhausted", "done", 0)
    assert job(world, intake)[:2] == ("done", 3)
    assert effects(world, intake) == 0


def test_sweeper_expires_pending_bytes_after_the_cap(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
) -> None:
    old, fresh, busy = (put(clients, world.tenant_a, n) for n in (1, 2, 3))
    su(
        world,
        "UPDATE aegis.report_pending_payloads SET stored_at = now() - interval '25 hours' "
        "WHERE intake_id = ANY(%s)",
        [old, busy],
    )
    settings = worker_settings(world)
    w = Worker(engine, settings, "sweeper")
    holder = Worker(engine, settings, "holder")
    claim = None
    while claim is None or claim.intake_id != busy:
        claim = holder.claim()
        assert claim is not None
    with engine.connect() as conn, conn.begin():
        holder._begin(conn, claim)
        assert holder._owns(conn, claim)
        assert w.sweep() == 1  # busy is being processed: skipped, not waited for
    assert final_state(world, old) == ("expired_unprocessed", None, "done", 0)
    assert final_state(world, fresh)[0] == "pending"
    assert final_state(world, busy)[0] == "pending"
    events = audit_rows(world, "report.expired")
    assert [(e[1], e[3], e[4]) for e in events] == [
        ("system", world.tenant_a, {"outcome": "expired_unprocessed"})
    ]
    assert w.sweep() == 1  # busy is no longer locked and is still over the cap
    assert final_state(world, busy) == ("expired_unprocessed", None, "done", 0)


def migrator(world: World) -> Settings:
    return world.settings.model_copy(
        update={
            "db_user": world.db.migrator,
            "db_password_file": world.db.migrator_password_file,
        }
    )


def test_park_pending_after_restore_and_identical_resubmission_requeues_once(
    world: World,
    engine: Engine,
    clients,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    done = put(clients, world.tenant_a, 1)
    lost_a, lost_b = put(clients, world.tenant_a, 2), put(clients, world.tenant_b, 3)
    w = Worker(engine, worker_settings(world), "w1")
    claim = w.claim()
    while claim is not None and claim.intake_id != done:
        su(
            world,
            "UPDATE aegis.report_jobs SET state = 'queued' WHERE intake_id = %s",
            claim.intake_id,
        )
        claim = w.claim()
    assert claim is not None
    with engine.connect() as conn, conn.begin():
        w._begin(conn, claim)
        assert w._owns(conn, claim)
        processing.process_intake(conn, w.settings, done)
    # A logical backup carries no pending bytes (scripts/backup.sh); simulate the restore.
    su(world, "DELETE FROM aegis.report_pending_payloads")
    assert w.run_once() is False  # jobs without bytes are never claimed

    assert run_cli(world.settings, monkeypatch, "", "park-pending") == 1  # runtime: refused
    assert run_cli(migrator(world), monkeypatch, "", "park-pending") == 0
    assert final_state(world, lost_a)[:3] == ("needs_resubmission", None, "parked")
    assert final_state(world, lost_b)[:3] == ("needs_resubmission", None, "parked")
    assert final_state(world, done)[:3] == ("applied", None, "done")
    assert len(audit_rows(world, "report.parked")) == 2
    assert run_cli(migrator(world), monkeypatch, "", "park-pending") == 0  # idempotent
    assert len(audit_rows(world, "report.parked")) == 2
    assert w.run_once() is False

    client, csrf = clients[world.tenant_a]
    first = submit(client, csrf, world.tenant_a, synthetic(2))
    again = submit(client, csrf, world.tenant_a, synthetic(2))
    assert (first.status_code, first.json()["outcome"]) == (200, "requeued")
    assert (again.status_code, again.json()["outcome"]) == (200, "duplicate")
    assert job(world, lost_a) == ("queued", 0, None, None)
    assert w.run_once() is True
    assert w.run_once() is False  # lost_b stays parked until Tenant B resubmits
    assert final_state(world, lost_a) == ("applied", None, "done", 0)
    assert effects(world, lost_a) == 1
    assert final_state(world, lost_b)[:3] == ("needs_resubmission", None, "parked")


def test_worker_refuses_to_start_with_intake_disabled(world: World) -> None:
    assert worker.main([], settings_for(world.db)) == 2


def test_worker_once_drains_and_exits(world: World, clients) -> None:  # type: ignore[no-untyped-def]
    intakes = [put(clients, world.tenant_a, n) for n in (1, 2)]
    assert worker.main(["--once"], worker_settings(world)) == 0
    for intake in intakes:
        assert final_state(world, intake) == ("applied", None, "done", 0)
