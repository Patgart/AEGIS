"""Checks every domain once an hour and remembers what changed."""

import json
import logging
import threading
import time
from collections import defaultdict

from . import backups, checks, claims, incoming, names, news, senders, spf, watch
from .dnsclient import Dns, within
from .store import TRUSTED, now
from .web_fetch import FetchError, fetch

log = logging.getLogger("aegis.monitor")

INTERVAL = 3600
CONFIRM = 300  # a changed record counts only after a second look
MONTH = 30 * 86400
KEEP = 86400  # how long a finding survives when it can no longer be checked


class Rdap:
    """Asks the registry whether a domain is registered. Used only for names that do not exist in DNS."""

    def __init__(self):
        self._servers, self._servers_at, self._known = {}, 0.0, {}

    def ask(self, dns, domain):
        known = self._known.get(domain)
        if known and time.monotonic() - known[1] < 86400:
            return known[0]
        try:
            if not self._servers or time.monotonic() - self._servers_at > 7 * 86400:
                status, body = fetch(dns, "https://data.iana.org/rdap/dns.json", 2_000_000, "application/json")
                if status != 200:
                    return "unknown"
                self._servers = {tld.lower(): urls[0] for tlds, urls in json.loads(body)["services"] for tld in tlds}
                self._servers_at = time.monotonic()
            server = self._servers.get(domain.rpartition(".")[2])
            if not server:
                return "unknown"
            status, _ = fetch(dns, f"{server.rstrip('/')}/domain/{domain}", 2_000_000, "application/rdap+json")
        except (FetchError, ValueError, KeyError, IndexError, TypeError):
            return "unknown"
        answer = {200: "yes", 404: "no"}.get(status, "unknown")
        if answer != "unknown":
            self._known[domain] = (answer, time.monotonic())
        return answer


def gather(db, domain) -> checks.Reports:
    """Summarise the stored reports of the last 30 days. Only trusted ones count, because findings and alerts are built on them."""
    since = now() - MONTH
    result, senders = checks.Reports(), {}
    for row in db.execute("SELECT x.ip, x.spf, x.dkim_aligned, sum(x.count) AS mails, max(r.end) AS last FROM records x "
                          "JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? AND x.spf_aligned=1 "
                          f"AND {TRUSTED} "
                          "GROUP BY x.ip, x.spf, x.dkim_aligned", (domain, since)):
        key = (row["ip"], checks.spf_passes(row["spf"], domain))
        s = senders.setdefault(key, checks.Sender(row["ip"], 0, 0, True, key[1]))
        s.mails, s.last = s.mails + row["mails"], max(s.last, row["last"])
        s.dkim_aligned = s.dkim_aligned and bool(row["dkim_aligned"])
    result.senders = list(senders.values())
    selectors = defaultdict(lambda: [0, 0])
    for row in db.execute("SELECT x.dkim, sum(x.count) AS mails, max(r.end) AS last FROM records x "
                          "JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? AND x.dkim_aligned=1 "
                          f"AND {TRUSTED} "
                          "GROUP BY x.dkim", (domain, since)):
        for name in set(checks.dkim_passes(row["dkim"], domain)):
            selectors[name][0] += row["mails"]
            selectors[name][1] = max(selectors[name][1], row["last"])
    result.selectors = [checks.Selector(n, *v) for n, v in sorted(selectors.items(), key=lambda i: -i[1][0])]
    # A name only says where to look in DNS, so every report may contribute. Trusted ones come first.
    result.names = [r[0].lower().rstrip(".") for r in db.execute(
        "SELECT x.header_from FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? "
        "AND (x.dkim_aligned=1 OR x.spf_aligned=1) AND x.header_from IS NOT NULL "
        f"GROUP BY x.header_from ORDER BY max({TRUSTED}) DESC, sum(x.count) DESC LIMIT ?", (domain, since, checks.MAX_NAMES))]
    if db.execute("SELECT 1 FROM settings WHERE key='certificate_logs' AND value='on'").fetchone():
        result.logged = [r[0] for r in db.execute("SELECT name FROM log_names WHERE domain=? ORDER BY rowid", (domain,))]
    result.froms = [(r[0], r[1], r[2]) for r in db.execute(
        "SELECT lower(rtrim(x.header_from, '.')) AS n, sum(x.count), sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN 0 ELSE x.count END) AS failed "
        "FROM records x JOIN reports r ON r.id=x.report WHERE (r.domain=? OR substr(r.domain, -?)=?) AND r.end>=? AND n!=? "
        "GROUP BY n ORDER BY failed DESC LIMIT 100", (domain, len(domain) + 1, "." + domain, now() - 90 * 86400, domain)) if r[0]]
    result.latest = db.execute(f"SELECT max(end) FROM reports r WHERE domain=? AND end<=? AND {TRUSTED}", (domain, now() + 86400)).fetchone()[0] or 0
    result.sends = bool(db.execute("SELECT 1 FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? "
                                   "AND (x.dkim_aligned OR x.spf_aligned) AND x.count>0 LIMIT 1", (domain, since)).fetchone())
    result.use = (db.execute("SELECT use FROM domains WHERE name=?", (domain,)).fetchone() or ("",))[0]
    result.received = bool(db.execute("SELECT 1 FROM reports WHERE domain=? LIMIT 1", (domain,)).fetchone())
    if db.execute("SELECT 1 FROM reports WHERE domain=? AND end>=? LIMIT 1", (domain, since)).fetchone() and not db.execute(
            f"SELECT 1 FROM reports r WHERE domain=? AND end>=? AND {TRUSTED} LIMIT 1", (domain, since)).fetchone():
        result.untrusted = checks.UNTRUSTED
    result.days = db.execute(f"SELECT count(DISTINCT end/86400) FROM reports r WHERE domain=? AND end>=? AND {TRUSTED}",
                             (domain, result.latest - MONTH)).fetchone()[0]
    boxes = db.execute("SELECT kind, config, last_ok, last_error, full_scan_at FROM mailboxes WHERE enabled=1").fetchall()
    result.mailbox_ok = bool(boxes) and all(b["last_ok"] and not b["last_error"] and b["last_ok"] > now() - 86400 for b in boxes)
    for b in boxes:
        config = json.loads(b["config"])
        address = config.get("mailbox") or config.get("username", "")
        if "@" in address:
            result.address = result.address or address
            result.addresses += (address,)
    old = [b for b in boxes if (b["last_ok"] or 0) < now() - 86400]
    result.complete = bool(boxes) and not old and all(b["full_scan_at"] for b in boxes)
    result.tls = incoming.recent(db, domain)
    if result.received and not boxes:
        result.stale = "No mailbox is connected, so the results about mail are not updated."
    elif result.received and old:
        result.stale = "A mailbox was not read for more than a day, so the results about mail can be out of date."
    return result


