"""The state of each domain in a few plain words, for the weekly mail and the management overview."""

import json

from . import incoming, senders
from .store import now

DAY = 86400
STALE = 3 * 3600
ORDER = "CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, since DESC, domain, key"
# What the policy means for forged mail: (tag, words)
PROTECTION = {"reject": ("good", "Forged mail is refused"), "quarantine": ("good", "Forged mail goes to spam"),
              "none": ("warn", "Forged mail is only reported, not stopped"), "": ("bad", "Forged mail is not stopped and not reported")}
# Findings that make this untrue, the worst first
HOLES = (("spf-all", "bad", "Forged mail can pass, because SPF allows too many servers"), ("spf-wide", "bad", "Forged mail can pass, because SPF allows too many servers"),
         ("dmarc-multiple", "bad", "The DMARC record does not work"), ("dmarc-invalid", "bad", "The DMARC record does not work"),
         ("dmarc-testing", "warn", "The policy is only in test mode"), ("dmarc-pct", "warn", "The policy covers only a part of forged mail"),
         ("dmarc-subdomains", "warn", "Forged mail is stopped, but not from subdomains"))


def state(row) -> dict:
    """The stored result of the last check. Old results count as unknown, never as good."""
    result = json.loads(row["result"] or "null") or {"areas": {}, "facts": {}, "internal": False}
    if row["checked_at"] and row["checked_at"] < now() - STALE:
        for area in result["areas"].values():
            if area["state"] == "ok":
                area.update(state="unknown", text="Not checked recently")
    return {**result, "checked_at": row["checked_at"]}


def collect(db, names=None) -> list[dict]:
    """One entry for each of these domains, or for all. The numbers are those of the domain page."""
    back, result = senders.returned(db), []
    for d in db.execute("SELECT * FROM domains ORDER BY name").fetchall():
        name = d["name"]
        if names is not None and name not in names:
            continue
        row = db.execute("SELECT * FROM domain_state WHERE domain=?", (name,)).fetchone()
        current = state(row) if row else None
        checked = bool(current and current["checked_at"])
        found = senders.groups(db, name, current["facts"].get("in_spf", ()) if current else ())
        again = back.get(name, (0, 0))
        facts = current["facts"] if current else {}
        step = senders.advice(db, name, current, found, d["use"]) if checked else None
        policy = facts.get("dmarc", {}).get("policy", "")
        s = {"name": name, "use": d["use"], "checked": checked, "internal": bool(current and current["internal"]), "areas": current["areas"] if current else {},
             "facts": facts, "policy": policy, "ask": sum(g["ask"] for g in found), "step": step,
             "mails": sum(g["mails"] for g in found) - again[0], "passed": sum(g["passed"] for g in found) - again[1],
             "latest": db.execute("SELECT max(end) FROM reports WHERE domain=?", (name,)).fetchone()[0],
             "findings": [dict(f) for f in db.execute(f"SELECT * FROM findings WHERE domain=? ORDER BY {ORDER}", (name,))]}
        s["serious"] = [f for f in s["findings"] if f["severity"] != "medium"]
        s["protection"] = protection(s)
        s["incoming"] = incoming.short(facts)
        roles = [g["decision"] or ("open" if g["ask"] else "own" if g["passed"] else "") for g in found if not g["gateway"]]
        s["roles"] = {key: roles.count(key) for key in ("own", "forwarder", "foreign", "open")}
        s["next"], s["next_text"] = next_step(s)
        s["needs"] = bool(s["next"] == "act" or s["serious"] or s["ask"])
        result.append(s)
    return result


def protection(s) -> tuple[str, str]:
    """(tag, words): what happens to forged mail today. Never better than what AEGIS could check."""
    policy = s["facts"].get("dmarc", {}).get("policy", "")
    unknown = s["areas"].get("forgery", {}).get("state") == "unknown" and not policy
    if not s["checked"] or s["internal"] or unknown:
        return "info", "Not known yet"
    keys = {f["key"] for f in s["findings"]}
    return next((h[1:] for h in HOLES if h[0] in keys), PROTECTION.get(policy, PROTECTION[""]))


def next_step(s) -> tuple[str, str]:
    """(act, wait, done or none; one sentence) about the DMARC policy."""
    step, keys = s["step"], {f["key"] for f in s["findings"]}
    if not s["checked"]:
        return "none", "AEGIS has not checked this domain yet."
    if s["internal"]:
        return "none", "AEGIS sees only an internal version of this domain. Enter public DNS servers under Settings."
    if "dmarc-missing" in keys:
        return "act", "Publish a DMARC record. AEGIS shows it on the page of the domain."
    if keys & {"dmarc-multiple", "dmarc-invalid"}:
        return "act", "Correct the DMARC record."
    if not step:
        return "none", "The policy could not be judged."
    if step["state"] == "inherited":
        return "none", f"It follows the policy of {step['from']}, which is {step['policy'] or 'missing'}."
    if step["state"] == "done":
        return "done", f"The goal is reached, the policy is {step['policy']}."
    if step["state"] == "choose":
        return "act", "Say what the domain is used for. AEGIS then knows whether reject is the right goal."
    if step["state"] == "ready":
        return "act", "Ready: the test mode can end." if step["policy"] == step["target"] else \
            f"Ready: the policy can change from {step['policy']} to {step['target']}."
    todo = [*(["Choose the reporters you trust."] if step["untrusted"] else []),
            *([f"Decide about {step['ask']} {'sender' if step['ask'] == 1 else 'senders'}."] if step["ask"] else []), *step["todo"]]
    more = f" {len(todo) - 1} more {'point is' if len(todo) == 2 else 'points are'} open." if len(todo) > 1 else ""
    return "wait", f"Not ready for {step['target']} yet. {todo[0]}{more}" if todo else f"Not ready for {step['target']} yet."


def changes(db, name, since) -> list[dict]:
    """DNS changes since then, latest first."""
    return [{**dict(c), "outcome": json.loads(c["outcome"] or "null")} for c in
            db.execute("SELECT * FROM dns_changes WHERE domain=? AND at>=? ORDER BY at DESC, id DESC", (name, since))]
