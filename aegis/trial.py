"""Shows what a DNS record would do before it is published. Nothing is stored and nothing is changed in DNS."""

import copy
import json
import re
from collections import defaultdict

from . import checks, senders, spf
from .checks import tags
from .dnsclient import Answer, is_name, registrable, within
from .monitor import gather
from .store import TRUSTED, now

KINDS = ("DMARC", "SPF", "DKIM", "MX")
MAX_PAIRS = 50000
EFFECT = {"none": "are still delivered and only reported", "quarantine": "go to spam", "reject": "are refused"}


def clean(kind, text) -> list[str]:
    """The values from the form, one per line. Also accepts a whole line of a zone file."""
    if len(text) > 8000 or not all(c.isprintable() or c in "\r\n\t" for c in text):
        raise ValueError("The record is too long or contains characters that are not allowed.")
    values = []
    for line in filter(None, (part.strip() for part in text.splitlines())):
        if kind == "MX":
            m = re.fullmatch(r"(?:\S+\s+(?:\d+\s+)?(?:IN\s+)?MX\s+)?(\d{1,5})\s+(\S+)", line, re.I)
            host = m[2].rstrip(".").lower() if m else ""
            if not m or int(m[1]) > 65535 or host and not is_name(host):
                raise ValueError("Write each mail server as priority and name, for example: 10 mail.example.com")
            values.append(f"{int(m[1])} {host or '.'}")
        else:
            quoted = re.findall(r'"((?:[^"\\]|\\.)*)"', line)
            values.append("".join(quoted) if quoted else line)
    if len(values) > 20:
        raise ValueError("These are too many records.")
    return sorted(values, key=lambda v: (int(v.split()[0]), v)) if kind == "MX" else sorted(values)


def with_record(dns, kind, name, values):
    """The same view of DNS, but with other values for one record."""
    rdtype, new = ("MX" if kind == "MX" else "TXT"), list(values)
    if kind == "SPF":  # other TXT records at this name stay
        new += [v for v in dns.get(name, "TXT").values if not re.match(r"v=spf1( |$)", v, re.I)]
    changed = copy.copy(dns)
    changed.cache = {**dns.cache, (name, rdtype): Answer("ok" if new else "nodata", new, name)}
    return changed


def aligned(domain, sender, strict) -> bool:
    domain, sender = domain.lower().rstrip("."), sender.lower().rstrip(".")
    return domain == sender or not strict and is_name(domain) and registrable(domain) is not None \
        and registrable(domain) == registrable(sender)


def _spf_changes(rows, domain, before, after) -> dict:
    """(ip, technical sender) -> pass, lost or unknown, only where the change makes a difference"""
    mails = defaultdict(int)
    for row in rows:
        for e in row["spf"]:
            mails[row["ip"], e["domain"]] += row["mails"]
    found = {}
    for n, (ip, name) in enumerate(sorted(mails, key=lambda pair: -mails[pair])):
        if n >= MAX_PAIRS:
            found[ip, name] = "unknown"
            continue
        old, new = spf.check(before, ip, name), spf.check(after, ip, name)
        if old != new and "pass" in (old, new):
            found[ip, name] = "unknown" if "unknown" in (old, new) else "pass" if new == "pass" else "lost"
    return found


def effect(db, domain, kind, name, before, after, old_record, new_record) -> dict:
    """What the mail of the last 30 days would have done. Starts from the reported results and applies only the change."""
    rows = []
    for r in db.execute("SELECT x.ip, h.name AS host, coalesce(x.header_from, r.policy_domain) AS sender, x.dkim, x.spf, x.dkim_aligned, "
                        "x.spf_aligned, sum(x.count) AS mails FROM records x JOIN reports r ON r.id=x.report LEFT JOIN hosts h ON h.ip=x.ip "
                        f"WHERE r.domain=? AND r.end>=? AND {TRUSTED} GROUP BY 1, 3, 4, 5, 6, 7", (domain, now() - senders.MONTH)):
        entries = {k: [{**e, "domain": e["domain"].lower().rstrip(".")} for e in json.loads(r[k] or "[]") if e.get("domain")]
                   for k in ("dkim", "spf")}
        entries["raw"] = {"header_from": senders.clean(r["sender"]), "dkim": r["dkim"], "spf": r["spf"]}
        entries["spf"] = [e for e in entries["spf"] if is_name(e["domain"]) and aligned(e["domain"], r["sender"], False)]
        rows.append({**dict(r), **entries})
    changes = _spf_changes(rows, domain, before, after) if kind in ("SPF", "MX") else {}
    old, new = tags(old_record), tags(new_record)
    modes = {t: (old.get(t, "r").lower() == "s", new.get(t, "r").lower() == "s") for t in ("adkim", "aspf")} if kind == "DMARC" else {}
    total = {"mails": 0, "before": 0, "after": 0, "unclear": 0}
    moved = defaultdict(lambda: [0, 0])  # sender -> mails lost, mails gained
    failing = defaultdict(list)
    for r in rows:
        dkim, by_spf, unclear = bool(r["dkim_aligned"]), bool(r["spf_aligned"]), False
        passed = dkim or by_spf
        if modes and modes["adkim"][0] != modes["adkim"][1]:
            dkim = any(e.get("result") == "pass" and aligned(e["domain"], r["sender"], modes["adkim"][1]) for e in r["dkim"])
        if modes and modes["aspf"][0] != modes["aspf"][1]:
            by_spf = any(e.get("result") == "pass" and aligned(e["domain"], r["sender"], modes["aspf"][1]) for e in r["spf"])
        if kind == "DKIM" and dkim:
            signed = [f"{e.get('selector', '')}._domainkey.{e['domain']}".lower() for e in r["dkim"]
                      if e.get("result") == "pass" and aligned(e["domain"], r["sender"], False)]
            if signed and set(signed) == {name}:
                if not tags(new_record).get("p"):
                    dkim = False
                elif tags(new_record)["p"] != tags(old_record).get("p"):
                    unclear = not by_spf
        for e in r["spf"]:
            change = changes.get((r["ip"], e["domain"]))
            if change == "unknown":
                unclear |= not dkim
            elif change:
                by_spf = change == "pass"
        still = dkim or by_spf
        total["mails"] += r["mails"]
        total["before"] += r["mails"] * passed
        total["after"] += r["mails"] * still
        total["unclear"] += r["mails"] * unclear
        key = senders.key_of(r["ip"], r["host"])
        if passed != still:
            moved[key][still] += r["mails"]
        if not still:
            failing[key].append((r["mails"], r["raw"]))
    known = {g["sender"]: g for g in senders.groups(db, domain, only_trusted=True)}
    decided = {k: "gateway" if g["gateway"] else g["decision"] for k, g in known.items()}

    def listed(side):
        found = [{"sender": k, "mails": v[side], "decision": decided.get(k, "")} for k, v in moved.items() if v[side]]
        return sorted(found, key=lambda s: -s["mails"])

    lost = defaultdict(int)
    for key, rows in failing.items():
        for mails, raw in rows:
            lost[key in known and senders.role_of(known[key], raw, registrable(domain)) or "open"] += mails
    return {**total, "lost": listed(0), "gained": listed(1), "failing": dict(lost)}


