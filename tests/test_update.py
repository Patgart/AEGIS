"""An update fills the fields that older versions did not store."""

import sqlite3
import time

from aegis import sync
from aegis.store import Store

D = "example.com"
END = int(time.time()) - 86400


def report(**more):
    return {"policy_domain": D, "org": "r", "report_id": "1", "begin": END - 86399, "end": END, "policy": {"p": "none"},
            "records": [{"ip": "8.8.1.7", "count": 4, "disposition": "none", "dkim_aligned": True, "spf_aligned": False,
                         "header_from": D, "dkim": [], "spf": [], **more}]}


def test_reports_of_an_older_version_are_completed_once(store, tmp_path):
    sync.add_domain(store, D)
    now = int(time.time())
    with store.db() as db:
        db.execute("INSERT INTO mailboxes (id, name, kind, config, secret, full_scan_at) VALUES (1,'m','ews','{}','',5), (2,'n','ews','{}','',5)")
        sync.save_report(db, 1, D, report())
        for key, status, age in (("new", "report", 3), ("old", "report", 40), ("other", "ignored", 3)):
            db.execute("INSERT INTO messages VALUES (1,?,?,?,NULL,?,NULL)", (key, status, D, now - age * 86400))
    raw = sqlite3.connect(store.path)
    raw.execute("DROP INDEX reports_sender")
    for table, column in (("records", "envelope_to"), ("records", "override"), ("reports", "detail"), ("reports", "sent_by"), ("reports", "auth")):
        raw.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    raw.commit()
    raw.close()

    new = Store(tmp_path / "data", tmp_path / "secrets")
    with new.db() as db:
        assert {r["key"] for r in db.execute("SELECT key FROM messages")} == {"old", "other"}, "older mail may have lost its report"
        assert db.execute("SELECT full_scan_at FROM mailboxes").fetchone()[0] is None
        full = report(envelope_to="partner.example", override="arc")
        assert not sync.save_report(db, 2, D, full), "another mailbox must not change stored reports"
        assert sync.save_report(db, 1, D, full)
        assert not sync.save_report(db, 1, D, report()), "only once"
        assert [tuple(r) for r in db.execute("SELECT count, envelope_to, override FROM records")] == [(4, "partner.example", "arc")]
    Store(tmp_path / "data", tmp_path / "secrets")
    with new.db() as db:
        assert db.execute("SELECT count(*) FROM messages").fetchone()[0] == 2


def test_stored_reports_from_the_future_are_removed(store, tmp_path):
    sync.add_domain(store, D)
    with store.db() as db:
        sync.save_report(db, None, D, report())
        sync.save_report(db, None, D, {**report(), "report_id": "later", "end": int(time.time()) + 400 * 86400})
        db.execute("UPDATE settings SET value='0.16.0' WHERE key='version'")
    with Store(tmp_path / "data", tmp_path / "secrets").db() as db:
        assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 1