class Monitor:
    def __init__(self, store, make_dns=None, on_new_domain=lambda: None):
        self.on_new_domain = on_new_domain
        self.store, self.rdap = store, Rdap()
        self.make_dns = make_dns or (lambda: Dns(json.loads(store.setting("dns_servers", "[]"))))
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._loop, name="monitor", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=8)

    @property
    def alive(self):
        return self._thread.is_alive()

    def wake(self):
        self._wake.set()

    def request(self, domain=None):
        """Check one domain, or all, as soon as possible."""
        with self.store.db() as db:
            if domain:
                db.execute("INSERT INTO domain_state (domain, due) VALUES (?,0) ON CONFLICT(domain) DO UPDATE SET due=0", (domain,))
            else:
                db.execute("UPDATE domain_state SET due=0")
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            with self.store.db() as db:
                due = [r[0] for r in db.execute(
                    "SELECT d.name FROM domains d LEFT JOIN domain_state s ON s.domain=d.name "
                    "WHERE coalesce(s.due,0)<=? ORDER BY coalesce(s.due,0)", (now(),))]
            for name in due:
                if self._stop.is_set():
                    return
                try:
                    self.check(name)
                except Exception:
                    log.exception("Checking a domain failed unexpectedly")
                    with self.store.db() as db:
                        db.execute("INSERT INTO domain_state (domain, due) VALUES (?,?) ON CONFLICT(domain) DO UPDATE SET due=excluded.due",
                                   (name, now() + INTERVAL))
            try:
                news.look(self.store, self.make_dns())
            except Exception:
                log.exception("Looking for a new version failed unexpectedly")
            try:
                backups.daily(self.store)
            except Exception:
                log.exception("The daily backup failed unexpectedly")
            try:
                if names.look(self.store, self.make_dns()):
                    continue
            except Exception:
                log.exception("Asking the certificate logs failed unexpectedly")
            if claims.work(self.store, self.make_dns):
                self.on_new_domain()
                continue
            try:
                if senders.look_up(self.store, self.make_dns):
                    continue
            except Exception:
                log.exception("Looking up sender names failed unexpectedly")
            self._wake.wait(20)

    def check(self, domain):
        started = now()
        with self.store.db() as db:
            db.execute("INSERT INTO domain_state (domain, due) VALUES (?,?) ON CONFLICT(domain) DO UPDATE SET due=excluded.due",
                       (domain, started + INTERVAL))
            reports = gather(db, domain)
            extra = [r[0] for r in db.execute("SELECT name FROM extra_names WHERE domain=? ORDER BY name", (domain,))]
        dns = self.make_dns()
        result = checks.examine(dns, domain, reports, extra, lambda d: self.rdap.ask(dns, d), now=started)
        if not result.internal:
            with self.store.db() as db:
                result.facts["in_spf"] = senders.listed_in_spf(db, dns, domain)
                if "spf" in result.facts:
                    result.facts["spf"]["unused"] = senders.unused_includes(db, dns, domain, spf.lookup(dns, domain)[0])
        with self.store.db() as db:
            # Writing first takes the lock, so nobody can remove the domain between this look and the results below.
            db.execute("DELETE FROM domain_state WHERE domain=? AND domain NOT IN (SELECT name FROM domains)", (domain,))
            if not db.execute("SELECT 1 FROM domains WHERE name=?", (domain,)).fetchone():
                return
            pending = False if result.internal else self._remember(db, domain, result.records, started)
            self._explain(db, domain, result)
            watch.crucial(db, domain, result)
            if not result.internal:
                watch.run(db, domain, result, started)
                senders.examine(db, domain, result)
            known = {r["key"]: r for r in db.execute("SELECT * FROM findings WHERE domain=?", (domain,))}
            fresh = {f["key"] for f in result.findings}
            seen = dict.fromkeys(fresh, started)
            # An unread mailbox or a missing choice of reporters does not keep the DNS checks from seeing a repair.
            failed = {area for area, reasons in result.unknown.items() if set(reasons) - {reports.stale, reports.untrusted}}
            for old in known.values():
                # A failed lookup must not make a problem look solved.
                if old["key"] not in fresh and old["area"] in failed and not result.internal \
                        and not old["key"].startswith("change-") \
                        and old["seen"] > started - KEEP:
                    result.findings.append(dict(old))
                    seen[old["key"]] = old["seen"]
            # New serious problems get a second look soon, because alerts wait for it.
            pending |= any(f["key"] not in known and f["severity"] != "medium" for f in result.findings)
            db.execute("UPDATE domain_state SET checked_at=?, result=? WHERE domain=?", (started, json.dumps({
                "areas": areas(result), "facts": result.facts, "internal": result.internal}), domain))
            if pending:
                db.execute("UPDATE domain_state SET due=min(due,?) WHERE domain=?", (started + CONFIRM, domain))
            db.execute("DELETE FROM findings WHERE domain=?", (domain,))
            db.executemany("INSERT OR IGNORE INTO findings (domain, key, area, severity, title, text, fix, record, since, seen, about) "
                           "VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
                (domain, f["key"], f["area"], f["severity"], f["title"], f["text"], f["fix"], f["record"],
                 known[f["key"]]["since"] if f["key"] in known else started, seen[f["key"]], f["about"])
                for f in result.findings])
            self._acknowledged(db, domain, result, failed)

    @staticmethod
    def _acknowledged(db, domain, result, failed):
        """Somebody accepted a finding as it was then. Show it again when it got worse, names something new, or was over in between."""
        if result.internal:  # nothing could be checked
            return
        present = {f["key"]: f for f in result.findings}
        for old in db.execute("SELECT * FROM acknowledged WHERE domain=?", (domain,)).fetchall():
            f = present.get(old["key"])
            if f is None:
                ended = old["area"] not in failed
            else:
                worse = checks.SEVERITIES.index(f["severity"]) < checks.SEVERITIES.index(old["severity"])
                ended = worse or old["about"] is not None and bool(set(json.loads(f["about"] or "[]")) - set(json.loads(old["about"])))
                if old["about"] is None:  # acknowledged before the first check after the update
                    db.execute("UPDATE acknowledged SET about=? WHERE domain=? AND key=?", (f["about"], domain, old["key"]))
            if ended:
                db.execute("DELETE FROM acknowledged WHERE domain=? AND key=?", (domain, old["key"]))

    @staticmethod
    def _remember(db, domain, records, at) -> bool:
        """Store the values and note a change once it was seen twice. Returns whether a second look is needed."""
        pending = False
        old = {(r["kind"], r["name"]): r for r in db.execute("SELECT * FROM dns_records WHERE domain=?", (domain,))}
        current = {(kind, name): checks.as_values(answer) for kind, name, answer in records}
        for key in old.keys() - current.keys():
            if key[0] == "CNAME":  # an alias that was removed
                current[key] = ([], "")
            elif key[0] == "DMARC" and current.get(("DMARC", f"_dmarc.{domain}"), ([],))[0]:  # its own record replaced the inherited one
                db.execute("DELETE FROM dns_records WHERE domain=? AND kind=? AND name=?", (domain, *key))
            elif key[0] == "DKIM":  # no longer named in the reports
                db.execute("DELETE FROM dns_records WHERE domain=? AND kind=? AND name=?", (domain, *key))
        for (kind, name), (values, error) in current.items():
            row = old.get((kind, name))
            if values is None and row is None and kind == "CNAME":
                continue  # nobody knows whether this alias exists at all
            if values is None:
                db.execute("INSERT INTO dns_records (domain, kind, name, error) VALUES (?,?,?,?) "
                           "ON CONFLICT DO UPDATE SET error=excluded.error", (domain, kind, name, error))
                continue
            new = json.dumps(values)
            if row is None or row["value"] is None:
                db.execute("INSERT INTO dns_records (domain, kind, name, value, since, checked_at) VALUES (?,?,?,?,?,?) "
                           "ON CONFLICT DO UPDATE SET value=excluded.value, since=excluded.since, "
                           "checked_at=excluded.checked_at, error=NULL", (domain, kind, name, new, at, at))
            elif new == row["value"]:
                db.execute("UPDATE dns_records SET checked_at=?, error=NULL, pending=NULL, pending_at=NULL "
                           "WHERE domain=? AND kind=? AND name=?", (at, domain, kind, name))
            elif row["pending"] == new and at - row["pending_at"] >= CONFIRM - 30:
                db.execute("INSERT INTO dns_changes (domain, kind, name, old, new, at) VALUES (?,?,?,?,?,?)",
                           (domain, kind, name, row["value"], new, row["pending_at"]))
                db.execute("UPDATE dns_records SET value=?, since=?, checked_at=?, error=NULL, pending=NULL, pending_at=NULL "
                           "WHERE domain=? AND kind=? AND name=?", (new, row["pending_at"], at, domain, kind, name))
            else:
                pending = True
                if row["pending"] != new:
                    db.execute("UPDATE dns_records SET error=NULL, pending=?, pending_at=? WHERE domain=? AND kind=? AND name=?",
                               (new, at, domain, kind, name))
        return pending

    @staticmethod
    def _explain(db, domain, result):
        """Say whether AEGIS saw the change behind a finding, and offer the previous record."""
        for finding in result.findings:
            if finding["key"] == "spf-misses-sender":
                kind, name = "SPF", domain
            elif finding["key"].startswith("dkim-missing:"):
                kind, name = "DKIM", finding["key"].partition(":")[2]
            else:
                continue
            change = db.execute("SELECT * FROM dns_changes WHERE domain=? AND kind=? AND name=? AND at>=? ORDER BY at DESC LIMIT 1",
                                (domain, kind, name, now() - MONTH)).fetchone()
            if change:
                day = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(change["at"]))
                finding["text"] += f" AEGIS saw this record change on {day}."
                finding["record"] = "\n".join(f'{name}. TXT "{v}"' for v in json.loads(change["old"]))
                if finding["record"]:
                    finding["fix"] += " The previous record is shown here."
            else:
                finding["text"] += " AEGIS did not see a change here, so your record or a provider's changed earlier."


def areas(result) -> dict:
    """One state per question: the worst finding, else unknown, else the evidence that all is well."""
    states = {}
    for area in checks.AREAS:
        found = [f["severity"] for f in result.findings if f["area"] == area]
        reasons = result.unknown.get(area, [])
        if found:
            worst = min(found, key=checks.SEVERITIES.index)
            states[area] = {"state": worst, "text": f"{found.count(worst)} {worst}", "reasons": reasons}
        elif reasons:
            states[area] = {"state": "unknown", "text": "Not fully checked", "reasons": reasons}
        else:
            states[area] = {"state": "ok", "text": result.labels.get(area) or "OK", "reasons": []}
    return states


def valid_extra(name, domain):
    return within(name, domain) and name != domain
