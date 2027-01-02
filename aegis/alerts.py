"""Sends one mail per recipient for new, worse and resolved problems."""

import json
import logging
import smtplib
import ssl
import threading
import time
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from . import __version__, backups, claims, explain, net, news, weekly
from .connectors.base import StepError
from .store import TRUSTED, now

log = logging.getLogger("aegis.alerts")

LEVELS = {"high": 10, "critical": 20}
RETRY = 15 * 60
LOST_AFTER = 3600


def settings(store) -> dict | None:
    blob = store.setting("smtp")
    return store.decrypt(blob.encode()) if blob else None


def save(store, config: dict | None):
    store.set_setting("smtp", store.encrypt(config).decode() if config else "")
    store.set_setting("alert_error", "")


def send(config, recipient, subject, text):
    """Raise StepError with advice when the server does not accept the mail."""
    host, port = config["server"], int(config["port"])
    net.check_host(host, port)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = config["sender"], recipient, subject
    message["Date"], message["Message-ID"] = formatdate(), make_msgid(domain=config["sender"].rpartition("@")[2])
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(text)
    context = net.tls_context(config.get("ca", ""), bool(config.get("any_name")))
    try:
        if config["security"] == "tls":
            server = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=30)
        with server:
            if config["security"] == "starttls":
                server.starttls(context=context)
            if config.get("username"):
                server.login(config["username"], config["password"])
            server.send_message(message)
    except ssl.SSLError as e:
        raise net.tls_error(host, e) from e
    except smtplib.SMTPNotSupportedError as e:
        raise StepError("send", "The server does not offer the chosen encryption or sign-in.", str(e)) from e
    except smtplib.SMTPAuthenticationError as e:
        raise StepError("sign-in", "The mail server refused user name or password.", str(e)) from e
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as e:
        raise StepError("send", "The mail server refused the message. Check sender, recipient and relay permission.", str(e)) from e
    except (OSError, smtplib.SMTPException) as e:
        raise StepError("connect", f"{host} does not accept mail on port {port}.", str(e)) from e


def system_items(store) -> list[dict]:
    """Problems of AEGIS itself, for administrators."""
    items = []
    with store.db() as db:
        rows = db.execute("SELECT * FROM mailboxes WHERE enabled=1").fetchall()
        # Mailboxes with reports, none of which may raise an alarm.
        silent = {r[0] for r in db.execute(f"SELECT r.mailbox_id FROM reports r WHERE r.end>=? AND r.mailbox_id IS NOT NULL GROUP BY 1 "
                                           f"HAVING NOT max({TRUSTED})", (now() - 30 * 86400,))}
    for m in rows:
        since = m["last_ok"] or m["tested_at"] or 0
        if m["last_error"] and since < now() - LOST_AFTER:
            e = json.loads(m["last_error"])
            items.append({"domain": "", "key": f"mailbox-lost:{m['id']}", "level": 20, "severity": "critical", "mailbox": m["id"],
                          "title": f"The mailbox {m['name']} is not being read",
                          "text": f"{e['text']} Results about your mail are out of date."})
        elif not m["trusted"] and m["id"] in silent:
            items.append({"domain": "", "key": f"mailbox-trust:{m['id']}", "level": 10, "severity": "high", "mailbox": m["id"],
                          "title": f"No reporter is trusted in the mailbox {m['name']}",
                          "text": "Anybody can send a forged report, so AEGIS raises no alarm about failing mail from this mailbox. Open it and "
                                  "choose the reporters you trust."})
        if m["kind"] == "graph":
            days = (store.decrypt(m["secret"])["expires"] - now()) // 86400
            level = next((lv for limit, lv in ((7, 20), (30, 11), (60, 10)) if days <= limit), 0)
            if level:
                items.append({"domain": "", "key": f"mailbox-certificate:{m['id']}", "level": level, "mailbox": m["id"],
                              "severity": "critical" if level == 20 else "high",
                              "title": f"The certificate of the mailbox {m['name']} expires in {max(days, 0)} days",
                              "text": "Renew it on the page of the mailbox before that day."})
    copy = backups.state(store)
    if copy.get("error") and copy.get("done", 0) < now() - 1.5 * 86400:
        items.append({"domain": "", "key": "backup-failed", "level": 10, "severity": "high", "title": "The daily backup fails",
                      "text": f"The computer says: {copy['error']}. Check that the folder for backups has space and that AEGIS may write there "
                              "(user 10001)."})
    newer = news.newer(store)
    if newer:
        # Level 0 is shown on the overview, but causes no mail.
        items.append({"domain": "", "key": f"version:{newer}", "level": 0, "severity": "medium", "title": f"AEGIS {newer} is available",
                      "text": f"This is version {__version__}. Update it with docker compose pull and docker compose up -d."})
    elif news.built() and news.built() < now() - news.OLD:
        items.append({"domain": "", "key": "image-old", "level": 0, "severity": "medium", "title": "This installation lacks recent security updates",
                      "text": f"Its image is from {datetime.fromtimestamp(news.built(), UTC):%Y-%m-%d}. A fresh one is published every week. "
                              "Get it with docker compose pull and docker compose up -d."})
    return items


