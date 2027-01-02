"""SQLite storage and encryption of stored credentials."""

import json
import logging
import os
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet

from . import __version__

log = logging.getLogger("aegis.store")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  session_epoch INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS mailboxes (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
  config TEXT NOT NULL, secret BLOB NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 0,       -- set only by a passed test
  test_result TEXT, tested_at INTEGER,
  last_ok INTEGER, last_try INTEGER, last_error TEXT,
  full_scan_at INTEGER,                     -- last complete pass over the whole window
  scan_request INTEGER NOT NULL DEFAULT 0,  -- raised to ask for another complete pass
  progress TEXT);
CREATE TABLE IF NOT EXISTS messages (
  mailbox_id INTEGER NOT NULL REFERENCES mailboxes(id) ON DELETE CASCADE,
  key TEXT NOT NULL,                        -- SHA-256 of the server's message ID
  status TEXT NOT NULL,                     -- report, duplicate, unclaimed, ignored, error
  domain TEXT, detail TEXT, received INTEGER, auth TEXT,
  PRIMARY KEY (mailbox_id, key));
CREATE TABLE IF NOT EXISTS retries (         -- messages that could not be read so far
  mailbox_id INTEGER NOT NULL REFERENCES mailboxes(id) ON DELETE CASCADE,
  key TEXT NOT NULL, tries INTEGER NOT NULL, tried INTEGER NOT NULL, received INTEGER NOT NULL, detail TEXT NOT NULL,
  PRIMARY KEY (mailbox_id, key));
CREATE INDEX IF NOT EXISTS messages_status ON messages(status, domain);
CREATE TABLE IF NOT EXISTS domains (
  name TEXT PRIMARY KEY, added_at INTEGER NOT NULL,
  dns TEXT, dns_checked_at INTEGER);         -- both unused since 0.2.0
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY, domain TEXT NOT NULL, policy_domain TEXT NOT NULL,
  org TEXT NOT NULL, report_id TEXT NOT NULL, begin INTEGER NOT NULL, end INTEGER NOT NULL,
  policy TEXT NOT NULL,
  mailbox_id INTEGER REFERENCES mailboxes(id) ON DELETE SET NULL,
  UNIQUE (policy_domain, org, report_id, begin));
CREATE INDEX IF NOT EXISTS reports_domain ON reports(domain, end);
CREATE TABLE IF NOT EXISTS records (
  report INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  ip TEXT NOT NULL, count INTEGER NOT NULL, disposition TEXT,
  dkim_aligned INTEGER NOT NULL, spf_aligned INTEGER NOT NULL,
  header_from TEXT, dkim TEXT, spf TEXT);
CREATE INDEX IF NOT EXISTS records_report ON records(report);
CREATE TABLE IF NOT EXISTS tls_reports (    -- about encrypted delivery to the domain, one row for each policy in a report
  id INTEGER PRIMARY KEY, domain TEXT NOT NULL, policy_domain TEXT NOT NULL,
  org TEXT NOT NULL, report_id TEXT NOT NULL, begin INTEGER NOT NULL, end INTEGER NOT NULL,
  type TEXT NOT NULL, mode TEXT NOT NULL,   -- sts, tlsa or none; mode of the MTA-STS policy
  ok INTEGER NOT NULL, failed INTEGER NOT NULL, failures TEXT NOT NULL,  -- list of [kind, server, count]
  mailbox_id INTEGER REFERENCES mailboxes(id) ON DELETE SET NULL,
  sent_by TEXT, auth TEXT, vouched INTEGER NOT NULL DEFAULT 0,  -- as for reports
  UNIQUE (policy_domain, org, report_id, begin, type));
CREATE INDEX IF NOT EXISTS tls_reports_domain ON tls_reports(domain, end);
CREATE INDEX IF NOT EXISTS tls_reports_sender ON tls_reports(mailbox_id, org, sent_by, auth);
CREATE TABLE IF NOT EXISTS domain_state (
  domain TEXT PRIMARY KEY, due INTEGER NOT NULL DEFAULT 0, checked_at INTEGER, result TEXT);
