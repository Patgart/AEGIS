"""The mail of a domain as a map: from its senders through SPF and DKIM to the policy and the mailbox. Python calculates, the template draws.
Every height is to scale, except that the thinnest lines are drawn a little thicker so that they stay visible."""

from .checks import tags
from .flow import _shorten

WIDTH, START, SPF, DKIM, BEND, JOIN, GATE = 660, 162, 238, 332, 348, 400, 476
ENDS = {"refused": 534, "spam": 580, "delivered": 650}
END_OF = {"none": "delivered", "quarantine": "spam", "reject": "refused"}
TOP, ROW, ALL, THIN, APART = 58, 40, 150, 1.5, 74  # first row, least height of a row, height of all mail, thinnest line, room between pass and fail
ROWS, ASKED = 8, 3  # lines on the map, and how many of them are kept for senders without a decision
FIELDS = ("mails", "passed", "spf", "dkim")


def in_force(dmarc) -> tuple[str, str]:
    """(policy that receivers apply today, remark). With t=y they act one step milder than the record says (RFC 9989)."""
    policy = dmarc.get("policy") if dmarc else ""
    if policy not in END_OF:
        return "none", "There is no valid policy, so receivers deliver failing mail."
    found = tags(dmarc["record"])
    if found.get("t", "").lower() == "y" and policy != "none":
        return ("quarantine" if policy == "reject" else "none"), f"The record says {policy}, but in test mode receivers act one step milder."
    if found.get("pct", "100") != "100" and policy != "none":
        return policy, "The record has a pct value, so some receivers apply the policy only to a part of the failing mail."
    return policy, ""


def chosen(groups) -> list[dict]:
    """The largest senders. Some that wait for a decision are always among them, and the last line collects the rest."""
    every = sorted(({**{f: g[f] for f in FIELDS}, "name": g["sender"], "sender": g["sender"], "ask": bool(g["ask"]),
                     "role": "gateway" if g["gateway"] else g["decision"]} for g in groups if g["mails"]), key=lambda g: (-g["mails"], g["name"]))
    if len(every) <= ROWS:
        return every
    kept = [g for g in every if g["ask"]][:ASKED]
    kept += [g for g in every if g not in kept][:ROWS - 1 - len(kept)]
    rest = [g for g in every if g not in kept]
    return kept + [{**{f: sum(g[f] for g in rest) for f in FIELDS}, "name": f"{len(rest)} smaller senders", "sender": "",
                    "ask": any(g["ask"] for g in rest), "role": ""}]


def _band(*points) -> str:
    """A band through points (x, upper edge, height)."""
    return "M" + "L".join(f"{x:.0f} {y:.1f}" for x, y, _ in points) + "L" + "L".join(f"{x:.0f} {y + h:.1f}" for x, y, h in reversed(points)) + "Z"


def _mark(part, mails) -> str:
    return "yes" if part >= 0.98 * mails else "no" if part < 0.02 * mails else "part"


def picture(groups, dmarc, tried="") -> dict | None:
    rows = chosen(groups)
    total = sum(r["mails"] for r in rows)
    if not total:
        return None
    policy, remark = in_force(dmarc)
    applied = tried if tried in END_OF else policy
    # Mail that passes stands above mail that fails, so that few lines cross.
    rows.sort(key=lambda r: (not r["sender"], -r["passed"] / r["mails"], -r["mails"]))
    scale, y, bands = ALL / total, TOP, []

    def thick(mails):
        return max(THIN, mails * scale) if mails else 0.0

    for r in rows:
        r["failed"] = r["mails"] - r["passed"]
        spf, late, failed = thick(r["spf"]), thick(r["passed"] - r["spf"]), thick(r["failed"])
        r.update(parts=(spf, late, failed), high=spf + late + failed)
        room = max(ROW, r["high"] + 18)
        r["y"] = y + room / 2
        y += room
        r["label"] = _shorten(r["name"], 23)
        r["marks"] = [{"x": x, "kind": _mark(r[f], r["mails"]), "y": round(r["y"] - max(18, r["high"] + 6) / 2, 1), "high": round(max(18, r["high"] + 6), 1),
                       "tip": f"{t}: {r[f]:,} of {r['mails']:,} mails"} for f, x, t in (("spf", SPF, "SPF for this domain"), ("dkim", DKIM, "DKIM of this domain"))]
        r["middle"] = round(r["y"], 1)
    passes, fails = sum(r["parts"][0] + r["parts"][1] for r in rows), sum(r["parts"][2] for r in rows)
    # Both trunks in the middle of the rows, the failing one below.
    height = max(y - TOP, passes + fails + APART)
    good = TOP + (height - passes - fails - APART) / 2 if passes and fails else TOP + (height - passes - fails) / 2
    bad = good + passes + APART if passes else good
    into_good, into_bad = good, bad
    for r in rows:
        spf, late, failed = r["parts"]
        top, tip = r["y"] - r["high"] / 2, f"{r['name']}: {r['mails']:,} mails, {r['passed']:,} pass, {r['failed']:,} fail"
        bands.append({"kind": "raw", "path": _band((START, top, r["high"]), (SPF, top, r["high"])), "tip": tip})
        if late + failed:
            bands.append({"kind": "raw", "path": _band((SPF, top + spf, late + failed), (DKIM, top + spf, late + failed)), "tip": tip})
        if spf:
            bands.append({"kind": "pass", "path": _band((SPF, top, spf), (BEND, top, spf), (JOIN, into_good, spf)), "tip": tip})
            into_good += spf
        if late:
            bands.append({"kind": "pass", "path": _band((DKIM, top + spf, late), (BEND, top + spf, late), (JOIN, into_good, late)), "tip": tip})
            into_good += late
        if failed:
            bands.append({"kind": "fail", "path": _band((DKIM, top + spf + late, failed), (BEND, top + spf + late, failed), (JOIN, into_bad, failed)), "tip": tip})
            into_bad += failed
    passed = sum(r["passed"] for r in rows)
    if passes:
        bands.append({"kind": "pass", "path": _band((JOIN - 1, good, passes), (ENDS["delivered"], good, passes)), "tip": f"{passed:,} mails pass"})
    if fails:
        bands.append({"kind": "fail", "path": _band((JOIN - 1, bad, fails), (GATE, bad, fails)), "tip": f"{total - passed:,} mails fail"})
        bands.append({"kind": "tried" if applied != policy else "fail", "path": _band((GATE, bad, fails), (ENDS[END_OF[applied]], bad, fails)),
                      "tip": f"{total - passed:,} mails fail"})
    upper = min(good if passes else bad, bad) - 14
    lower = (bad + fails if fails else good + passes) + 14
    return {"width": WIDTH, "height": round(max(TOP + height, lower + 24) + 6), "rows": rows, "bands": bands, "ends": ENDS, "start": START, "spf": SPF, "dkim": DKIM,
            "join": JOIN, "gate": {"x": GATE, "y": round(upper, 1), "high": round(lower - upper, 1)}, "policy": policy, "applied": applied, "end": END_OF[applied],
            "remark": remark, "mails": total, "passed": passed, "failed": total - passed, "good": round(good, 1), "good_low": round(good + passes, 1),
            "bad": round(bad, 1), "bad_low": round(bad + fails, 1), "top": TOP - 12}