def domain_items(db) -> list[dict]:
    """Findings that a later check has confirmed and nobody has acknowledged."""
    return [{"domain": r["domain"], "key": r["key"], "level": LEVELS[r["severity"]], "severity": r["severity"],
             "title": r["title"], "text": f"{r['text']}\nWhy this matters: {explain.why(r['key'])}\nWhat to do: {r['fix']}"} for r in db.execute(
                 "SELECT f.* FROM findings f JOIN domain_state s ON s.domain=f.domain "
                 "WHERE f.severity IN ('critical','high') AND s.checked_at>f.since "
                 "AND NOT EXISTS (SELECT 1 FROM acknowledged a WHERE a.domain=f.domain AND a.key=f.key) ORDER BY f.domain, f.since")]


def recipients(store, config) -> dict:
    """address -> None for everything, or the set of domains this person may see"""
    found = {}
    with store.db() as db:
        for user in db.execute("SELECT * FROM users WHERE alerts=1 AND email!=''").fetchall():
            mine = claims.allowed(db, user)
            if user["email"] in found and found[user["email"]] is not None and mine is not None:
                mine |= found[user["email"]]
            found[user["email"]] = None if found.get(user["email"], mine) is None else mine
    return {**found, config["recipient"]: None}


def compose(new, resolved, url) -> tuple[str, str]:
    counts = [f"{n} {s}" for s in ("critical", "high") if (n := sum(i["severity"] == s for i in new))]
    subject = "AEGIS: " + (", ".join(counts) + (" problem" if len(new) == 1 else " problems") if new
                           else f"{len(resolved)} resolved")
    lines = []
    for item in sorted(new, key=lambda i: -i["level"]):
        lines += [f"{item['severity'].upper()}  {item['domain'] or 'AEGIS'}", item["title"], item["text"], ""]
    if resolved:
        lines += ["RESOLVED", *(f"{r['domain'] or 'AEGIS'}: {r['title']}" for r in resolved), ""]
    lines.append(f"Details: {url}" if url else "Open AEGIS for details.")
    return subject, "\n".join(lines) + "\n"


class Alerter:
    def __init__(self, store):
        self.store = store
        self._stop, self._retry_at = threading.Event(), 0.0
        self._thread = threading.Thread(target=self._loop, name="alerts", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=8)

    @property
    def alive(self):
        return self._thread.is_alive()

    def _loop(self):
        while not self._stop.wait(30):
            if time.monotonic() < self._retry_at:
                continue
            try:
                self.run()
            except Exception:
                log.exception("Sending alerts failed unexpectedly")
                self._retry_at = time.monotonic() + RETRY

    def run(self):
        config = settings(self.store)
        if not config:
            return
        system = system_items(self.store)
        with self.store.db() as db:
            items = system + domain_items(db)
            # A finding that is not confirmed yet is neither new nor resolved.
            present = {(r[0], r[1]) for r in db.execute("SELECT domain, key FROM findings")} | {("", i["key"]) for i in system}
        problem = None
        for address, allowed in recipients(self.store, config).items():
            try:
                self._one(config, address, allowed, items, present)
            except StepError as e:
                problem = e
        try:
            weekly.run(self.store, config, send)
        except StepError as e:
            problem = e
        self.store.set_setting("alert_error", json.dumps({"text": problem.advice, "detail": problem.detail}) if problem else "")
        if problem:
            self._retry_at = time.monotonic() + RETRY

    def _one(self, config, address, allowed, items, present):
        with self.store.db() as db:
            sent = {(r["domain"], r["key"]): dict(r) for r in db.execute("SELECT * FROM alerts_sent WHERE recipient=?", (address,))}
        mine = [i for i in items if allowed is None or i["domain"] in allowed]
        new = [i for i in mine if i["level"] > sent.get((i["domain"], i["key"]), {"level": 0})["level"]]
        gone = [r for k, r in sent.items() if k not in present]
        # A further change of the same record is news about the open problem, not its end.
        again = {(d, k.partition(":")[0]) for d, k in present if k.startswith("change-")}
        # Somebody who lost access to a domain hears nothing more about it.
        resolved = [r for r in gone if (allowed is None or r["domain"] in allowed) and (r["domain"], r["key"].partition(":")[0]) not in again]
        if new or resolved:
            send(config, address, *compose(new, resolved, config.get("url", "")))
        with self.store.db() as db:
            db.executemany("INSERT OR REPLACE INTO alerts_sent VALUES (?,?,?,?,?,?)",
                           [(address, i["domain"], i["key"], i["level"], i["title"], now()) for i in new])
            db.executemany("DELETE FROM alerts_sent WHERE recipient=? AND domain=? AND key=?",
                           [(address, r["domain"], r["key"]) for r in gone])
