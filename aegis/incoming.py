"""Encryption of mail that others send to a domain: what their TLS reports say, and the steps towards MTA-STS or DANE."""

import json
import time

from .dnsclient import registrable
from .store import TRUSTED, now

DAY = 86400
MONTH = 30 * DAY
TEST = 14 * DAY  # how long the test mode should show no failure
TLS_TRUSTED = TRUSTED.replace("reports o", "tls_reports o")
MICROSOFT = (".mail.protection.outlook.com", ".mx.microsoft")

# Result types of RFC 8460 -> (short, what to do)
FAILURES = {
    "starttls-not-supported": ("The mail server offered no encryption", "Switch on STARTTLS on this server. If it is on, something between the servers removes it."),
    "certificate-host-mismatch": ("The certificate is for another name", "Install a certificate that contains the name of the mail server in the MX record."),
    "certificate-expired": ("The certificate has expired", "Renew the certificate of this mail server and check why the renewal did not run."),
    "certificate-not-trusted": ("The certificate is not from a public authority", "Install a certificate from a public authority, together with its intermediate certificates."),
    "validation-failure": ("The connection could not be verified", "Check the certificate and the MTA-STS policy or TLSA record of this mail server."),
    "tlsa-invalid": ("No TLSA record matches the certificate", "Publish the TLSA record of the certificate that is in use. Publish the next one before each change of the key."),
    "dnssec-invalid": ("The DNSSEC signatures were not valid", "Look at DNSSEC on the DNS page, and at the zone of the mail server."),
    "dane-required": ("The sender demands DANE, but there is no usable TLSA record", "Nothing to do unless you want to offer DANE. The sender chose this rule."),
    "sts-policy-fetch-error": ("The MTA-STS policy could not be fetched", "Check that the policy file can be reached from the internet at all times."),
    "sts-policy-invalid": ("The MTA-STS policy is not valid", "Correct the policy file."),
    "sts-webpki-invalid": ("The web server with the MTA-STS policy has no valid certificate", "Install a valid certificate for the name mta-sts of this domain."),
}
OTHER = ("Another failure", "Look at the log of this mail server for the time of the report.")


def summary(db, domain, since=None) -> dict:
    """What the TLS reports of the last 30 days say. Forged reports are possible, so trusted ones are counted apart."""
    since = since or now() - MONTH
    rows = db.execute(f"SELECT r.*, {TLS_TRUSTED} AS trusted FROM tls_reports r WHERE domain=? AND end>=? ORDER BY end DESC", (domain, since)).fetchall()
    senders, failures = {}, {}
    result = {"reports": len(rows), "ok": 0, "failed": 0, "trusted": sum(r["trusted"] for r in rows), "latest": rows[0]["end"] if rows else 0}
    for r in rows:
        s = senders.setdefault(r["org"], {"org": r["org"], "ok": 0, "failed": 0, "trusted": True})
        s["trusted"] = s["trusted"] and bool(r["trusted"])
        s["ok"], s["failed"] = s["ok"] + r["ok"], s["failed"] + r["failed"]
        result["ok"], result["failed"] = result["ok"] + r["ok"], result["failed"] + r["failed"]
        for kind, host, count in json.loads(r["failures"]):
            f = failures.setdefault((kind, host, r["policy_domain"]), {"kind": kind, "host": host, "name": r["policy_domain"], "count": 0, "last": 0, "orgs": set(),
                                                                      "trusted": False})
            f["count"], f["last"], f["trusted"] = f["count"] + count, max(f["last"], r["end"]), f["trusted"] or bool(r["trusted"])
            f["orgs"].add(r["org"])
    for f in failures.values():
        f["short"], f["fix"] = FAILURES.get(f["kind"], OTHER)
        f["orgs"] = sorted(f["orgs"])
    return {**result, "senders": sorted(senders.values(), key=lambda s: -s["ok"] - s["failed"]), "failures": sorted(failures.values(), key=lambda f: -f["count"])}


