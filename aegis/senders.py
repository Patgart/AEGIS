"""Who sends as the domain, which of them are yours, and whether the DMARC policy can be tightened."""

import ipaddress
import json
import logging
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import origin, spf
from .checks import UNTRUSTED, tags
from .dnsclient import is_name, registrable
from .store import TRUSTED, now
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
# What a domain is used for decides how strict its policy should become (RFC 9989, section 7.4).
USES = {"people": "People write mail with it", "systems": "Only systems send with it, such as newsletters or invoices", "none": "It never sends mail"}
ENOUGH = 0.95  # share of the mail that trusted reporters must cover
MICROSOFT = "Enterprise Outlook"  # reports with this name come from Microsoft 365, where companies also see their own mail
FINE = 0.98  # with this pass rate a sender works; the rest is usually lost on the way through forwarding
MIN_FAILED = 5
MIN_PART = 20  # from this many failing mails on, a part of a sender needs a decision, however large the sender is
LATELY, DROP = 3 * DAY, 0.2  # a sender that falls by this share within the latest reports has a problem
NEW = 14 * DAY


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
                      f"AND NOT x.dkim_aligned AND NOT x.spf_aligned GROUP BY x.ip ORDER BY max({TRUSTED}) DESC, sum(x.count) DESC LIMIT 50",
                      (domain, now() - MONTH)).fetchall()
    return [r["ip"] for r in rows if spf.check(dns, r["ip"], domain) == "pass"]


# --- grouping ----------------------------------------------------------------------------------
# Some result in this list of a report row is a pass, for whatever domain.
PASSES = "EXISTS (SELECT 1 FROM json_each(coalesce({}, '[]')) WHERE json_extract(value, '$.result')='pass')"


def key_of(ip, host) -> str:
    return (registrable(host) or host) if host else origin.owned(ip) or network(ip)


def clean(name) -> str:
    """The From domain of a report row, '' if it is none. Reports can contain anything."""
    name = (name or "").lower().rstrip(".")
    return name if is_name(name) else ""


def _others(row, own) -> tuple[set, set, bool]:
    """Foreign domains that signed the mail, foreign technical senders, and whether an own signature was broken."""
    names, broken = {"dkim": set(), "spf": set()}, False
    for kind, target in names.items():
        for e in json.loads(row[kind] or "[]"):
            name = (e.get("domain") or "").lower().rstrip(".")
            if not is_name(name):
                continue
            if registrable(name) != own and e.get("result") == "pass":
                target.add(name)
            elif kind == "dkim" and registrable(name) == own and e.get("result") not in ("pass", "none", None):
                broken = True
    return names["dkim"], names["spf"], broken


def identity(row, own) -> tuple[str, str, str]:
    """What tells failing mail of one server apart: From domain, signing domains, technical senders. At a large provider, only this shows
    whose mail it is. Names are shortened to what somebody can register, because many change with each mail."""
    short = (", ".join(sorted({registrable(n) or n for n in names})[:3]) for names in _others(row, own)[:2])
    return clean(row["header_from"]), *short


