"""Who sends as the domain, which of them are yours, and whether the DMARC policy can be tightened."""

import ipaddress
import json
import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import origin, spf
from .checks import tags
from .dnsclient import is_name, registrable
from .store import now
from .watch import network

log = logging.getLogger("aegis.senders")

DAY = 86400
MONTH = 30 * DAY
BATCH = 200
KEEP_NAME = 30 * DAY
DECISIONS = {"own": "Ours", "forwarder": "Forwards our mail", "gateway": "Checks our mail", "foreign": "Not ours"}
# Security services that check mail in the middle of its way and hand it back to the customer's own mail server, with the name in
# their ARC seal. Source: Check Point, Harmony Email admin guide, "Trusted ARC Sealers".
GATEWAYS = {"cloud-sec-av.com": ("Check Point Harmony Email", "checkpointcloudsec.com")}
# Reports that may carry advice. Anybody can write any name into a report, so the sending domain belongs to the choice. Reports that were
# stored without it follow the choice for their name. Without a mailbox, nobody can be asked any more.
TRUSTED = ("(r.mailbox_id IS NULL OR EXISTS (SELECT 1 FROM mailboxes m WHERE m.id=r.mailbox_id AND m.trusted) OR EXISTS (SELECT 1 FROM "
           "reporters t WHERE t.mailbox_id=r.mailbox_id AND t.org=r.org AND (r.sent_by IS NULL OR t.sent_by=r.sent_by)))")
ENOUGH = 0.95  # share of the mail that trusted reporters must cover
MICROSOFT = "Enterprise Outlook"  # reports with this name come from Microsoft 365, where companies also see their own mail
FINE = 0.98  # with this pass rate a sender works; the rest is usually lost on the way through forwarding
MIN_FAILED = 5


# --- names of the sending servers --------------------------------------------------------------

def host_of(dns, ip) -> tuple[str, bool]:
    """(name, certain). Anyone can claim any name for an own address, so the name must lead back to it."""
    answer = dns.get(ipaddress.ip_address(ip).reverse_pointer, "PTR")
    if not answer.known:
        return "", False
    certain = True
    for name in answer.values[:3]:
        name = name.rstrip(".").lower()
        if not is_name(name):
            continue
        addresses, known = dns.addresses(name)
        if ipaddress.ip_address(ip) in {ipaddress.ip_address(a) for a in addresses}:
            return name, True
        certain &= known
    return "", certain


def look_up(store, make_dns) -> bool:
    """Find the names of some servers from the last 30 days, largest first. Returns whether more are waiting."""
    at = now()
    with store.db() as db:
        db.execute("DELETE FROM hosts WHERE due<?", (at - MONTH,))
        rows = [r[0] for r in db.execute(
            "SELECT x.ip FROM records x JOIN reports r ON r.id=x.report LEFT JOIN hosts h ON h.ip=x.ip "
            "WHERE r.end>=? AND coalesce(h.due,0)<=? GROUP BY x.ip ORDER BY h.ip IS NOT NULL, sum(x.count) DESC LIMIT ?",
            (at - MONTH, at, BATCH))]
    if not rows:
        return False
    dns = make_dns()

    def one(ip):
        try:
            return ip, *host_of(dns, ip)
        except Exception:
            log.exception("Looking up the name of a server failed unexpectedly")
            return ip, "", False

    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(one, rows))
    with store.db() as db:
        # An unanswered question keeps the name known so far and is repeated the next day.
        db.executemany("INSERT INTO hosts VALUES (?,?,?) ON CONFLICT(ip) DO UPDATE SET due=excluded.due, "
                       "name=CASE WHEN ? THEN excluded.name ELSE name END",
                       [(ip, name, at + (KEEP_NAME if certain else DAY), certain) for ip, name, certain in found])
    return len(rows) == BATCH


def listed_in_spf(db, dns, domain) -> list[str]:
    """Servers with failing mail that today's SPF record nevertheless allows. This is a strong sign that they are yours."""
    rows = db.execute("SELECT x.ip FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? "
                      "AND NOT x.dkim_aligned AND NOT x.spf_aligned GROUP BY x.ip ORDER BY sum(x.count) DESC LIMIT 50",
                      (domain, now() - MONTH)).fetchall()
    return [r["ip"] for r in rows if spf.check(dns, r["ip"], domain) == "pass"]


