"""The way of the mail from the domain over the sending networks to the receivers that report it. Python calculates, the template draws."""

from collections import defaultdict

from . import origin
from .senders import MONTH, key_of

NETWORKS, REPORTERS = 7, 7          # boxes per column, the last one collects the rest
WIDTH, BOX, TOP = 960, 216, 28      # of the drawing, of a box, and the room for the column titles
TALL, GAP, THICK = 46, 12, 34       # height of a box, room between two, thickness of all mail together
LARGE = 10                          # networks in the open part of the table
UNKNOWN = "Unknown network"


def _shorten(text, longest=24) -> str:
    """Capitals are wider, and some networks write their whole name in them."""
    width = 0
    for i, letter in enumerate(text):
        width += 1.35 if letter.isupper() else 1
        if width > longest:
            return text[:i - 1].rstrip() + "…"
    return text


def _add(target, row):
    for field in ("mails", "passed", "dkim", "spf"):
        target[field] = target.get(field, 0) + row[field]


def networks(db, domain, now) -> list[dict]:
    """All mail of the last 30 days by sending network, with the senders inside it and the reporters that saw it."""
    found = {}
    for row in db.execute(
            "SELECT x.ip, h.name AS host, r.org, sum(x.count) AS mails, "
            "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed, "
            "sum(CASE WHEN x.dkim_aligned THEN x.count ELSE 0 END) AS dkim, sum(CASE WHEN x.spf_aligned THEN x.count ELSE 0 END) AS spf "
            "FROM records x JOIN reports r ON r.id=x.report LEFT JOIN hosts h ON h.ip=x.ip "
            "WHERE r.domain=? AND r.end>=? GROUP BY x.ip, r.org", (domain, now - MONTH)):
        if not row["mails"]:
            continue
        o = origin.of(row["ip"])
        n = found.setdefault(o.name, {"name": o.name or UNKNOWN, "numbers": defaultdict(int), "senders": {}, "reporters": {}, "countries": defaultdict(int)})
        key = key_of(row["ip"], row["host"])
        s = n["senders"].setdefault(key, {"sender": key, "ips": defaultdict(int), "countries": defaultdict(int)})
        for target in (n, s, n["reporters"].setdefault(row["org"], {})):
            _add(target, row)
        s["ips"][row["ip"]] += row["mails"]
        if o.number:
            n["numbers"][o.number] += row["mails"]
        for target in (n, s):
            if o.country:
                target["countries"][o.country] += row["mails"]

    def largest(numbers):
        return sorted(numbers, key=lambda k: (-numbers[k], k))

    for n in found.values():
        n["senders"] = sorted(n["senders"].values(), key=lambda s: (-s["mails"], s["sender"]))
        n["count"] = sum(len(s["ips"]) for s in n["senders"])
        for s in n["senders"]:
            s["count"], s["ips"], s["countries"] = len(s["ips"]), largest(s["ips"])[:5], largest(s["countries"])
        n["countries"], n["numbers"] = largest(n["countries"]), largest(n["numbers"])
    return sorted(found.values(), key=lambda n: (-n["mails"], n["name"]))


def split(found) -> tuple[list, list]:
    """The networks worth a look, and the many small ones that would only hide them."""
    limit = sum(n["mails"] for n in found) / 1000
    large = [n for n in found[:LARGE] if n["mails"] >= limit]
    return large, found[len(large):]


def _column(items, x, height) -> list[dict]:
    """Boxes one below the other, in the middle of the drawing."""
    y = TOP + (height - len(items) * (TALL + GAP) + GAP) / 2
    for item in items:
        item.update(x=x, y=round(y, 1), label=_shorten(item["name"]), middle=y + TALL / 2)
        y += TALL + GAP
    return items


def picture(domain, found) -> dict | None:
    """Boxes and bands. Each band is split into the mail that passes and the mail that fails."""
    total = sum(n["mails"] for n in found)
    if not total:
        return None
    middle, reporters = [], {}
    for n in found:
        if len(found) > NETWORKS and len(middle) >= NETWORKS - 1:
            if len(middle) == NETWORKS - 1:
                middle.append({"name": f"{len(found) - NETWORKS + 1} other networks", "to": defaultdict(dict)})
        else:
            middle.append({"name": n["name"], "to": defaultdict(dict)})
        _add(middle[-1], n)
        for org, part in n["reporters"].items():
            _add(middle[-1]["to"][org], part)
            _add(reporters.setdefault(org, {"name": org}), part)
    right = sorted(reporters.values(), key=lambda r: (-r["mails"], r["name"]))
    place = {r["name"]: min(i, REPORTERS - 1) if len(right) > REPORTERS else i for i, r in enumerate(right)}
    if len(right) > REPORTERS:
        rest = {"name": f"{len(right) - REPORTERS + 1} other reporters"}
        for r in right[REPORTERS - 1:]:
            _add(rest, r)
        right[REPORTERS - 1:] = [rest]
    height = max(len(middle), len(right)) * (TALL + GAP) - GAP
    left = _column([{"name": domain, "mails": total, "passed": sum(n["passed"] for n in found)}], 0, height)
    _column(middle, (WIDTH - BOX) / 2, height)
    _column(right, WIDTH - BOX, height)
    links = []
    for i, m in enumerate(middle):
        links.append((left[0], m, m["passed"], m["mails"] - m["passed"]))
        parts = defaultdict(lambda: [0, 0])
        for org, part in m["to"].items():
            parts[place[org]][0] += part["passed"]
            parts[place[org]][1] += part["mails"] - part["passed"]
        links += [(m, right[j], *parts[j]) for j in sorted(parts)]
    size = THICK / total
    out, into, bands = {}, {}, []
    for a, b, passed, failed in links:
        for kind, mails in (("pass", passed), ("fail", failed)):
            if not mails:
                continue
            wide = mails * size
            ends = []
            for used, box in ((out, a), (into, b)):
                start = used.setdefault(id(box), box["middle"] - box["mails"] * size / 2)
                ends.append(start + wide / 2)
                used[id(box)] = start + wide
            x1, x2 = a["x"] + BOX, b["x"]
            half = (x1 + x2) / 2
            bands.append({"kind": kind, "wide": round(max(1.0, wide), 1),
                          "path": f"M{x1:.0f} {ends[0]:.1f}C{half:.0f} {ends[0]:.1f} {half:.0f} {ends[1]:.1f} {x2:.0f} {ends[1]:.1f}",
                          "tip": f"{a['name']} to {b['name']}: {mails:,} mails {kind} DMARC"})
    return {"width": WIDTH, "height": round(TOP + height + 2), "box": BOX, "tall": TALL, "bands": bands, "boxes": left + middle + right,
            "titles": [{"x": b[0]["x"], "text": t} for b, t in ((left, "Your domain"), (middle, "Sent from network"), (right, "Reported by"))]}
