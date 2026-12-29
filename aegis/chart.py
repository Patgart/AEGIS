"""Daily results as two small bar charts with one time axis. Python calculates, the template draws."""

import json
import time
from collections import defaultdict

DAY = 86400
WIDTH, HEIGHT, LEFT, TOP, BOTTOM = 720, 120, 52, 16, 20


def nice(value: int) -> int:
    """The next round number, as the top of an axis."""
    size = 1
    while True:
        for step in (1, 2, 5):
            if step * size >= value:
                return step * size
        size *= 10


def short(n: int) -> str:
    return f"{n // 1000:,}K" if n >= 10000 and n % 1000 == 0 else f"{n:,}"


def _bar(x, width, value, top) -> str:
    """A column with a round upper end, at least one pixel high so that a small number stays visible."""
    base, height = HEIGHT - BOTTOM, 0.0
    height = max(1.0, value / top * (base - TOP))
    r = min(4, width / 2, height)
    return (f"M{x:.1f} {base}v{-(height - r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{width - 2 * r:.1f}"
            f"q{r:.1f} 0 {r:.1f} {r:.1f}v{height - r:.1f}z")


def daily(db, domain, now, longest=90) -> dict | None:
    """One domain, or a list of domains together. DNS changes are marked only for one."""
    names = json.dumps([domain] if isinstance(domain, str) else list(domain))
    days = defaultdict(lambda: [0, 0])
    for row in db.execute(
            "SELECT (r.begin + r.end) / 2 / 86400 AS day, sum(x.count) AS mails, "
            "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN 0 ELSE x.count END) AS failed "
            "FROM records x JOIN reports r ON r.id=x.report WHERE r.domain IN (SELECT value FROM json_each(?)) AND r.end>=? GROUP BY 1", (names, now - longest * DAY)):
        if row["day"] <= now // DAY:
            days[row["day"]] = [row["mails"], row["failed"]]
    if not days:
        return None
    last = now // DAY
    first = max(min(min(days), last - 13), last - longest + 1)
    slot = (WIDTH - LEFT) / (last - first + 1)
    width = min(24, max(1.5, slot - 2))

    def date(day):
        return time.strftime("%Y-%m-%d", time.gmtime(day * DAY))

    def middle(day):
        return LEFT + (day - first + 0.5) * slot

    panels = []
    for title, index in (("Mails per day", 0), ("Mails per day that fail DMARC", 1)):
        top = nice(max(1, *(d[index] for d in days.values())))
        panels.append({"title": title, "kind": "all" if index == 0 else "failed", "top": short(top), "bars": [
            {"path": _bar(middle(d) - width / 2, width, v[index], top) if v[index] else "", "x": round(middle(d) - slot / 2, 1),
             "tip": f"{date(d)}: {v[0]:,} mails, {v[1]:,} fail"} for d, v in sorted(days.items()) if d >= first]})
    marks = defaultdict(list)
    for c in db.execute("SELECT kind, name, at FROM dns_changes WHERE domain=? AND at>=? ORDER BY at", (domain if isinstance(domain, str) else None, first * DAY)):
        marks[c["at"] // DAY].append(f"{c['kind']} of {c['name']}")
    return {"panels": panels, "slot": round(slot, 1), "width": WIDTH, "height": HEIGHT, "left": LEFT, "base": HEIGHT - BOTTOM, "topline": TOP,
            "ticks": [{"x": round(middle(d), 1), "text": date(d), "at": at} for d, at in
                      ((first, "start"), ((first + last) // 2, "middle"), (last, "end"))],
            "marks": [{"n": n, "x": round(middle(d), 1), "day": date(d), "what": sorted(set(what))} for n, (d, what) in enumerate(marks.items(), 1)],
            "table": [{"day": date(d), "mails": v[0], "failed": v[1]} for d, v in sorted(days.items(), reverse=True)]}
