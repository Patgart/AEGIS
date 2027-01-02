"""Reads mailboxes in the background and stores what the reports say."""

import hashlib
import json
import logging
import re
import threading
from datetime import UTC, datetime, timedelta

from .connectors import connect
from .connectors.base import MessageError, StepError
from .parser import Parser, ParserFailed
from .store import FUTURE, now

log = logging.getLogger("aegis.sync")

INTERVAL = 15 * 60
WINDOW = timedelta(days=396)  # 13 months
OVERLAP = timedelta(days=3)
FULL_SCAN = 24 * 3600  # catches mail that was moved into the folder later
RETRY = 3 * 3600  # the pause before a message is tried again grows by this
PAUSES = 8  # at most a day. AEGIS never gives up, because the server may have been the reason
IN_A_ROW = 3  # with so many failures, the problem is the server and not the message
SUBJECT = re.compile(r"report[\s-]*domain|report-id|submitter:|dmarc", re.I)
FILE = re.compile(r"\.(xml|json|gz|zip)$", re.I)


def is_candidate(connector, ref) -> bool:
    if SUBJECT.search(ref.subject):
        return True
    return ref.has_attachments and any(FILE.search(n) and "!" in n for n in connector.attachment_names(ref))


def owner(db, policy_domain):
    """The most specific added domain that covers the domain named in the report."""
    labels = policy_domain.split(".")
    names = [".".join(labels[i:]) for i in range(len(labels))]
    marks = ",".join("?" * len(names))
    row = db.execute(f"SELECT name FROM domains WHERE name IN ({marks}) ORDER BY length(name) DESC", names).fetchone()
    return row["name"] if row else None


def run_test(store, mailbox_id) -> bool:
    """Run every check. Only a complete pass switches the connection on."""
    with store.db() as db:
        row = db.execute("SELECT * FROM mailboxes WHERE id=?", (mailbox_id,)).fetchone()
    steps, ok = [], False
    try:
        with connect(row["kind"], json.loads(row["config"]), store.decrypt(row["secret"])) as c:
            for check in c.checks():
                steps.append(vars(check))
        ok = True
    except StepError as e:
        steps.append({"step": e.step, "ok": False, "text": e.advice, "detail": e.detail})
    except Exception as e:
        log.exception("Mailbox test failed unexpectedly")
        steps.append({"step": "error", "ok": False, "text": "Unexpected error in AEGIS. See the container log.",
                      "detail": f"{type(e).__name__}: {e}"[:500]})
    with store.db() as db:
        db.execute("UPDATE mailboxes SET test_result=?, tested_at=?, enabled=? WHERE id=?",
                   (json.dumps(steps), now(), int(ok), mailbox_id))
    return ok


