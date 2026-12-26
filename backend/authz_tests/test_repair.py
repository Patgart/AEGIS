# SPDX-License-Identifier: AGPL-3.0-only
"""Host-only administrator repair (H1-H8, DEC-030, F-066): prepare, then one revalidated commit."""

import threading
from typing import Any

import psycopg
import pytest

from authz import store
from authz.audit import DraftAuditSink
from authz_tests.conftest import bind_admin, new_user
from authz_tests.test_disposition import INSTALL


def _record(c: Any) -> tuple[int, str]:
    return store.record_disposition(c, installation=INSTALL)


def test_repair_grants_only_the_named_active_account(conn: Any, app: Any, mig: Any) -> None:
    target = new_user(conn, "target")
    _record(mig)  # no evidence: missing, so nobody is bound by the migration
    prepared = store.prepare_repair(
        mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
    )
    assert store.commit_repair(mig, prepared) == "granted"
    bound = conn.execute(
        "SELECT principal_id FROM authz.binding b JOIN authz.role r"
        " ON r.id = b.role_id WHERE r.builtin_key = 'platform_administrator'"
        " AND b.revoked_at IS NULL"
    ).fetchall()
    assert [row[0] for row in bound] == [target]


def test_refused_when_a_restricted_administrator_is_bound(conn: Any, app: Any, mig: Any) -> None:
    admin = new_user(conn, "admin", restricted=True)
    bind_admin(conn, admin)
    with pytest.raises(store.RefusedError) as exc:
        store.prepare_repair(
            mig, username="admin", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
        )
    assert exc.value.reason == "restricted-administrator"


def test_refused_when_not_confirmed_and_the_refusal_is_audited(
    conn: Any, app: Any, mig: Any
) -> None:
    new_user(conn, "target")
    _record(mig)
    with pytest.raises(store.RefusedError) as exc:
        store.prepare_repair(
            mig, username="target", typed="wrong", installation=INSTALL, invoker="uid:1000"
        )
    assert exc.value.reason == "not-confirmed"
    row = conn.execute(
        "SELECT detail FROM authz.audit_draft"
        " WHERE action = 'administrator-repaired' AND outcome = 'refused'"
    ).fetchone()
    assert row[0] == "not-confirmed"  # committed although the repair was refused


def test_no_disposition_is_refused(conn: Any, app: Any, mig: Any) -> None:
    new_user(conn, "target")
    with pytest.raises(store.RefusedError) as exc:
        store.prepare_repair(
            mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
        )
    assert exc.value.reason == "no-r15-disposition"


def test_target_disabled_between_prepare_and_commit(conn: Any, app: Any, mig: Any) -> None:
    target = new_user(conn, "target")
    _record(mig)
    prepared = store.prepare_repair(
        mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
    )
    conn.execute("UPDATE authz.test_account SET is_active = false WHERE id = %s", (target,))
    assert store.commit_repair(mig, prepared) == "target-inactive"
    assert conn.execute("SELECT count(*) FROM authz.binding").fetchone()[0] == 0


def test_disposition_superseded_between_prepare_and_commit(conn: Any, app: Any, mig: Any) -> None:
    new_user(conn, "target")
    _record(mig)
    prepared = store.prepare_repair(
        mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
    )
    _record(mig)  # a newer row governs now
    assert store.commit_repair(mig, prepared) == "r15-disposition-changed"
    assert conn.execute("SELECT count(*) FROM authz.binding").fetchone()[0] == 0


def test_concurrent_repairs_exactly_one_grants(conn: Any, app: Any, mig: Any, dsn: Any) -> None:
    new_user(conn, "first")
    new_user(conn, "second")
    _record(mig)
    p1 = store.prepare_repair(
        mig, username="first", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
    )
    p2 = store.prepare_repair(
        mig, username="second", typed=INSTALL, installation=INSTALL, invoker="uid:1001"
    )
    results: list[str] = []

    def run(prepared: store.PreparedRepair) -> None:
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute("SET ROLE authz_migration")
            results.append(store.commit_repair(c, prepared))

    threads = [threading.Thread(target=run, args=(p,)) for p in (p1, p2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["concurrent-change", "granted"]
    assert conn.execute("SELECT count(*) FROM authz.binding").fetchone()[0] == 1


def test_grant_and_audit_are_atomic(conn: Any, app: Any, mig: Any, monkeypatch: Any) -> None:
    new_user(conn, "target")
    _record(mig)
    prepared = store.prepare_repair(
        mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
    )
    real_write = DraftAuditSink.write

    def failing(self: Any, cur: Any, *, action: Any, actor: Any, subject: Any, detail: Any) -> None:
        if action == "administrator-repaired":
            raise RuntimeError("audit store unavailable")
        real_write(self, cur, action=action, actor=actor, subject=subject, detail=detail)

    monkeypatch.setattr(DraftAuditSink, "write", failing)
    with pytest.raises(RuntimeError):
        store.commit_repair(mig, prepared)
    assert conn.execute("SELECT count(*) FROM authz.binding").fetchone()[0] == 0
    assert conn.execute("SELECT version FROM authz.binding_set").fetchone()[0] == 0


def test_rerun_after_success_is_refused(conn: Any, app: Any, mig: Any) -> None:
    new_user(conn, "target")
    _record(mig)
    prepared = store.prepare_repair(
        mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
    )
    assert store.commit_repair(mig, prepared) == "granted"
    with pytest.raises(store.RefusedError) as exc:
        store.prepare_repair(
            mig, username="target", typed=INSTALL, installation=INSTALL, invoker="uid:1000"
        )
    assert exc.value.reason == "administrator-exists"
