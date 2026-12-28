"""Compares report results before and after an observed DNS change."""

import ipaddress
import json
import time
from collections import defaultdict

DAY = 86400
WATCH = 14 * DAY
SEARCH = 30 * DAY  # a drop is still reported this long after the change
BEFORE = 30 * DAY
RECENT = 7 * DAY  # after a week, only the latest week counts, so that a repair becomes visible
MIN_MAILS = 20
DROP = 0.05
KINDS = ("DMARC", "SPF", "DKIM")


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
            f"FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND {condition} GROUP BY 1, 2, 3",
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
                   + (", shown here," if previous else "") + " or correct the new one.", previous)