class Syncer:
    def __init__(self, store, on_new_reports=lambda: None):
        self.store, self.on_new_reports = store, on_new_reports
        self._wake, self._stop = threading.Event(), threading.Event()
        self._requested, self._lock = set(), threading.Lock()
        self._thread = threading.Thread(target=self._loop, name="sync", daemon=True)

    def start(self):
        # An update may have interrupted a pass, so continue at once instead of after the usual pause.
        with self.store.db() as db:
            db.execute("UPDATE mailboxes SET progress=NULL")
            self._requested |= {r["id"] for r in db.execute("SELECT id FROM mailboxes WHERE enabled=1")}
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=8)

    @property
    def alive(self):
        return self._thread.is_alive()

    def request(self, mailbox_id):
        with self._lock:
            self._requested.add(mailbox_id)
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            with self._lock:
                requested, self._requested = self._requested, set()
            with self.store.db() as db:
                rows = db.execute("SELECT id, last_try FROM mailboxes WHERE enabled=1").fetchall()
            for row in rows:
                if row["id"] in requested or (row["last_try"] or 0) + INTERVAL <= now():
                    try:
                        self.sync(row["id"])
                    except Exception:
                        log.exception("Reading mailbox %s failed unexpectedly", row["id"])
                        self._update(row["id"], progress=None,
                                     last_error=json.dumps({"step": "error", "text": "Unexpected error in AEGIS. "
                                                            "See the container log.", "detail": ""}))
                if self._stop.is_set():
                    return
            self._wake.wait(20)

    def _update(self, mailbox_id, **values):
        columns = ", ".join(f"{k}=?" for k in values)
        with self.store.db() as db:
            db.execute(f"UPDATE mailboxes SET {columns} WHERE id=?", (*values.values(), mailbox_id))

    def sync(self, mailbox_id):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM mailboxes WHERE id=?", (mailbox_id,)).fetchone()
            if row is None:
                return
            seen = {r["key"] for r in db.execute("SELECT key FROM messages WHERE mailbox_id=?", (mailbox_id,))}
            seen |= {r["key"] for r in db.execute("SELECT key FROM retries WHERE mailbox_id=? AND tried+min(tries,?)*?>?", (mailbox_id, PAUSES, RETRY, now()))}
        started = now()
        self._update(mailbox_id, last_try=started, progress="Connecting")
        full = (row["full_scan_at"] or 0) + FULL_SCAN <= started
        since = datetime.now(UTC) - WINDOW
        if not full and row["last_ok"]:
            since = max(since, datetime.fromtimestamp(row["last_ok"], UTC) - OVERLAP)
        done = failures = 0
        try:
            with connect(row["kind"], json.loads(row["config"]), self.store.decrypt(row["secret"])) as c, Parser() as parser:
                for ref in c.messages(since):
                    if self._stop.is_set():
                        self._update(mailbox_id, progress=None)
                        return
                    key = hashlib.sha256(ref.id.encode()).hexdigest()
                    if key in seen:
                        continue
                    try:
                        if not self._message(mailbox_id, key, ref, c, parser):
                            return  # the mailbox was removed meanwhile
                        failures = 0
                    except StepError as e:
                        if e.busy or e.step in ("sign-in", "tls"):
                            raise
                        # One message must not keep AEGIS from reading the others. It is noted first, so that the next pass gets further.
                        self._failed(mailbox_id, key, ref, e)
                        failures += 1
                        if failures >= IN_A_ROW:
                            raise
                    seen.add(key)
                    done += 1
                    if done % 10 == 0:
                        self._update(mailbox_id, progress=f"{done} new messages checked, now at {ref.received:%Y-%m-%d}")
        except StepError as e:
            self._update(mailbox_id, progress=None, last_error=json.dumps(
                {"step": e.step, "text": e.advice, "detail": e.detail}))
            return
        values = {"last_ok": started, "last_error": None, "progress": None}
        if full:
            # A domain added during this pass needs another one, so the mark must not be set then.
            with self.store.db() as db:
                db.execute("UPDATE mailboxes SET full_scan_at=? WHERE id=? AND scan_request=?",
                           (started, mailbox_id, row["scan_request"]))
        self._update(mailbox_id, **values)
        if done and full:
            self.on_new_reports()
        self._purge()

    def _message(self, mailbox_id, key, ref, connector, parser) -> bool:
        status, domain, detail, auth, parsed = "ignored", None, None, None, {"reports": [], "tls": []}
        try:
            if is_candidate(connector, ref):
                parsed = parser.parse(connector.fetch(ref))
                auth = parsed["auth"]
                if parsed["errors"]:
                    status, detail = "error", "; ".join(parsed["errors"])[:500]
        except (MessageError, ParserFailed) as e:
            status, detail = "error", str(e)[:500]
        except StepError:
            raise
        except Exception as e:
            log.exception("Reading a message failed unexpectedly")
            raise StepError("read", "Unexpected error in AEGIS. See the container log.", type(e).__name__) from e
        with self.store.db() as db:
            if not db.execute("SELECT 1 FROM mailboxes WHERE id=?", (mailbox_id,)).fetchone():
                return False
            db.execute("DELETE FROM retries WHERE mailbox_id=? AND key=?", (mailbox_id, key))
            found = [(save_report, r) for r in parsed["reports"]] + [(save_tls, r) for r in parsed["tls"]]
            future = [r for _, r in found if r["end"] > now() + FUTURE]
            if future:
                status, detail = "error", "The report is dated in the future"
            for save, report in found:
                if report in future:
                    continue
                domain = report["policy_domain"][:253]
                claimed = owner(db, domain)
                if claimed is None:
                    status = "unclaimed"  # only name and date are kept
                elif status != "unclaimed":
                    status = "report" if save(db, mailbox_id, claimed, report) else "duplicate"
                else:
                    save(db, mailbox_id, claimed, report)
            db.execute("INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?)",
                       (mailbox_id, key, status, domain, detail, int(ref.received.timestamp()), auth))
        return True

    def _failed(self, mailbox_id, key, ref, e):
        """Try this message again later."""
        detail, received = f"{e.advice} {e.detail}".strip()[:500], int(ref.received.timestamp())
        with self.store.db() as db:
            if not db.execute("SELECT 1 FROM mailboxes WHERE id=?", (mailbox_id,)).fetchone():
                return
            db.execute("INSERT INTO retries VALUES (?,?,1,?,?,?) ON CONFLICT DO UPDATE SET tries=tries+1, tried=excluded.tried, detail=excluded.detail",
                       (mailbox_id, key, now(), received, detail))

    def _purge(self):
        limit = now() - int(WINDOW.total_seconds())
        with self.store.db() as db:
            db.execute("DELETE FROM reports WHERE end < ?", (limit - 7 * 86400,))
            db.execute("DELETE FROM tls_reports WHERE end < ?", (limit - 7 * 86400,))
            db.execute("DELETE FROM messages WHERE received < ?", (limit - 7 * 86400,))
            db.execute("DELETE FROM retries WHERE received < ?", (limit - 7 * 86400,))


