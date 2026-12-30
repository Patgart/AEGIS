"""A mail once a week about the state of the domains. About AEGIS itself it says only that a newer version exists."""

import json
from datetime import UTC, datetime, timedelta

from . import __version__, claims, news, status
from .store import now

DAY = 86400
WEEK = 7 * DAY
HOUR = 6  # UTC
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
OUTCOME = {"harm": "since then, fewer mails pass DMARC", "ok": "no harm seen in the 14 days after it", "no-data": "too few reports to judge it"}


def settings(store) -> dict:
    return {"on": True, "day": 0, **json.loads(store.setting("weekly", "{}"))}


def last_date(day, at) -> int:
    """The latest moment at which the mail was due."""
    today = datetime.fromtimestamp(at, UTC).replace(hour=HOUR, minute=0, second=0, microsecond=0)
    due = today - timedelta(days=(today.weekday() - day) % 7)
    return int((due if due.timestamp() <= at else due - timedelta(days=7)).timestamp())


def recipients(store, config) -> dict:
    """address -> None for all domains, or the set of domains this person may see"""
    found = {}
    with store.db() as db:
        for user in db.execute("SELECT * FROM users WHERE weekly=1 AND email!=''").fetchall():
            mine = claims.allowed(db, user)
            before = found.get(user["email"], set())
            found[user["email"]] = None if mine is None or before is None else mine | before
    return {**found, config["recipient"]: None} if settings(store)["on"] else found


def _share(part, whole) -> str:
    return f"{100 * part / whole:.1f} %"


def _about(s, changed) -> list[str]:
    lines = [s["name"], f"  Policy: {s['policy'] or 'none published'}. {s['next_text']}"]
    if s["mails"]:
        lines.append(f"  Mail: {_share(s['passed'], s['mails'])} of {s['mails']:,} mails in the last 30 days pass DMARC, {s['mails'] - s['passed']:,} fail.")
    else:
        lines.append("  Mail: no reports in the last 30 days.")
    if s["ask"] and not (s["step"] or {}).get("ask"):
        lines.append(f"  Senders: {s['ask']} {'needs' if s['ask'] == 1 else 'need'} your decision.")
    medium = len(s["findings"]) - len(s["serious"])
    lines += [f"  {f['severity'].capitalize()}: {f['title']}" for f in s["serious"][:5]]
    if len(s["serious"]) > 5:
        lines.append(f"  {len(s['serious']) - 5} more critical or high problems.")
    if medium:
        lines.append(f"  {medium} medium {'point' if medium == 1 else 'points'} to improve.")
    if known := len(s["acknowledged"]):
        lines.append(f"  {known} acknowledged {'issue is' if known == 1 else 'issues are'} left out.")
    for c in changed:
        day, outcome = f"{datetime.fromtimestamp(c['at'], UTC):%Y-%m-%d}", (c["outcome"] or {}).get("state")
        lines.append(f"  DNS change on {day}: {c['kind']} of {c['name']}" + (f", {OUTCOME[outcome]}" if outcome in OUTCOME else ""))
    return [*lines, ""]


def compose(db, names, url, newer="") -> tuple[str, str] | None:
    """(subject, text), or nothing for somebody without domains."""
    found, at = status.collect(db, names), now()
    if not found:
        return None
    news = {}
    for s in found:
        # Changes of this week, and older ones whose 14 days of comparison ended this week.
        news[s["name"]] = [c for c in status.changes(db, s["name"], at - 3 * WEEK)
                           if c["at"] >= at - WEEK or c["at"] < at - 2 * WEEK and (c["outcome"] or {}).get("state") in OUTCOME]
    act = [s for s in found if s["needs"]]
    calm = [s for s in found if s not in act]
    serious, ready = sum(len(s["serious"]) for s in found), sum((s["step"] or {}).get("state") == "ready" for s in found)
    facts = [f"{serious} serious {'problem' if serious == 1 else 'problems'}"] if serious else []
    facts += [f"{ready} {'domain' if ready == 1 else 'domains'} ready for the next policy"] if ready else []
    subject = "AEGIS weekly status: " + (", ".join(facts) or (f"{len(act)} of {len(found)} domains need you" if act else "nothing to do"))
    lines = []
    for title, group in (("NEEDS YOU", act), ("NOTHING TO DO NOW", calm)):
        if group:
            lines += [title, "", *(line for s in group for line in _about(s, news[s["name"]]))]
    if newer and names is None:  # only administrators can update
        lines += [f"A newer version of AEGIS is available: {newer}. This one is {__version__}. The README describes the update.", ""]
    lines.append(f"Details: {url}" if url else "Open AEGIS for details.")
    return subject, "\n".join(lines) + "\n"


def run(store, config, send) -> None:
    """Send what is due. Raises the error of the last address that failed; the others still get their mail."""
    due, sent, problem = last_date(settings(store)["day"], now()), json.loads(store.setting("weekly_sent", "{}")), None
    people, newer = recipients(store, config), news.newer(store)
    # Somebody new gets the first mail on the next regular day.
    known = {address: sent.get(address, now()) for address in people}
    for address, names in people.items():
        if known[address] >= due:
            continue
        with store.db() as db:
            message = compose(db, names, config.get("url", ""), newer)
        try:
            if message:
                send(config, address, *message)
            known[address] = now()
        except Exception as e:
            problem = e
    if known != sent:
        store.set_setting("weekly_sent", json.dumps(known))
    if problem:
        raise problem
