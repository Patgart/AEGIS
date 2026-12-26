# SPDX-License-Identifier: AGPL-3.0-only
"""The role table as tests (PO-044): the runner works as the least-privileged application role.

A fresh login-less role gets exactly the rights the runner needs on its schema. Each operation runs
inside `SET ROLE` on a connection that is the owner underneath, so the grants, not the owner, are
what is tested. DDL must be refused.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors

from jobs import scheduler, store
from jobs.worker import Outcome, Worker

from .conftest import _dsn

SCHEMA_SQL_PATH = Path(__file__).resolve().parents[1] / "jobs" / "schema.sql"


@pytest.fixture
def app_role(schema: str) -> Iterator[str]:
    role = f"jt_app_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(_dsn(), autocommit=True) as admin:
        admin.execute(f"CREATE ROLE {role} NOLOGIN")
        admin.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
        admin.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {schema}.jobs TO {role}")
        admin.execute(f"GRANT SELECT, INSERT, DELETE ON {schema}.job_results TO {role}")
        admin.execute(f"GRANT SELECT, INSERT, UPDATE ON {schema}.job_schedules TO {role}")
        admin.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {schema} TO {role}")
    try:
        yield role
    finally:
        with psycopg.connect(_dsn(), autocommit=True) as admin:
            admin.execute(f"DROP OWNED BY {role}")
            admin.execute(f"DROP ROLE {role}")


@pytest.fixture
def as_app(connect: Any, app_role: str) -> Any:
    conn = connect()
    conn.execute(f"SET ROLE {app_role}")
    return conn


def test_the_application_role_runs_the_whole_queue_path(as_app: Any) -> None:
    job_id, _ = store.enqueue(as_app, "a", {}, queue_bound=10, dedup_key="k")
    assert store.claim(as_app, lease_s=30, max_running=5) is not None
    assert Worker(lambda: as_app, {"a": lambda p, c: {"ok": 1}}).run_once() == Outcome("idle")
    assert (
        as_app.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        == "running"
    )


def test_the_application_role_commits_and_reconciles(as_app: Any) -> None:
    store.enqueue(as_app, "a", {}, queue_bound=10)
    claim = store.claim(as_app, lease_s=30, max_running=5)
    assert claim is not None
    store.commit(as_app, claim.id, claim.token, {"ok": True})
    assert as_app.execute("SELECT count(*) FROM job_results").fetchone()[0] == 1
    assert store.reconcile(as_app)["returned"] == 0


def test_the_application_role_runs_the_scheduler_pass(as_app: Any, connect: Any) -> None:
    scheduler.add_schedule(as_app, "digest", "digest", 60, {}, first_due_epoch=0)
    assert scheduler.tick(connect(), as_app, queue_bound=10)["enqueued"] == 1


def test_the_application_role_cannot_change_the_schema(as_app: Any) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        as_app.execute("CREATE TABLE attack (id int)")
    with pytest.raises(errors.InsufficientPrivilege):
        as_app.execute("DROP TABLE jobs")


def test_the_application_role_renews_fails_and_cancels(as_app: Any) -> None:
    store.enqueue(as_app, "a", {}, queue_bound=10)
    claim = store.claim(as_app, lease_s=30, max_running=5)
    assert claim is not None
    store.renew(as_app, claim.id, claim.token, lease_s=30)
    assert store.fail(as_app, claim.id, claim.token, "retryable") == "queued"
    store.enqueue(as_app, "b", {}, queue_bound=10)
    claim = store.claim(as_app, lease_s=30, max_running=5)
    assert claim is not None
    assert store.request_cancel(as_app, claim.id) == "cancelling"
    store.finish_cancelled(as_app, claim.id, claim.token)
    assert as_app.execute("SELECT count(*) FROM jobs WHERE status = 'cancelled'").fetchone()[0] == 1


def test_the_application_role_purges_finished_jobs(as_app: Any) -> None:
    store.enqueue(as_app, "a", {}, queue_bound=10)
    claim = store.claim(as_app, lease_s=30, max_running=5)
    assert claim is not None
    store.commit(as_app, claim.id, claim.token, {})
    as_app.execute("UPDATE jobs SET updated_at = now() - interval '2 days'")
    assert store.purge_finished(as_app, older_than_s=3600) == 1
    assert as_app.execute("SELECT count(*) FROM job_results").fetchone()[0] == 0


def test_the_migration_role_creates_the_schema_and_the_app_role_gets_nothing_by_default(
    schema: str,
) -> None:
    """aegis_migrator (ADR-005) applies migration N to a fresh schema it owns. Until a grant is
    made, the application role can use none of it."""
    suffix = uuid.uuid4().hex[:12]
    mig, app, fresh = f"jt_mig_{suffix}", f"jt_app0_{suffix}", f"{schema}_m{suffix}"
    with psycopg.connect(_dsn(), autocommit=True) as admin:
        admin.execute(f"CREATE ROLE {mig} NOLOGIN")
        admin.execute(f"CREATE ROLE {app} NOLOGIN")
        admin.execute(f"CREATE SCHEMA {fresh} AUTHORIZATION {mig}")
        admin.execute(f"GRANT USAGE ON SCHEMA {fresh} TO {app}")
    try:
        with psycopg.connect(_dsn(), autocommit=True) as conn:
            conn.execute(f"SET ROLE {mig}")
            conn.execute(f"SET search_path = {fresh}")
            conn.execute(SCHEMA_SQL_PATH.read_text())
            owner = conn.execute(
                "SELECT tableowner FROM pg_tables WHERE tablename = 'jobs' AND schemaname = %s",
                (fresh,),
            ).fetchone()[0]  # type: ignore[index]
            assert owner == mig
        with psycopg.connect(_dsn(), autocommit=True) as conn:
            conn.execute(f"SET ROLE {app}")
            conn.execute(f"SET search_path = {fresh}")
            with pytest.raises(errors.InsufficientPrivilege):
                store.enqueue(conn, "a", {}, queue_bound=10)
    finally:
        with psycopg.connect(_dsn(), autocommit=True) as admin:
            admin.execute(f"DROP SCHEMA {fresh} CASCADE")
            admin.execute(f"DROP OWNED BY {app}")
            admin.execute(f"DROP ROLE {app}")
            admin.execute(f"DROP OWNED BY {mig}")
            admin.execute(f"DROP ROLE {mig}")