CREATE TABLE IF NOT EXISTS extra_names (domain TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (domain, name));
CREATE TABLE IF NOT EXISTS log_names (domain TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (domain, name));  -- from certificate logs
CREATE TABLE IF NOT EXISTS log_looks (domain TEXT PRIMARY KEY, due INTEGER NOT NULL, at INTEGER, error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dns_records (
  domain TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
  value TEXT, since INTEGER, checked_at INTEGER, error TEXT,
  pending TEXT, pending_at INTEGER,         -- a new value that was seen only once so far
  PRIMARY KEY (domain, kind, name));
CREATE TABLE IF NOT EXISTS dns_changes (
  id INTEGER PRIMARY KEY, domain TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
  old TEXT NOT NULL, new TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS dns_changes_domain ON dns_changes(domain, at);
CREATE TABLE IF NOT EXISTS findings (
  domain TEXT NOT NULL, key TEXT NOT NULL, area TEXT NOT NULL, severity TEXT NOT NULL,
  title TEXT NOT NULL, text TEXT NOT NULL, fix TEXT NOT NULL, record TEXT NOT NULL,
  since INTEGER NOT NULL, PRIMARY KEY (domain, key));
CREATE TABLE IF NOT EXISTS acknowledged (    -- findings that somebody knows and accepts; monitor.py ends this when they get worse or are over
  domain TEXT NOT NULL, key TEXT NOT NULL, area TEXT NOT NULL, severity TEXT NOT NULL, about TEXT,
  person TEXT NOT NULL, note TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (domain, key));
CREATE TABLE IF NOT EXISTS alerts_sent (
  recipient TEXT NOT NULL, domain TEXT NOT NULL, key TEXT NOT NULL, level INTEGER NOT NULL,
  title TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (recipient, domain, key));
CREATE TABLE IF NOT EXISTS hosts (
  ip TEXT PRIMARY KEY, name TEXT NOT NULL, due INTEGER NOT NULL);  -- confirmed name of a sending server, or ''
CREATE TABLE IF NOT EXISTS decisions (
  domain TEXT NOT NULL, sender TEXT NOT NULL, decision TEXT NOT NULL, by TEXT NOT NULL, at INTEGER NOT NULL,
  PRIMARY KEY (domain, sender));
CREATE TABLE IF NOT EXISTS reporters (       -- chosen by an administrator as a basis for advice
  mailbox_id INTEGER NOT NULL REFERENCES mailboxes(id) ON DELETE CASCADE, org TEXT NOT NULL, sent_by TEXT NOT NULL,
  PRIMARY KEY (mailbox_id, org, sent_by));
CREATE TABLE IF NOT EXISTS invitations (
  token TEXT PRIMARY KEY,                   -- SHA-256 of the token in the link
  email TEXT NOT NULL, role TEXT NOT NULL, expires INTEGER NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE);  -- set when the link only renews a password
CREATE TABLE IF NOT EXISTS claims (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, domain TEXT NOT NULL,
  code TEXT NOT NULL, created_at INTEGER NOT NULL, looked_at INTEGER,
  proven_at INTEGER, how TEXT, preview TEXT, PRIMARY KEY (user_id, domain));
"""

# Columns added after the first version of their table: (table, column, definition)
ADDED = (
    ("findings", "seen", "INTEGER NOT NULL DEFAULT 0"),  # last check that really found it
    ("findings", "about", "TEXT"),  # list of the names or senders it is about, NULL until the first check after the update
    ("dns_changes", "outcome", "TEXT"),  # result of the 14-day watch
    ("dns_changes", "confirmed_by", "TEXT"),  # who said that the change was meant, NULL while nobody did
    ("dns_changes", "note", "TEXT NOT NULL DEFAULT ''"),  # a comment, with the name of its author
    ("dns_changes", "note_by", "TEXT NOT NULL DEFAULT ''"),
    ("domains", "use", "TEXT NOT NULL DEFAULT ''"),  # what the domain is used for, see senders.USES
    ("users", "role", "TEXT NOT NULL DEFAULT 'admin'"),  # admin or user; the first account was always the administrator
    ("users", "email", "TEXT NOT NULL DEFAULT ''"),
    ("users", "alerts", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "weekly", "INTEGER NOT NULL DEFAULT 0"),  # 1 for a weekly mail about the domains
    ("users", "totp", "BLOB"),  # encrypted secret for one-time codes, NULL when they are off
    ("users", "totp_new", "BLOB"),  # not yet confirmed
    ("users", "totp_used", "INTEGER NOT NULL DEFAULT 0"),  # time step of the last accepted code
    ("users", "recovery", "TEXT"),  # hashes of the unused recovery codes
    ("mailboxes", "trusted", "INTEGER NOT NULL DEFAULT 0"),  # 1 when an administrator trusts all its reporters, also new ones
    ("records", "envelope_to", "TEXT"),  # domain of the recipient, if the receiver names it
    ("records", "override", "TEXT"),  # why the receiver did not follow the policy, arc for a valid ARC seal
    ("reports", "detail", "INTEGER NOT NULL DEFAULT 0"),  # 1 when its records have the two columns above, 2 with those below
    ("reports", "auth", "TEXT"),  # what the mailbox says about the DMARC result of the mail that brought the report
    ("reports", "sent_by", "TEXT"),  # domain that sent this mail, NULL if the mail was gone before AEGIS stored it
    ("reports", "vouched", "INTEGER NOT NULL DEFAULT 0"),  # 1 if it was trusted when its mailbox was removed
)
# An administrator chose the reporter. Anybody can write any name into a report, so the sending domain belongs to the choice. Reports that
# were stored without it follow the choice for their name.
CHOSEN = ("(EXISTS (SELECT 1 FROM mailboxes m WHERE m.id=r.mailbox_id AND m.trusted) OR EXISTS (SELECT 1 FROM "
          "reporters t WHERE t.mailbox_id=r.mailbox_id AND t.org=r.org AND (r.sent_by IS NULL OR t.sent_by=r.sent_by)))")
# Reports that findings, alerts and advice may rely on. A mail that fails DMARC although others of the same reporter pass is probably forged.
# Without its mailbox, a report keeps the answer it had when the mailbox was removed.
TRUSTED = (f"(CASE WHEN r.mailbox_id IS NULL THEN r.vouched ELSE {CHOSEN} AND NOT (coalesce(r.auth,'')='fail' AND EXISTS (SELECT 1 FROM "
           "reports o WHERE o.mailbox_id=r.mailbox_id AND o.org=r.org AND o.sent_by=r.sent_by AND o.auth='pass')) END)")
FUTURE = 86400  # clocks differ, but a report cannot end later than this
READ_AGAIN = 28 * 86400  # some companies archive older mail and lose its attachments


def snapshot(source, target) -> None:
    """A consistent copy, also while the database is in use."""
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    a, b = sqlite3.connect(source, timeout=30), sqlite3.connect(target)
    try:
        a.backup(b)
    finally:
        a.close()
        b.close()


class Store:
    def __init__(self, data_dir, secrets_dir):
        self.data_dir, self.secrets_dir = Path(data_dir), Path(secrets_dir)
        secrets_dir = self.secrets_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        secrets_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "aegis.db"
        self.session_key = self._key_file(secrets_dir / "session.key")
        self._fernet = Fernet(self._key_file(secrets_dir / "credentials.key", Fernet.generate_key))
        self._copy_before_update()
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            for table, column, definition in ADDED:
                if column not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    if (table, column) == ("dns_changes", "confirmed_by"):  # do not ask about changes of long ago
                        db.execute("UPDATE dns_changes SET confirmed_by='' WHERE at<?", (now() - 30 * 86400,))
                    if (table, column) == ("reports", "sent_by"):  # fill the new columns from the mail that is still there
                        db.execute("DELETE FROM messages WHERE status IN ('report','duplicate') AND received>=?", (now() - READ_AGAIN,))
                        db.execute("UPDATE mailboxes SET full_scan_at=NULL, scan_request=scan_request+1")
            if db.execute("INSERT OR IGNORE INTO settings VALUES ('reads_tls','1')").rowcount:
                # Earlier versions opened TLS reports and ignored them, so read these mails again.
                if db.execute("DELETE FROM messages WHERE status='ignored' AND auth IS NOT NULL").rowcount:
                    db.execute("UPDATE mailboxes SET full_scan_at=NULL, scan_request=scan_request+1")
            db.execute("CREATE INDEX IF NOT EXISTS reports_sender ON reports(mailbox_id, org, sent_by, auth)")
            db.execute("DELETE FROM reports WHERE end>?", (now() + FUTURE,))  # older versions accepted any date
            db.execute("INSERT OR REPLACE INTO settings VALUES ('version',?)", (__version__,))
        os.chmod(self.path, 0o600)

    def _copy_before_update(self):
        """Keep the database as it was before another version touches it. The last two copies stay."""
        if not self.path.exists() or not self.path.stat().st_size:
            return
        try:
            old = self.setting("version", "older")
        except sqlite3.OperationalError:
            return
        if old == __version__:
            return
        folder = self.data_dir / "backups"
        folder.mkdir(mode=0o700, exist_ok=True)
        if shutil.disk_usage(folder).free < 1.2 * self.path.stat().st_size:
            log.warning("There is too little free space to copy the database before the update.")
            return
        partial = folder / "partial"
        snapshot(self.path, partial)
        os.replace(partial, folder / f"before-{__version__}.db")
        for path in sorted(folder.glob("before-*.db"), key=lambda p: p.stat().st_mtime)[:-2]:
            path.unlink()

    @staticmethod
    def _key_file(path, make=lambda: secrets.token_urlsafe(48).encode()):
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return path.read_bytes()
        with os.fdopen(fd, "wb") as f:
            f.write(make())
        return path.read_bytes()

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def encrypt(self, data: dict) -> bytes:
        return self._fernet.encrypt(json.dumps(data).encode())

    def decrypt(self, blob: bytes) -> dict:
        return json.loads(self._fernet.decrypt(blob))

    def setting(self, key, default=None):
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value):
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))


def now() -> int:
    return int(time.time())