def groups(db, domain, in_spf=(), only_trusted=False) -> list[dict]:
    """The senders of the last 30 days. Servers of one organisation count as one sender. Where some of its mail passes, the failing mail is
    split into parts, so that a large provider cannot hide it."""
    trusted = f"AND {TRUSTED} " if only_trusted else ""
    since, found, own, in_spf = now() - MONTH, {}, registrable(domain), set(in_spf)
    decided = {r["sender"]: r for r in db.execute("SELECT * FROM decisions WHERE domain=?", (domain,))}

    def group(ip, host):
        key = key_of(ip, host)
        return found.setdefault(key, {"sender": key, "mails": 0, "passed": 0, "dkim": 0, "spf": 0, "ips": defaultdict(int),
                                      "pending": False, "signed": set(), "envelope": set(), "broken": 0, "in_spf": False,
                                      "microsoft": 0, "named": 0, "home": 0, "arc": 0, "untrusted": 0, "failing": {},
                                      "sent": 0, "sealed": 0, "names": defaultdict(lambda: [0, 0])})

    for row in db.execute(
            "SELECT x.ip, lower(coalesce(x.header_from, r.policy_domain)) AS header_from, h.name AS host, h.ip IS NULL AS pending, sum(x.count) AS mails, "
            "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed, "
            "sum(CASE WHEN x.dkim_aligned THEN x.count ELSE 0 END) AS dkim, sum(CASE WHEN x.spf_aligned THEN x.count ELSE 0 END) AS spf, "
            f"sum(CASE WHEN x.spf_aligned OR {PASSES.format('x.spf')} THEN x.count ELSE 0 END) AS sent, "
            f"sum(CASE WHEN x.dkim_aligned OR {PASSES.format('x.dkim')} THEN x.count ELSE 0 END) AS sealed, "
            "sum(CASE WHEN r.org=? THEN x.count ELSE 0 END) AS microsoft, sum(CASE WHEN x.envelope_to IS NOT NULL THEN x.count ELSE 0 END) AS named, "
            "sum(CASE WHEN x.envelope_to=r.domain OR x.envelope_to IN (SELECT name FROM domains) THEN x.count ELSE 0 END) AS home, "
            "sum(CASE WHEN x.override='arc' AND NOT x.dkim_aligned AND NOT x.spf_aligned THEN x.count ELSE 0 END) AS arc, "
            f"sum(CASE WHEN {TRUSTED} THEN 0 ELSE x.count END) AS untrusted "
            "FROM records x JOIN reports r ON r.id=x.report LEFT JOIN hosts h ON h.ip=x.ip "
            f"WHERE r.domain=? AND r.end>=? {trusted}GROUP BY 1, 2", (MICROSOFT, domain, since)):
        g = group(row["ip"], row["host"])
        for field in ("mails", "passed", "dkim", "spf", "microsoft", "named", "home", "arc", "untrusted", "sent", "sealed"):
            g[field] += row[field]
        g["ips"][row["ip"]] += row["mails"]
        g["pending"] |= bool(row["pending"])
        g["in_spf"] |= row["ip"] in in_spf
        total = g["names"][clean(row["header_from"])]
        total[0] += row["mails"]
        total[1] += row["passed"]
    for row in db.execute(
            "SELECT x.ip, lower(coalesce(x.header_from, r.policy_domain)) AS header_from, h.name AS host, x.dkim, x.spf, sum(x.count) AS mails, "
            f"sum(CASE WHEN {TRUSTED} THEN 0 ELSE x.count END) AS untrusted FROM records x JOIN reports r ON r.id=x.report "
            f"LEFT JOIN hosts h ON h.ip=x.ip WHERE r.domain=? AND r.end>=? AND NOT x.dkim_aligned AND NOT x.spf_aligned {trusted}"
            "GROUP BY 1, 2, 4, 5", (domain, since)):
        g = group(row["ip"], row["host"])
        signed, envelope, broken = _others(row, own)
        g["signed"] |= signed
        g["envelope"] |= envelope
        g["broken"] += row["mails"] * broken
        part = g["failing"].setdefault(identity(row, own), {"failed": 0, "broken": 0, "untrusted": 0})
        part["failed"] += row["mails"]
        part["broken"] += row["mails"] * broken
        part["untrusted"] += row["untrusted"]
    total = sum(g["mails"] for g in found.values())
    limit = min(MIN_PART, max(MIN_FAILED, total // 10000))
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
        g["guess"], g["reason"] = _guess(g, own)
        g["repair"] = "" if g["works"] else _repair(g, domain)
        g["how"] = _how(g)
        g["parts"], g["covers"] = _parts(g, domain, decided)
        g["mixed"] = bool(g["parts"])
        if g["mixed"]:
            g["ask"] = sum(not p["decision"] for p in g["parts"])
        else:
            g["ask"] = int(not g["works"] and not g["small"] and not g["decision"])
        g["settled"] = bool(g["decision"]) or any(p["by"] for p in g["parts"])
    return sorted(found.values(), key=lambda g: (-g["failed"], -g["mails"], g["sender"]))


def _how(g) -> str:
    """One sentence on what the four shares of a sender mean together."""
    spf, dkim, sent, sealed = (g[k] >= FINE * g["mails"] for k in ("spf", "dkim", "sent", "sealed"))
    if spf and dkim:
        return "Both ways work, so its mail still passes when one of them fails."
    if dkim:
        return "DKIM alone carries this mail. That is enough, and it also survives forwarding."
    if spf:
        return "SPF alone carries this mail. It fails when somebody forwards the mail."
    if g["works"]:
        return "Neither way works for all of its mail, but together they are enough."
    if sealed or sent:
        found = " and ".join(t for t, ok in (("the signature is valid", sealed), ("the server may send", sent)) if ok)
        often = "not always" if g["passed"] else "never"
        return f"{found[0].upper()}{found[1:]}, but {often} under your own domain name. DMARC counts only your own."
    return "Much of this mail has neither a valid signature nor a server that its technical sender allows."


def _parts(g, domain, decided) -> tuple[list[dict], dict]:
    """The failing mail of a sender that also has passing mail, by From domain, signing domain and technical sender. Each part from a fixed
    number of mails on needs its own decision, however much other mail the sender has. Also returns which failing mail is in which part."""
    if g["passed"] < MIN_PART or not g["failed"]:
        return [], {}
    chosen, scattered, rest = {}, defaultdict(list), []
    for key, part in g["failing"].items():
        mails, passed = g["names"][key[0]]
        if part["failed"] >= MIN_PART:
            chosen[key] = [key]
        elif not g["works"] or passed < FINE * mails:  # otherwise the usual loss through forwarding
            scattered[key[0]].append(key)

    def failed(keys):
        return sum(g["failing"][k]["failed"] for k in keys)

    for name, keys in scattered.items():
        if failed(keys) >= MIN_PART:
            chosen[name, "*", "*"] = keys
        else:
            rest += keys
    if failed(rest) >= MIN_PART or rest and not chosen and not g["works"] and not g["small"]:
        chosen["*", "*", "*"] = rest
    parts, covers = [], {}
    for (name, signed, envelope), keys in chosen.items():
        p = {field: sum(g["failing"][k][field] for k in keys) for field in ("failed", "broken", "untrusted")}
        various = signed == "*"
        p.update(key="|".join((g["sender"], name, signed, envelope)), sender=g["sender"], from_="" if name == "*" else name, various=various,
                 signed=[] if various else list(filter(None, signed.split(", "))), envelope=[] if various else list(filter(None, envelope.split(", "))),
                 in_spf=g["in_spf"])
        p["label"] = f"{p['from_'] or 'other names'} through {g['sender']}"
        choice = decided.get(p["key"])
        p["by"] = choice["by"] if choice else ""
        p["decision"] = choice["decision"] if choice else _inherited(g, p)
        p["guess"], p["reason"] = _guess_part(p)
        p["repair"] = _repair(p, p["from_"] or domain)
        parts.append(p)
        covers.update(dict.fromkeys(keys, p))
    return sorted(parts, key=lambda p: (-p["failed"], p["key"])), covers


def _inherited(g, p) -> str:
    """The decision about the whole sender, where it fits this part. "Not ours" cannot fit, because other mail of the sender passes as yours."""
    if g["decision"] == "gateway" or g["gateway"] and not g["direct"]:
        return "gateway"
    if g["decision"] == "own" and not g["works"]:
        return "own"
    if g["decision"] == "forwarder" and p["broken"] >= 0.5 * p["failed"]:
        return "forwarder"
    return ""


def role_of(g, row, own) -> str:
    """The decision that applies to failing mail of this sender."""
    part = g["covers"].get(identity(row, own))
    return part["decision"] if part else "gateway" if g["gateway"] else g["decision"]


def returned(db, domain=None) -> dict:
    """domain -> (mails, passed, by SPF, by DKIM) that a security service handed back to the own Microsoft 365 in the last 30 days. Microsoft reports a mail
    when it arrives and again when it comes back, so these would count twice. They say nothing about how other receivers see the domain."""
    totals = defaultdict(lambda: [0, 0, 0, 0])
    for r in db.execute(
            "SELECT r.domain, x.ip, h.name AS host, sum(x.count) AS mails, sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) "
            "AS passed, sum(CASE WHEN x.spf_aligned THEN x.count ELSE 0 END) AS spf, sum(CASE WHEN x.dkim_aligned THEN x.count ELSE 0 END) AS dkim "
            "FROM reports r JOIN records x ON x.report=r.id LEFT JOIN hosts h ON h.ip=x.ip WHERE r.org=? AND r.end>=? "
            "AND (? IS NULL OR r.domain=?) AND (x.envelope_to=r.domain OR x.envelope_to IN (SELECT name FROM domains)) GROUP BY r.domain, x.ip",
            (MICROSOFT, now() - MONTH, domain, domain)):
        total = totals[r["domain"], key_of(r["ip"], r["host"])]
        for n, field in enumerate(("mails", "passed", "spf", "dkim")):
            total[n] += r[field]
    decided = {(r["domain"], r["sender"]): r["decision"] for r in db.execute("SELECT domain, sender, decision FROM decisions")}
    result = {}
    for (name, sender), total in totals.items():
        choice = decided.get((name, sender))
        if choice == "gateway" or not choice and sender in GATEWAYS and total[1] >= FINE * total[0]:
            result[name] = tuple(map(sum, zip(result.get(name, (0, 0, 0, 0)), total)))
    return result


def unused_includes(db, dns, domain, record) -> list[str]:
    """Includes of the SPF record that no mail of the last 90 days needed. Empty when that is not certain."""
    at = now()
    includes = [v for _, m, v, _ in spf.parse(record).terms if m == "include"]
    first = db.execute(f"SELECT min(begin) FROM reports r WHERE domain=? AND end>=? AND {TRUSTED}", (domain, at - 90 * DAY)).fetchone()[0]
    if not includes or not first or first > at - MONTH:
        return []
    ips = [r[0] for r in db.execute("SELECT DISTINCT x.ip FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? "
                                    "AND x.spf_aligned LIMIT 5001", (domain, at - 90 * DAY))]
    if not ips or len(ips) > 5000:
        return []
    for ip in ips:
        # Every answer but a clear no counts as used.
        includes = [i for i in includes if spf.check(dns, ip, i) in ("fail", "softfail", "neutral")]
        if not includes:
            break
    return includes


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


def _guess_part(p) -> tuple[str, str]:
    if p["broken"] >= 0.5 * p["failed"]:
        return "forwarder", ("This mail carries a signature of your domain that no longer fits. That is typical for mailing lists and forwarding, "
                             "which change a mail on its way.")
    return "own", ("Other mail from this provider passes as yours, so this can be a service of yours that is not set up yet. Strangers can use the same "
                   "provider, so choose \"Ours\" only if you know the names.")


def spf_only(g) -> bool:
    """A working sender without a DKIM signature of the domain. Its mail fails as soon as somebody forwards it."""
    return g["works"] and g["mails"] >= 100 and g["dkim"] < 0.05 * g["mails"] and (g["direct"] or not g["gateway"])


def _repair(g, domain) -> str:
    """What to change so that the mail of an own sender passes. The most likely cause comes first."""
    if g["untrusted"] and g["untrusted"] >= g.get("mails", g["failed"]):
        return "Only reporters that nobody has marked as trusted name this mail. The reports can be forged, so change nothing in DNS because of them."
    if g["broken"] >= 0.5 * g["failed"]:
        return (f"The mail is signed for {domain}, but the signature no longer fits. Either something changes the mail after it was signed, "
                "such as a disclaimer or a security service, or the key in DNS is not the one in use. Let the last server on the way sign.")
    if g["signed"]:
        return (f"The service signs with {', '.join(g['signed'])} instead of {domain}. Turn on DKIM for your own domain in the service, "
                "often called domain authentication, and publish the records it shows you.")
    if g["in_spf"] and g["envelope"]:
        return (f"SPF allows this server, but the mail uses {', '.join(g['envelope'])} as its technical sender (Return-Path). Let the service "
                f"sign with DKIM for {domain}. If it cannot, set a technical sender in {domain}.")
    if g["in_spf"]:
        return f"SPF allows this server today, but the mail failed anyway. If SPF was corrected lately, wait for new reports. Otherwise let the server sign with DKIM for {domain}."
    return (f"The mail has no valid signature, and SPF does not allow the server. Let the service sign with DKIM for {domain}, which also survives "
            f"forwarding. If it cannot, add its servers to SPF and use an address in {domain} as the technical sender (Return-Path).")


def _drops(db, domain, found) -> list[dict]:
    """Senders that worked and now fail. Looked at one by one, so that a wave of forged mail does not look like a problem of yours."""
    at = now()
    latest = db.execute(f"SELECT max(end) FROM reports r WHERE domain=? AND end<=? AND {TRUSTED}", (domain, at + DAY)).fetchone()[0] or 0
    if latest < at - 5 * DAY:
        return []
    totals = defaultdict(lambda: [0, 0, 0, 0])  # mails and passed before, mails and passed lately
    for r in db.execute(
            "SELECT x.ip, lower(coalesce(x.header_from, r.policy_domain)) AS header_from, h.name AS host, r.begin>=? AS late, sum(x.count) AS mails, "
            "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed FROM records x JOIN reports r ON r.id=x.report "
            f"LEFT JOIN hosts h ON h.ip=x.ip WHERE r.domain=? AND r.end>=? AND {TRUSTED} GROUP BY 1, 2, 4", (latest - LATELY, domain, at - MONTH)):
        # Also by From domain, because a large provider can hide the failure of one service.
        for name in {"", clean(r["header_from"])}:
            total = totals[key_of(r["ip"], r["host"]), name]
            total[2 * r["late"]] += r["mails"]
            total[2 * r["late"] + 1] += r["passed"]
    skip = {g["sender"] for g in found if g["gateway"] or g["decision"] == "foreign" and not g["mixed"]}
    drops = {}
    for (key, name), (mails, passed, late, late_passed) in sorted(totals.items()):  # the whole sender comes first
        if key not in skip and (key, "") not in drops and mails >= 100 and late >= 20 and passed >= 0.9 * mails \
                and passed / mails - late_passed / late >= DROP:
            drops[key, name] = {"sender": f"{name} through {key}" if name else key, "before": 100 * passed / mails, "now": 100 * late_passed / late,
                                "mails": late}
    return sorted(drops.values(), key=lambda d: -d["mails"])


def _fresh(db, domain, found) -> list[dict]:
    """Failing senders that appeared lately. Needs reports from the time before, otherwise every sender is new."""
    at = now()
    if not db.execute(f"SELECT 1 FROM reports r WHERE domain=? AND begin<? AND {TRUSTED}", (domain, at - 2 * NEW)).fetchone():
        return []
    # Names of servers are kept long enough to recognise a sender over this time.
    old = {key_of(r["ip"], r["host"]) for r in db.execute(
        "SELECT DISTINCT x.ip, h.name AS host FROM records x JOIN reports r ON r.id=x.report LEFT JOIN hosts h ON h.ip=x.ip "
        f"WHERE r.domain=? AND r.end>=? AND r.begin<? AND {TRUSTED}", (domain, at - 45 * DAY, at - NEW))}
    return [g for g in found if g["ask"] and not g["pending"] and g["failed"] >= max(20, 0.4 * g["mails"]) and g["sender"] not in old]


def _names(items, text) -> str:
    return ", ".join(map(text, items[:5])) + (f" and {len(items) - 5} more" if len(items) > 5 else "")


def examine(db, domain, result) -> None:
    """Add findings that need the grouped senders. Anybody can send a report, so only trusted ones may raise an alarm."""
    everyone = groups(db, domain, result.facts.get("in_spf", ()), only_trusted=True)
    # After a DNS change, the comparison in watch.py already names the senders and the likely cause.
    if (drops := _drops(db, domain, everyone)) and not any(f["key"].startswith("watch:") for f in result.findings):
        result.add("sender-drop", "mail", "high", "A sender that worked now fails" if len(drops) == 1 else f"{len(drops)} senders that worked now fail",
                   _names(drops, lambda d: f"{d['sender']} fell from {d['before']:.0f} % to {d['now']:.0f} %") + ". This compares the latest three days "
                   "of reports with the weeks before. AEGIS saw no change in your DNS that explains it.",
                   "Ask who runs this sender what changed. Common causes are a new signing key that is not published, a new server, or a new "
                   "service that changes mails after signing.", about=[d["sender"] for d in drops])
    if fresh := _fresh(db, domain, everyone):
        failed = sum(g["failed"] for g in fresh)
        result.add("sender-new", "mail", "high" if failed >= max(100, 0.01 * sum(g["mails"] for g in everyone)) else "medium",
                   "A new sender fails DMARC" if len(fresh) == 1 else f"{len(fresh)} new senders fail DMARC",
                   _names(fresh, lambda g: f"{g['sender']} ({g['failed']:,} failing mails)") + ". Seen for the first time in the last 14 days.",
                   "Decide on the Senders page whether this mail is yours. If it is, set the service up for your domain. If it is not, "
                   "somebody forges your domain.", about=[g["sender"] for g in fresh])
    if found := [g for g in everyone if spf_only(g)]:
        listed = _names(found, lambda g: f"{g['sender']} ({g['mails']:,} mails)")
        result.add("sender-spf-only", "mail", "medium",
                   ("A sender passes" if len(found) == 1 else f"{len(found)} senders pass") + " DMARC only through SPF",
                   f"{listed}. This mail has no valid DKIM signature of your domain.",
                   "Let these services sign with DKIM for your domain, best before you choose a stricter policy. If one of them only checks your "
                   "mail and hands it back to your own mail server, mark it on the Senders page. It then needs no signature.", about=[g["sender"] for g in found])


# --- the next step for the policy --------------------------------------------------------------

SERIOUS = ("sender-drop", "spf-", "dkim-", "watch:", "dmarc-multiple", "dmarc-invalid", "rua-", "reports-stopped", "change-")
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


def record_with_np(record) -> str:
    """The present record, asking receivers to refuse mail from subdomains that do not exist."""
    parts = [p.strip() for p in record.split(";") if p.strip()]
    kept = [p for p in parts if not re.match(r"np\s*=", p, re.I)]
    after = max((i for i, p in enumerate(kept) if re.match(r"(p|sp)\s*=", p, re.I)), default=0) + 1
    return "; ".join([*kept[:after], "np=reject", *kept[after:]])


def goal(domain, use, dmarc) -> str:
    """The policy to aim for, 'reached', or '' if the domain follows another one or nobody said what it is used for."""
    if not use or not dmarc or dmarc["from"] != domain:
        return ""
    aim, order = "quarantine" if use == "people" else "reject", ("none", "quarantine", "reject")
    policy = dmarc["policy"] if dmarc["policy"] in order else "none"
    found = tags(dmarc["record"])
    testing = found.get("t", "").lower() == "y" or found.get("pct", "100") != "100"
    return "reached" if order.index(policy) >= order.index(aim) and not testing else aim


def looks_unused(state, senders) -> bool:
    """Nothing points to mail from this domain. Without reports that is no proof, so a person has to confirm it."""
    return not state["facts"].get("dkim") and not any(
        g["passed"] or g["pending"] or g["decision"] == "own" or not g["decision"] and g["guess"] != "foreign" for g in senders)


def advice(db, domain, state, senders, use="") -> dict | None:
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
    forwarders = any(p["failed"] and (p["decision"] or p["guess"]) == "forwarder" for g in senders for p in g["parts"] or [g])
    if not testing and (policy == "reject" or policy == "quarantine" and use == "people"):
        return {"state": "done", "policy": policy, "forwarders": forwarders}
    if policy == "quarantine" and not testing and not use:
        return {"state": "choose", "policy": policy}
    target = policy if testing else "reject" if use == "none" else NEXT[policy]
    value = record_with(dmarc["record"], target)
    change = {"policy": policy, "target": target, "value": value, "record": f'_dmarc.{domain}. TXT "{value}"', "old": f'_dmarc.{domain}. TXT "{dmarc["record"]}"', "sp": found.get("sp", ""),
              "permissions": dmarc.get("permissions", [])}
    if use == "none":
        sending = [g["sender"] for g in senders if g["passed"]]
        return {**change, "state": "wait" if sending else "ready", "unused": True, "seen": bool(senders), "untrusted": [], "ask": 0, "mails": 0,
                "todo": [f"The reports show mail that passes DMARC, from {_names(sending, str)}. So the domain does send mail. Change what it is "
                         "used for, or find out who sends."] if sending else []}
    basis = groups(db, domain, state["facts"].get("in_spf", ()), only_trusted=True)
    every = sum(g["mails"] for g in senders)
    trusted, untrusted, gaps = sum(g["mails"] for g in basis) / every if every else 1, [], ""
    if trusted < ENOUGH:
        untrusted = [dict(r) for r in db.execute(
            f"SELECT DISTINCT m.id, m.name FROM reports r JOIN mailboxes m ON m.id=r.mailbox_id WHERE r.domain=? AND r.end>=? AND NOT {TRUSTED}",
            (domain, now() - MONTH))]
        if every and not untrusted:
            gaps = f"Only {100 * trusted:.0f} % of the mail comes from reports that AEGIS trusts, {100 * ENOUGH:.0f} % are needed. The others lost their " \
                   "mailbox. Connect it again and choose the reporters, or wait until these reports are older than 30 days."
    at, todo = now(), [gaps] if gaps else []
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
    own = [g["sender"] for g in basis if not g["mixed"] and g["decision"] == "own" and not g["works"] and not g["small"]]
    if own := own + [p["label"] for g in basis for p in g["parts"] if p["decision"] == "own"]:
        todo.append(f"Repair your own senders whose mail fails: {', '.join(own[:5])}{' and others' if len(own) > 5 else ''}.")
    if target == "reject" and (bare := [g["sender"] for g in basis if spf_only(g)]):
        todo.append(f"Let {_names(bare, str)} sign with DKIM. The standard demands signatures for p=reject, because forwarded mail passes only with them.")
    if serious := [r["title"] for r in db.execute("SELECT key, title FROM findings WHERE domain=?", (domain,)) if r["key"].startswith(SERIOUS)
                                       and r["key"] not in ("spf-ptr", "spf-ignored")]:
        todo.append(f"Solve first: {serious[0]}{f' and {len(serious) - 1} more' if len(serious) > 1 else ''}.")
    for recent in db.execute("SELECT kind, outcome FROM dns_changes WHERE domain=? AND kind IN ('SPF','DKIM') AND at>=?", (domain, at - 14 * DAY)):
        if json.loads(recent["outcome"] or '{"state":"watching"}')["state"] == "watching":
            todo.append(f"Wait until the 14 days after the last {recent['kind']} change are over.")
            break
    seen = [state["areas"].get(a, {}) for a in ("forgery", "mail")]
    # The missing choice of reporters has a line of its own.
    if any(set(a.get("reasons") or ()) - {UNTRUSTED} or a.get("state") == "unknown" and not a.get("reasons") for a in seen):
        todo.append("AEGIS could not check everything. The reasons are at the top of this page.")
    lost = defaultdict(int)
    for g in senders:
        for p in g["parts"]:
            lost[p["decision"] or "open"] += p["failed"]
        lost["gateway" if g["gateway"] else g["decision"] or "open"] += g["failed"] - sum(p["failed"] for p in g["parts"])
    mails, passed = sum(g["mails"] for g in senders), sum(g["passed"] for g in senders)
    return {**change, "state": "wait" if todo or untrusted or ask else "ready", "untrusted": untrusted, "trusted": trusted, "ask": ask, "todo": todo,
            "age": age, "mails": mails, "failed": mails - passed, "lost": dict(lost), "silent": bool(mails) and not passed}