# --- grouping ----------------------------------------------------------------------------------

def key_of(ip, host) -> str:
    return (registrable(host) or host) if host else origin.owned(ip) or network(ip)


def groups(db, domain, in_spf=(), only_trusted=False) -> list[dict]:
    """The senders of the last 30 days. Servers of one organisation count as one sender."""
    trusted = f"AND {TRUSTED} " if only_trusted else ""
    since, found, own, in_spf = now() - MONTH, {}, registrable(domain), set(in_spf)
    decided = {r["sender"]: r for r in db.execute("SELECT * FROM decisions WHERE domain=?", (domain,))}

    def group(ip, host):
        key = key_of(ip, host)
        return found.setdefault(key, {"sender": key, "mails": 0, "passed": 0, "dkim": 0, "spf": 0, "ips": defaultdict(int),
                                      "pending": False, "signed": set(), "envelope": set(), "broken": 0, "in_spf": False,
                                      "microsoft": 0, "named": 0, "home": 0, "arc": 0})

    for row in db.execute(
            "SELECT x.ip, h.name AS host, h.ip IS NULL AS pending, sum(x.count) AS mails, "
            "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed, "
            "sum(CASE WHEN x.dkim_aligned THEN x.count ELSE 0 END) AS dkim, sum(CASE WHEN x.spf_aligned THEN x.count ELSE 0 END) AS spf, "
            "sum(CASE WHEN r.org=? THEN x.count ELSE 0 END) AS microsoft, sum(CASE WHEN x.envelope_to IS NOT NULL THEN x.count ELSE 0 END) AS named, "
            "sum(CASE WHEN x.envelope_to=r.domain OR x.envelope_to IN (SELECT name FROM domains) THEN x.count ELSE 0 END) AS home, "
            "sum(CASE WHEN x.override='arc' AND NOT x.dkim_aligned AND NOT x.spf_aligned THEN x.count ELSE 0 END) AS arc "
            "FROM records x JOIN reports r ON r.id=x.report LEFT JOIN hosts h ON h.ip=x.ip "
            f"WHERE r.domain=? AND r.end>=? {trusted}GROUP BY x.ip", (MICROSOFT, domain, since)):
        g = group(row["ip"], row["host"])
        for field in ("mails", "passed", "dkim", "spf", "microsoft", "named", "home", "arc"):
            g[field] += row[field]
        g["ips"][row["ip"]] += row["mails"]
        g["pending"] |= bool(row["pending"])
        g["in_spf"] |= row["ip"] in in_spf
    for row in db.execute(
            "SELECT x.ip, h.name AS host, x.dkim, x.spf, sum(x.count) AS mails FROM records x JOIN reports r ON r.id=x.report "
            f"LEFT JOIN hosts h ON h.ip=x.ip WHERE r.domain=? AND r.end>=? AND NOT x.dkim_aligned AND NOT x.spf_aligned {trusted}"
            "GROUP BY x.ip, x.dkim, x.spf", (domain, since)):
        g = group(row["ip"], row["host"])
        for kind, target in (("dkim", "signed"), ("spf", "envelope")):
            for e in json.loads(row[kind] or "[]"):
                name = (e.get("domain") or "").lower().rstrip(".")
                if not is_name(name):
                    continue
                if registrable(name) != own and e.get("result") == "pass":
                    g[target].add(name)
                elif kind == "dkim" and registrable(name) == own and e.get("result") not in ("pass", "none", None):
                    g["broken"] += row["mails"]
    total = sum(g["mails"] for g in found.values())
    limit = max(MIN_FAILED, total // 10000)
    for g in found.values():
        g["failed"] = g["mails"] - g["passed"]
        g["signed"], g["envelope"] = sorted(g["signed"])[:3], sorted(g["envelope"])[:3]
        g["count"] = len(g["ips"])
        g["ips"] = [ip for ip, _ in sorted(g["ips"].items(), key=lambda i: -i[1])[:5]]
        countries = defaultdict(dict)
        for o in map(origin.of, g["ips"]):
            if o.name:
                countries[o.name][o.country] = 1
        g["networks"] = [n + (f" ({', '.join(filter(None, c))})" if any(c) else "") for n, c in countries.items()]
        g["works"] = g["passed"] >= FINE * g["mails"]
        g["small"] = not g["works"] and g["failed"] < limit
        choice = decided.get(g["sender"])
        g["decision"], g["by"] = (choice["decision"], choice["by"]) if choice else ("", "")
        g["service"], g["sealer"] = GATEWAYS.get(g["sender"], ("", ""))
        g["gateway"] = g["decision"] == "gateway" or bool(g["service"]) and g["works"] and not g["decision"]
        # Mail that a gateway delivers itself is seen by receivers other than Microsoft 365.
        g["direct"] = g["mails"] - g["microsoft"] >= max(100, 0.05 * g["mails"])
        g["check"] = spf_only(g) and not g["decision"] and not g["service"]
        g["ask"] = not g["works"] and not g["small"] and not g["decision"]
        g["guess"], g["reason"] = _guess(g, own)
    return sorted(found.values(), key=lambda g: (-g["failed"], -g["mails"], g["sender"]))


def _guess(g, own) -> tuple[str, str]:
    """What the reports suggest. A person decides."""
    if g["works"]:
        return "", ""
    if g["service"]:
        return "gateway", f"The server belongs to {g['service']}, which checks mail for its customers. The mail comes from you if you use it."
    if g["in_spf"]:
        return "own", "Your SPF record allows this server, but the mail uses another domain as its technical sender or fails on the way."
    if g["sender"] == own:
        return "own", "The server has a name in your domain."
    if g["broken"] or g["dkim"]:
        return "forwarder", ("Some of this mail carries a signature of your domain" + (" that no longer fits" if g["broken"] else "") +
                             ". That is typical for mailing lists and forwarding, which change a mail on its way.")
    return "foreign", "Nothing in the reports connects this server to you. It is forged mail, or a service that was never set up for your domain."


def spf_only(g) -> bool:
    """A working sender without a DKIM signature of the domain. Its mail fails as soon as somebody forwards it."""
    return g["works"] and g["mails"] >= 100 and g["dkim"] < 0.05 * g["mails"] and (g["direct"] or not g["gateway"])


def examine(db, domain, result) -> None:
    """Add findings that need the grouped senders."""
    if found := [g for g in groups(db, domain) if spf_only(g)]:
        listed = ", ".join(f"{g['sender']} ({g['mails']:,} mails)" for g in found[:5]) + (f" and {len(found) - 5} more" if len(found) > 5 else "")
        result.add("sender-spf-only", "mail", "medium",
                   ("A sender passes" if len(found) == 1 else f"{len(found)} senders pass") + " DMARC only through SPF",
                   f"{listed}. This mail has no valid DKIM signature of your domain.",
                   "Let these services sign with DKIM for your domain, best before you choose a stricter policy. If one of them only checks your "
                   "mail and hands it back to your own mail server, mark it on the Senders page. It then needs no signature.")


# --- the next step for the policy --------------------------------------------------------------

SERIOUS = ("spf-", "dkim-", "watch:", "dmarc-multiple", "dmarc-invalid", "rua-", "reports-stopped")
NEXT = {"none": "quarantine", "quarantine": "reject"}


def in_force_since(db, domain, policy) -> int:
    """Since when all reports name this policy, 0 if none does. Works also for the time before AEGIS was installed."""
    other = db.execute("SELECT max(end) FROM reports r WHERE domain=? AND policy_domain=? AND lower(coalesce(json_extract(policy,'$.p'),''))!=? "
                       f"AND {TRUSTED}", (domain, domain, policy)).fetchone()[0] or 0
    return db.execute(f"SELECT min(begin) FROM reports r WHERE domain=? AND policy_domain=? AND begin>=? AND {TRUSTED}",
                      (domain, domain, other)).fetchone()[0] or 0


def record_with(record, policy) -> str:
    """The present record with another policy. pct is dropped, because the current standard no longer knows it."""
    parts = [p.strip() for p in record.split(";") if p.strip()]
    kept = [p for p in parts if not re.match(r"(p|pct|t)\s*=", p, re.I)]
    return "; ".join([kept[0], f"p={policy}", *kept[1:]])


def advice(db, domain, state, senders) -> dict | None:
    """What to do with the policy next, what is still missing, and what the step would have done to the last 30 days."""
    dmarc = (state or {}).get("facts", {}).get("dmarc")
    if not dmarc or state["internal"]:
        return None
    policy, found = dmarc["policy"], tags(dmarc["record"])
    if dmarc["from"] != domain:
        return {"state": "inherited", "from": dmarc["from"], "policy": policy}
    if policy not in ("none", "quarantine", "reject"):
        return None
    testing = found.get("t", "").lower() == "y" and policy != "none"
    if policy == "reject" and not testing:
        return {"state": "done", "policy": policy}
    target = policy if testing else NEXT[policy]
    basis = groups(db, domain, state["facts"].get("in_spf", ()), only_trusted=True)
    every = sum(g["mails"] for g in senders)
    trusted, untrusted = sum(g["mails"] for g in basis) / every if every else 1, []
    if trusted < ENOUGH:
        untrusted = [dict(r) for r in db.execute(
            f"SELECT DISTINCT m.id, m.name FROM reports r JOIN mailboxes m ON m.id=r.mailbox_id WHERE r.domain=? AND r.end>=? AND NOT {TRUSTED}",
            (domain, now() - MONTH))]
    at, todo = now(), []
    since = in_force_since(db, domain, policy)
    latest = db.execute(f"SELECT max(end) FROM reports r WHERE domain=? AND end<=? AND {TRUSTED}", (domain, at + DAY)).fetchone()[0] or 0
    days = db.execute(f"SELECT count(DISTINCT end/86400) FROM reports r WHERE domain=? AND end>=? AND {TRUSTED}", (domain, at - MONTH)).fetchone()[0]
    age = (at - since) // DAY if since else 0
    if not trusted:
        pass  # without a trusted reporter there is nothing to count yet
    elif age < 30:
        todo.append(f"Collect reports under the present policy for 30 days. So far there are {age}, because some mail is sent only once a month.")
    elif days < 15:
        todo.append(f"Reports arrived on only {days} of the last 30 days. That is too few to know all senders. Wait for more, or check the rua address.")
    if trusted and since and latest < at - 4 * DAY:
        todo.append("The latest report is older than four days. Check whether the mailbox is still read.")
    if any(g["pending"] for g in basis):
        todo.append("AEGIS still looks up the names of some senders. This takes a few minutes.")
    ask = sum(g["ask"] for g in basis)
    if own := [g["sender"] for g in basis if g["decision"] == "own" and not g["works"] and not g["small"]]:
        todo.append(f"Repair your own senders whose mail fails: {', '.join(own[:5])}{' and others' if len(own) > 5 else ''}.")
    if serious := [r["title"] for r in db.execute("SELECT key, title FROM findings WHERE domain=?", (domain,)) if r["key"].startswith(SERIOUS)]:
        todo.append(f"Solve first: {serious[0]}{f' and {len(serious) - 1} more' if len(serious) > 1 else ''}.")
    for change in db.execute("SELECT kind, outcome FROM dns_changes WHERE domain=? AND kind IN ('SPF','DKIM') AND at>=?", (domain, at - 14 * DAY)):
        if json.loads(change["outcome"] or '{"state":"watching"}')["state"] == "watching":
            todo.append(f"Wait until the 14 days after the last {change['kind']} change are over.")
            break
    if any(state["areas"].get(a, {}).get("reasons") or state["areas"].get(a, {}).get("state") == "unknown" for a in ("forgery", "mail")):
        todo.append("AEGIS could not check everything. The reasons are at the top of this page.")
    lost = defaultdict(int)
    for g in senders:
        lost["gateway" if g["gateway"] else g["decision"] or "open"] += g["failed"]
    mails, passed = sum(g["mails"] for g in senders), sum(g["passed"] for g in senders)
    return {"state": "wait" if todo or untrusted or ask else "ready", "untrusted": untrusted, "trusted": trusted, "ask": ask, "policy": policy, "target": target, "todo": todo, "age": age, "mails": mails,
            "failed": mails - passed, "lost": dict(lost), "silent": bool(mails) and not passed,
            "value": (value := record_with(dmarc["record"], target)), "record": f'_dmarc.{domain}. TXT "{value}"', "sp": found.get("sp", ""),
            "spf_only": [g["sender"] for g in senders if spf_only(g)],
            "forwarders": any(g["failed"] and (g["decision"] or g["guess"]) == "forwarder" for g in senders)}