def recent(db, domain) -> dict | None:
    """The last 14 days in trusted reports, as a basis for findings."""
    rows = db.execute(f"SELECT * FROM tls_reports r WHERE domain=? AND end>=? AND end<=? AND {TLS_TRUSTED}", (domain, now() - TEST, now() + DAY)).fetchall()
    if not rows:
        return None
    kinds = {}
    for r in rows:
        for kind, host, count in json.loads(r["failures"]):
            kinds[kind, host] = kinds.get((kind, host), 0) + count
    kind, host = max(kinds, key=kinds.get) if kinds else ("", "")
    return {"ok": sum(r["ok"] for r in rows), "failed": sum(r["failed"] for r in rows), "kind": kind, "host": host,
            # Senders refuse to deliver only when they must verify the connection.
            "lost": any(r["failed"] and (r["type"] == "tlsa" or r["type"] == "sts" and r["mode"] == "enforce") for r in rows)}


def tested(db, domain) -> dict:
    """Whether trusted reports have seen the test mode of MTA-STS for long enough and without a failure."""
    rows = db.execute(f"SELECT begin, end, ok, failed FROM tls_reports r WHERE policy_domain=? AND type='sts' AND mode!='enforce' AND end>=? AND {TLS_TRUSTED}",
                      (domain, now() - 60 * DAY)).fetchall()
    late = [r for r in rows if r["end"] >= now() - TEST]
    days = (now() - min(r["begin"] for r in rows)) // DAY if rows else 0
    failed = sum(r["failed"] for r in late)
    return {"days": days, "ok": sum(r["ok"] for r in late), "failed": failed, "ready": days >= TEST // DAY and not failed and any(r["ok"] for r in late)}


def policy(hosts, mode, age) -> str:
    """The text of the MTA-STS policy file."""
    return "\n".join(["version: STSv1", f"mode: {mode}", *(f"mx: {h}" for h in dict.fromkeys(hosts)), f"max_age: {age}"]) + "\n"


def plan(db, name, facts, address, read=()) -> dict | None:
    """What is in place, and everything the page needs to show the next step. None while the mail servers are unknown."""
    seen = facts.get("incoming")
    if seen is None:
        return None
    hosts = seen["hosts"]
    if not hosts:
        return {"hosts": []}
    states = [h["state"] for h in seen["dane"]]
    dane = "on" if states and all(s == "ok" for s in states) else "partly" if "ok" in states else "off"
    mode, targets = facts.get("mta-sts"), facts.get("tls-rpt") or []
    own = registrable(name)
    test = tested(db, name)
    ours = {a.lower() for a in read}
    step = ("reports" if not targets else "mta-sts" if not mode and dane != "on" else "enforce" if mode == "testing" and test["ready"] else
            "wait" if mode == "testing" else "off" if mode == "none" else "done")
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime(now()))
    joined = ",".join([*targets, f"mailto:{address}"]) if address else ""
    return {"hosts": hosts, "signed": seen["signed"], "dane": dane, "servers": seen["dane"], "mode": mode, "targets": targets, "test": test, "step": step,
            "read": not targets or any(t.lower().removeprefix("mailto:") in ours for t in targets),
            "microsoft": all(h.endswith(MICROSOFT) for h in hosts), "own": [h for h in hosts if registrable(h) == own],
            "reports_record": f'_smtp._tls.{name}. TXT "v=TLSRPTv1; rua=mailto:{address or "tls-reports@" + name}"',
            "joined": f'_smtp._tls.{name}. TXT "v=TLSRPTv1; rua={joined}"' if joined else "",
            "testing": policy(hosts, "testing", DAY), "enforce": policy(hosts, "enforce", 14 * DAY), "sts_record": f'_mta-sts.{name}. TXT "v=STSv1; id={stamp}"'}


def short(facts) -> tuple[str, str]:
    """(tag, words) for the overviews."""
    seen = facts.get("incoming")
    if seen is None:
        return "info", "Not known yet"
    if not seen["hosts"]:
        return "info", "Receives no mail"
    if facts.get("mta-sts") == "enforce" or seen["dane"] and all(h["state"] == "ok" for h in seen["dane"]):
        return "good", "Encryption is enforced"
    if facts.get("mta-sts") == "testing":
        return "info", "Encryption in test mode"
    return "info", "Encryption is not enforced, optional"
