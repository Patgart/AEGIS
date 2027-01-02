"""Compares report results before and after an observed DNS change."""

import ipaddress
import json
import time
from collections import defaultdict

from .store import TRUSTED

DAY = 86400
WATCH = 14 * DAY
SEARCH = 30 * DAY  # a drop is still reported this long after the change
BEFORE = 30 * DAY
RECENT = 7 * DAY  # after a week, only the latest week counts, so that a repair becomes visible
MIN_MAILS = 20
DROP = 0.05
KINDS = ("DMARC", "SPF", "DKIM")
# Changes that somebody would make who takes over a domain or wants to forge its mail: kind -> (key, area, title, what it can mean)
CRUCIAL = {
    "NS": ("change-ns", "dns", "The name servers changed", "They answer every question about the domain."),
    "MX": ("change-mx", "mail", "The mail servers changed", "They receive all mail to the domain."),
    "DS": ("change-ds", "dns", "The DNSSEC entry (DS) changed", "It decides which signatures of the domain count as genuine."),
    "DMARC": ("change-dmarc", "forgery", "The DMARC policy became weaker", "Receivers now do less against forged mail."),
}


def network(ip: str) -> str:
    """Large senders rotate addresses, so neighbours are treated as one sender."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    return str(ipaddress.ip_network(f"{ip}/{24 if address.version == 4 else 48}", strict=False))


def _totals(db, domain, condition, values):
    totals = defaultdict(lambda: [0, 0, 0])  # mails, passed, failed and blocked
    for row in db.execute(
            "SELECT x.ip, x.disposition, (x.dkim_aligned OR x.spf_aligned) AS passed, sum(x.count) AS mails "
            f"FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND {condition} AND {TRUSTED} GROUP BY 1, 2, 3",
            (domain, *values)):
        total = totals[network(row["ip"])]
        total[0] += row["mails"]
        if row["passed"]:
            total[1] += row["mails"]
        elif row["disposition"] in ("quarantine", "reject"):
            total[2] += row["mails"]
    return totals


def compare(db, domain, change, now) -> dict:
    """state: watching, harm, ok or no-data"""
    at = change["at"]
    # A report that spans the change says nothing about either side.
    before = _totals(db, domain, "r.end<=? AND r.end>?", (at, at - BEFORE))
    start = max(at, now - RECENT)
    after = _totals(db, domain, "r.begin>=?", (start,))
    harmed = []
    for net, (mails, passed, _) in before.items():
        later, later_passed, blocked = after.get(net, (0, 0, 0))
        if mails < MIN_MAILS or later < MIN_MAILS:
            continue
        was, now_is = passed / mails, later_passed / later
        # Mail that hardly ever passed is probably forged; blocking it is the purpose of the policy.
        if was - now_is >= DROP or (change["kind"] == "DMARC" and was >= 0.5 and blocked >= max(5, later * DROP)):
            harmed.append({"net": net, "before": round(100 * was, 1), "after": round(100 * now_is, 1),
                           "mails": later, "blocked": blocked})
    harmed.sort(key=lambda h: -h["mails"])
    age = now - at
    if harmed:
        state = "harm"
    elif age < WATCH:
        state = "watching"
    else:
        state = "ok" if after or change["outcome"] and json.loads(change["outcome"])["seen"] else "no-data"
    return {"state": state, "day": min(age // DAY + 1, 14), "harmed": harmed[:20], "seen": sum(t[0] for t in after.values())}


def run(db, domain, result, now) -> None:
    """Update the outcome of recent changes and add a finding where results became worse."""
    changes = db.execute("SELECT * FROM dns_changes WHERE domain=? AND kind IN (?,?,?) AND at>=? ORDER BY at DESC, id DESC",
                         (domain, *KINDS, now - SEARCH)).fetchall()
    replaced, blamed = set(), set()
    for change in changes:
        key = (change["kind"], change["name"])
        if key in replaced:
            old = json.loads(change["outcome"] or "{}")
            if old.get("state") == "watching":
                db.execute("UPDATE dns_changes SET outcome=? WHERE id=?", (json.dumps({**old, "state": "replaced"}), change["id"]))
            continue
        replaced.add(key)
        outcome = compare(db, domain, change, now)
        db.execute("UPDATE dns_changes SET outcome=? WHERE id=?", (json.dumps(outcome), change["id"]))
        harmed = [h for h in outcome["harmed"] if h["net"] not in blamed]
        if not harmed:
            continue
        blamed |= {h["net"] for h in harmed}
        day = time.strftime("%Y-%m-%d", time.gmtime(change["at"]))
        lines = ", ".join(f"{h['net']} from {h['before']} % to {h['after']} %" +
                          (f" with {h['blocked']:,} mails blocked" if h["blocked"] else "") for h in harmed[:5])
        others = sorted({c["kind"] for c in changes if c["id"] != change["id"] and abs(c["at"] - change["at"]) < WATCH})
        text = (f"AEGIS saw the {change['kind']} record of {change['name']} change on {day}. Since then, fewer mails pass DMARC: "
                f"{lines}. The change is a likely cause, not a certain one.")
        if others:
            text += f" Around the same time, {' and '.join(others)} changed too."
        previous = "\n".join(f'{change["name"]}. TXT "{v}"' for v in json.loads(change["old"]))
        result.add(f"watch:{change['id']}", "mail", "high", f"Mail got worse after the {change['kind']} change", text,
                   "Check whether these senders are yours. If so, publish the previous record again"
                   + (", shown here," if previous else "") + " or correct the new one.", previous, about=[h["net"] for h in harmed])


def _strength(values, own_record=True) -> tuple[int, int, int]:
    """How strictly a DMARC record treats the domain, its subdomains, and names that do not exist. An inherited one counts as for a subdomain."""
    if len(values) != 1:
        return 0, 0, 0  # receivers ignore several records
    found = {k.strip().lower(): v.strip().lower() for k, _, v in (part.partition("=") for part in values[0].split(";"))}
    own = found.get("p", "")
    sub = found.get("sp") or own
    if not own_record:
        own = found["np"] = sub
    # Test mode, and a share below 100 % at older receivers, take a part of the effect away.
    tested = found.get("t") == "y" or found.get("pct", "100") != "100"
    ranks = ({"quarantine": 2, "reject": 4}.get(policy, 0) for policy in (own, sub, found.get("np") or sub))
    return tuple(rank - tested if rank else 0 for rank in ranks)


def _short(kind, values) -> str:
    if kind == "DMARC":
        parts = [p.strip() for v in values for p in v.split(";") if p.partition("=")[0].strip().lower() in ("p", "sp", "np", "t", "pct")]
        return ", ".join(parts)[:200] or "no policy"
    return ", ".join(values[:6])[:400] + (" and more" if len(values) > 6 else "") or "none"


def crucial(db, domain, result) -> None:
    """Add a finding for each important change until somebody confirms it or the old value is back."""
    open_changes = {}
    for change in db.execute("SELECT * FROM dns_changes WHERE domain=? AND confirmed_by IS NULL AND kind IN (?,?,?,?) ORDER BY id",
                             (domain, *CRUCIAL)):
        open_changes.setdefault((change["kind"], change["name"]), []).append(change)
    for (kind, name), changes in open_changes.items():
        # Several steps count as one change, so that a detour cannot hide where it began.
        old, new, last = json.loads(changes[0]["old"]), json.loads(changes[-1]["new"]), changes[-1]
        if kind == "DMARC":
            inherited = result.facts.get("dmarc", {})
            if not new and inherited.get("from") not in (None, domain):
                new = [inherited["record"]]  # the domain above steps in
            now_is = _strength(new, name == f"_dmarc.{domain}" and changes[-1]["new"] != "[]")
            before = [(_strength(json.loads(c["old"]), name == f"_dmarc.{domain}"), json.loads(c["old"])) for c in changes]
            stronger = [b for b in before if any(a > z for a, z in zip(b[0], now_is, strict=True))]
            if not stronger:
                continue
            old = max(stronger, key=lambda b: b[0])[1]
            # An edit that leaves the policy alone, such as another report address, is no news.
            last = [c for c in changes if _strength(json.loads(c["old"])) != _strength(json.loads(c["new"]))][-1]
        elif old == new:
            continue
        key, area, title, meaning = CRUCIAL[kind]
        day = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(last["at"]))
        of = f" of {name}" if name not in (domain, f"_dmarc.{domain}") else ""
        rdtype, quote = ("TXT", '"') if kind == "DMARC" else (kind, "")
        previous = "\n".join(f"{name}. {rdtype} {quote}{v}{'.' if kind in ('NS', 'MX') and not v.endswith('.') else ''}{quote}" for v in old)
        result.add(f"{key}:{last['id']}", area, "high", title,
                   f"AEGIS saw this{of} on {day}. Before: {_short(kind, old)}. Now: {_short(kind, new)}. {meaning}",
                   "If you or your provider made this change, confirm it on the page of the domain. If nobody knows about it, sign in at your "
                   "registrar and DNS provider at once, " + ("restore the previous record" if previous else "remove the new record") +
                   ", change the passwords and look for other changes.", previous)