def run(store, dns, rdap, domain, kind, name, values) -> dict:
    """Examine the domain as it is and as it would be."""
    with store.db() as db:
        reports = gather(db, domain)
        extra = [r[0] for r in db.execute("SELECT name FROM extra_names WHERE domain=?", (domain,))]
    pages = {}

    def get(client, url, limit, *more):
        if url not in pages:
            try:
                pages[url] = checks.fetch(client, url, limit, *more)
            except checks.FetchError as e:
                pages[url] = e
        if isinstance(pages[url], Exception):
            raise pages[url]
        return pages[url]

    present = dns.get(name, "MX" if kind == "MX" else "TXT")
    if not present.known:
        raise ValueError("The present record could not be read, so nothing can be compared. Try again in a few minutes.")
    before = checks.examine(dns, domain, reports, extra, rdap, get, now())
    if before.internal:
        raise ValueError("The DNS server in use shows an internal version of this domain. Enter public DNS servers under Settings first.")
    changed = with_record(dns, kind, name, values)
    after = checks.examine(changed, domain, reports, extra, rdap, get, now())
    start = {"DMARC": "v=dmarc1", "SPF": "v=spf1"}.get(kind, "")
    old = [v for v in present.values if v.lower().startswith(start)]
    with store.db() as db:
        mail = effect(db, domain, kind, name, dns, changed, old[0] if len(old) == 1 else "", values[0] if len(values) == 1 else "")
    known, fresh = ({(f["key"], f["title"]) for f in r.findings} for r in (before, after))
    policies = [r.facts.get("dmarc", {}).get("policy") or "none" for r in (before, after)]
    result = {"new": [f for f in after.findings if (f["key"], f["title"]) not in known],
              "solved": [f for f in before.findings if (f["key"], f["title"]) not in fresh],
              "doubts": [reason for reasons in after.unknown.values() for reason in reasons],
              "lookups": [r.facts.get("spf", {}).get("lookups") for r in (before, after)],
              "old": old[0] if len(old) == 1 else "", "policies": policies, "mail": mail, "spf": after.facts.get("spf") if kind == "SPF" and values else None, "permissions": after.facts.get("dmarc", {}).get("permissions", []) if kind == "DMARC" and values else [], "same": sorted(old) == sorted(values)}
    return {**result, "verdict": _verdict(result)}


def _verdict(r) -> tuple[str, str]:
    mail, strength = r["mail"], ("none", "quarantine", "reject")
    if r["same"]:
        return "info", "This is the present record."
    if any(f["severity"] != "medium" for f in r["new"]):
        return "bad", "Do not publish this. It causes a serious problem."
    if lost := sum(s["mails"] for s in mail["lost"] if s["decision"] != "foreign"):
        return "bad", f"{lost:,} mails that pass today would fail."
    hit = sum(n for who, n in mail["failing"].items() if who != "foreign")
    if strength.index(r["policies"][1]) > strength.index(r["policies"][0]) and hit:
        return "warn", f"{hit:,} mails that may be wanted {EFFECT[r['policies'][1]]}."
    if mail["unclear"]:
        return "warn", f"The effect on {mail['unclear']:,} mails is not certain."
    if r["new"]:
        return "warn", "It causes a new finding."
    if r["doubts"]:
        return "warn", "No harm was found, but not everything could be checked."
    if not mail["mails"]:
        return "warn", "The record looks right, but there are no trusted reports to test it against."
    return "good", "No harm was found in the mail that trusted reporters saw in the last 30 days."


def choices(records, domain) -> list[dict]:
    return [r for r in records if r["kind"] in KINDS and within(r["name"], domain)]
