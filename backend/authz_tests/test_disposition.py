# SPDX-License-Identifier: AGPL-3.0-only
"""R15 evidence rule and the append-only disposition row (D1-D4, DEC-030/032, DEC-085)."""

from typing import Any

import psycopg
import pytest

from authz import store
from authz_tests.conftest import new_user

INSTALL = "synthetic-installation"


def _enrol(
    c: Any, user: Any, *, token_version: Any = 1, state: Any = "completed", target: Any = None
) -> None:
    now_row = c.execute("SELECT now()").fetchone()[0]
    c.execute(
        "UPDATE authz.test_enrolment SET state = %s, token_version = %s,"
        " completed_at = %s WHERE singleton = 1",
        (state, token_version, now_row),
    )
    c.execute("UPDATE authz.test_account SET created_at = %s WHERE id = %s", (now_row, user))
    c.execute(
        "INSERT INTO authz.test_event (id, actor_id, action, outcome, target, occurred_at)"
        " VALUES (1, %s, 'enrolment-completed', 'success', %s, %s)",
        (user, target or f"token-version:{token_version}", now_row),
    )


def test_r15_vectors_from_the_rule(conn: Any, app: Any, mig: Any) -> None:
    u = new_user(conn, "u")
    _enrol(conn, u)
    rows = store._evidence_rows(mig.cursor())
    assert store.evaluate_r15(rows).condition == "proven"
    assert store.evaluate_r15([]).condition == "missing"
    conn.execute("UPDATE authz.test_enrolment SET token_version = 2")
    assert store.evaluate_r15(store._evidence_rows(mig.cursor())).condition == "superseded"


def test_append_only_and_app_role_cannot_write(conn: Any, app: Any, mig: Any) -> None:
    u = new_user(conn, "u")
    _enrol(conn, u)
    seq, cond = store.record_disposition(mig, installation=INSTALL)
    assert (seq, cond) == (1, "proven")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE authz.r15_disposition SET condition = 'missing'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("DELETE FROM authz.r15_disposition")
    conn.execute("SET ROLE authz_app")
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO authz.r15_disposition (sequence, rule, installation,"
                " condition, evidence_digest, row_digest) VALUES"
                " (9, 'R15/1', 'x', 'proven', repeat('a',64), repeat('b',64))"
            )
    finally:
        conn.execute("RESET ROLE")


def test_migration_role_records_and_nobody_is_bound(conn: Any, app: Any, mig: Any) -> None:
    u = new_user(conn, "u")
    _enrol(conn, u)
    store.record_disposition(mig, installation=INSTALL)
    assert conn.execute("SELECT count(*) FROM authz.binding").fetchone()[0] == 0


def test_missing_or_foreign_or_tampered_rows_are_refused(conn: Any, app: Any, mig: Any) -> None:
    cur = mig.cursor()
    assert store.governing_disposition(cur, INSTALL) == "no-r15-disposition"
    u = new_user(conn, "u")
    _enrol(conn, u)
    store.record_disposition(mig, installation=INSTALL)
    assert store.governing_disposition(cur, "other-installation") == "r15-disposition-foreign"
    conn.execute("ALTER TABLE authz.r15_disposition DISABLE TRIGGER r15_disposition_no_change")
    conn.execute("UPDATE authz.r15_disposition SET condition = 'missing'")
    conn.execute("ALTER TABLE authz.r15_disposition ENABLE TRIGGER r15_disposition_no_change")
    assert store.governing_disposition(cur, INSTALL) == "r15-disposition-invalid"


def test_changed_evidence_is_stale_and_a_new_evaluation_appends(
    conn: Any, app: Any, mig: Any
) -> None:
    u = new_user(conn, "u")
    _enrol(conn, u)
    store.record_disposition(mig, installation=INSTALL)
    conn.execute("DELETE FROM authz.test_event")
    cur = mig.cursor()
    assert store.governing_disposition(cur, INSTALL) == "r15-disposition-stale"
    seq, cond = store.record_disposition(mig, installation=INSTALL)
    assert (seq, cond) == (2, "missing")
    assert conn.execute("SELECT count(*) FROM authz.r15_disposition").fetchone()[0] == 2
    assert store.governing_disposition(cur, INSTALL) == (2, "missing")