def save_report(db, mailbox_id, domain, r) -> bool:
    cursor = db.execute(
        "INSERT OR IGNORE INTO reports (domain, policy_domain, org, report_id, begin, end, policy, mailbox_id, sent_by, auth, detail) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,2)",
        (domain, r["policy_domain"], r["org"], r["report_id"], r["begin"], r["end"], json.dumps(r["policy"]), mailbox_id,
         r.get("sent_by"), r.get("auth")))
    report = cursor.lastrowid
    if not cursor.rowcount:
        # When a removed mailbox is connected again, its reports follow the choice of reporters made there.
        db.execute("UPDATE reports SET mailbox_id=? WHERE policy_domain=? AND org=? AND report_id=? AND begin=? AND mailbox_id IS NULL",
                   (mailbox_id, r["policy_domain"], r["org"], r["report_id"], r["begin"]))
        # A report from before 0.12.0 lacks some fields. The same mailbox delivers them when it is read again.
        old = db.execute("SELECT id FROM reports WHERE policy_domain=? AND org=? AND report_id=? AND begin=? AND detail<2 AND mailbox_id=?",
                         (r["policy_domain"], r["org"], r["report_id"], r["begin"], mailbox_id)).fetchone()
        if old is None:
            return False
        report = old["id"]
        db.execute("UPDATE reports SET sent_by=?, auth=?, detail=2 WHERE id=?", (r.get("sent_by"), r.get("auth"), report))
        db.execute("DELETE FROM records WHERE report=?", (report,))
    db.executemany(
        "INSERT INTO records (report, ip, count, disposition, dkim_aligned, spf_aligned, header_from, dkim, spf, envelope_to, override) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(report, x["ip"], x["count"], x["disposition"], int(x["dkim_aligned"]), int(x["spf_aligned"]),
          x["header_from"], json.dumps(x["dkim"]), json.dumps(x["spf"]), x.get("envelope_to"), x.get("override")) for x in r["records"]])
    return True


def save_tls(db, mailbox_id, domain, r) -> bool:
    values = (domain, r["policy_domain"][:253], r["org"], r["report_id"], r["begin"], r["end"], r["type"], r["mode"], r["ok"], r["failed"], json.dumps(r["failures"]),
              mailbox_id, r.get("sent_by"), r.get("auth"))
    if db.execute("INSERT OR IGNORE INTO tls_reports (domain, policy_domain, org, report_id, begin, end, type, mode, ok, failed, failures, mailbox_id, "
                  "sent_by, auth) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values).rowcount:
        return True
    db.execute("UPDATE tls_reports SET mailbox_id=? WHERE policy_domain=? AND org=? AND report_id=? AND begin=? AND type=? AND mailbox_id IS NULL",
               (mailbox_id, r["policy_domain"][:253], r["org"], r["report_id"], r["begin"], r["type"]))
    return False


def request_full_scan(db):
    db.execute("UPDATE mailboxes SET full_scan_at=NULL, scan_request=scan_request+1")


def add_domain(store, name):
    """Add the domain and forget its unclaimed messages, so that the next pass reads them again."""
    with store.db() as db:
        db.execute("INSERT OR IGNORE INTO domains (name, added_at) VALUES (?,?)", (name, now()))
        for table in ("reports", "tls_reports"):
            db.execute(f"UPDATE {table} SET domain=? WHERE (policy_domain=? OR substr(policy_domain, -?)=?) "
                       "AND length(domain) < length(?)", (name, name, len(name) + 1, "." + name, name))
        db.execute("DELETE FROM messages WHERE status='unclaimed'")
        request_full_scan(db)


def remove_domain(store, name):
    with store.db() as db:
        # Reports of a subdomain go back to the domain above it, if that one is monitored.
        above = owner(db, name.partition(".")[2])
        for table in ("reports", "tls_reports"):
            if above:
                db.execute(f"UPDATE {table} SET domain=? WHERE domain=?", (above, name))
            db.execute(f"DELETE FROM {table} WHERE domain=?", (name,))
        db.execute("DELETE FROM messages WHERE domain=? OR domain LIKE ?", (name, "%." + name))
        db.execute("DELETE FROM domains WHERE name=?", (name,))
        for table in ("domain_state", "extra_names", "log_names", "log_looks", "dns_records", "dns_changes", "findings", "acknowledged", "alerts_sent", "claims", "decisions"):
            db.execute(f"DELETE FROM {table} WHERE domain=?", (name,))
        request_full_scan(db)
