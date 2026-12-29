"""Child process that opens untrusted mail and report files. Started by parser.py.

It gets one message per request on stdin and answers with JSON on stdout. It has no access
to credentials (empty environment, no arguments) and runs under memory limits.
"""

import email
import email.policy
import json
import os
import re
import resource
import struct
import sys
from datetime import UTC, datetime
from email.utils import parseaddr

MEMORY = 1024 * 1024 * 1024
MAX_REPORTS = 20
MAX_RECORDS = 50_000
MAX_POLICIES = 50
MAX_FAILURES = 100


def limit():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def sent_by(message):
    """The domain in the From line of the mail that carries the report, '' if that is unclear."""
    lines = message.get_all("From") or []
    address = parseaddr(str(lines[0]))[1] if len(lines) == 1 else ""
    return address.rpartition("@")[2].strip().rstrip(".").lower()[:253]


def candidates(message):
    for part in message.walk():
        if part.is_multipart():
            continue
        data = part.get_payload(decode=True) or b""
        name = (part.get_filename() or "").lower()
        if data[:2] == b"\x1f\x8b" or data[:4] == b"PK\x03\x04":
            yield data
        elif name.endswith((".xml", ".json")) or part.get_content_type() in ("text/xml", "application/xml", "application/tlsrpt+json"):
            yield data


def auth_note(message):
    """What the topmost Authentication-Results header says about DMARC. Shown, never trusted."""
    header = message.get("Authentication-Results")
    if not header:
        return "none"
    found = re.search(r"\bdmarc=([a-z]+)", str(header))
    return found[1] if found else "no-dmarc"


def parse(raw):
    from parsedmarc import ParserError, extract_report, parse_aggregate_report_xml
    from parsedmarc.config import ParserConfig

    config = ParserConfig(offline=True, always_use_local_files=True, normalize_timespan_threshold_hours=1e6)
    message = email.message_from_bytes(raw, policy=email.policy.compat32)
    reports, tls, errors = [], [], []
    for data in candidates(message):
        if len(reports) + len(tls) + len(errors) >= MAX_REPORTS:
            break
        try:
            text = data.decode("utf-8-sig") if data.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] == b"{" else extract_report(data)
            if text.lstrip("\ufeff \r\n\t")[:1] == "{":
                tls += tls_reports(text.lstrip("\ufeff"))
                continue
            if "<feedback" not in text:
                continue  # an ordinary attachment
            reports.append(slim(parse_aggregate_report_xml(text, config=config)))
        except (ParserError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            text = str(e)
            errors.append("The report has no data rows" if text == "Missing field: 'record'" else text[:300])
    auth, address = auth_note(message), sent_by(message)
    return {"reports": [{**r, "sent_by": address, "auth": auth} for r in reports], "tls": [{**r, "sent_by": address, "auth": auth} for r in tls],
            "errors": errors, "auth": auth}


def tls_reports(text):
    """A TLS report (RFC 8460), one entry for each policy in it. Other JSON files give nothing."""
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("policies"), list) or "date-range" not in data:
        return []
    if len(data["policies"]) > MAX_POLICIES:
        raise ValueError("The TLS report has too many policies")
    begin, end = (int(datetime.fromisoformat(str(data["date-range"][k])).replace(tzinfo=UTC).timestamp()) for k in ("start-datetime", "end-datetime"))
    if begin < 0 or end < begin:
        raise ValueError("The TLS report has an impossible date")
    found = []
    for entry in data["policies"]:
        rule, total = entry["policy"], entry.get("summary") or {}
        lines = rule.get("policy-string") or []
        mode = re.search(r"mode\s*:\s*(enforce|testing|none)\b", "\n".join(map(str, lines)) if isinstance(lines, list) else str(lines), re.I)
        failures = {}
        for f in (entry.get("failure-details") or [])[:MAX_RECORDS]:
            kind = str(f.get("result-type") or "").lower()
            key = (kind if re.fullmatch(r"[a-z0-9-]{1,60}", kind) else "other", str(f.get("receiving-mx-hostname") or "").strip().rstrip(".").lower()[:253])
            failures[key] = failures.get(key, 0) + amount(f.get("failed-session-count", 1))
        kind = str(rule.get("policy-type") or "")
        found.append({
            "org": str(data.get("organization-name") or "unknown")[:200], "report_id": str(data["report-id"])[:500], "begin": begin, "end": end,
            "policy_domain": str(rule["policy-domain"]).strip().rstrip(".").lower(), "type": kind if kind in ("sts", "tlsa") else "none",
            "mode": mode[1].lower() if mode else "", "ok": amount(total.get("total-successful-session-count", 0)),
            "failed": amount(total.get("total-failure-session-count", 0)),
            "failures": sorted(([*k, n] for k, n in failures.items()), key=lambda f: -f[2])[:MAX_FAILURES],
        })
    return found


def amount(value):
    count = int(value or 0)
    if not 0 <= count < 2**53:
        raise ValueError("The report has an impossible message count")
    return count


def recipient(value):
    """The domain the mail went to. Only a few receivers, such as Microsoft, name it."""
    return str(value).rpartition("@")[2].strip().rstrip(".").lower()[:253] if value else None


def override(reasons):
    """Why the receiver did not follow the policy. 'arc' means that it accepted a valid ARC seal."""
    reasons = [(str(r.get("type") or ""), str(r.get("comment") or "")) for r in reasons or []]
    if any(re.search(r"\barc=pass\b", comment, re.I) for _, comment in reasons):
        return "arc"
    return next((kind for kind, _ in reasons if re.fullmatch(r"[a-z_]{1,40}", kind)), None)


def slim(report):
    from parsedmarc.utils import human_timestamp_to_unix_timestamp as unix

    meta, policy = report["report_metadata"], report["policy_published"]
    if len(report["records"]) > MAX_RECORDS:
        raise ValueError("The report has too many rows")
    rows = []
    for r in report["records"]:
        count = int(r["count"])
        if not 0 <= count < 2**53:
            raise ValueError("The report has an impossible message count")
        rows.append({
            "ip": str(r["source"]["ip_address"]), "count": count,
            "disposition": r["policy_evaluated"].get("disposition"),
            "dkim_aligned": bool(r["alignment"]["dkim"]), "spf_aligned": bool(r["alignment"]["spf"]),
            "header_from": r["identifiers"].get("header_from"),
            "envelope_to": recipient(r["identifiers"].get("envelope_to")),
            "override": override(r["policy_evaluated"].get("policy_override_reasons")),
            "dkim": [{k: d.get(k) for k in ("domain", "selector", "result")} for d in r["auth_results"]["dkim"]],
            "spf": [{k: d.get(k) for k in ("domain", "scope", "result")} for d in r["auth_results"]["spf"]],
        })
    return {
        "org": str(meta["org_name"])[:200], "report_id": str(meta["report_id"])[:500],
        "begin": int(unix(meta["begin_date"])), "end": int(unix(meta["end_date"])),
        "policy_domain": str(policy["domain"]).strip().rstrip(".").lower(),
        "policy": {k: policy.get(k) for k in ("p", "sp", "np", "adkim", "aspf", "pct", "testing")},
        "records": rows,
    }


def main():
    source = sys.stdin.buffer
    answers = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # anything a library prints must not mix with the answers
    import parsedmarc  # noqa: F401  loaded before the limits apply

    limit()
    while len(head := source.read(4)) == 4:
        raw = source.read(struct.unpack(">I", head)[0])
        try:
            answer = parse(raw)
        except MemoryError:
            raise
        except Exception as e:  # hostile input must not end the import of other mail
            answer = {"reports": [], "tls": [], "errors": [f"{type(e).__name__}: {e}"[:300]], "auth": "none"}
        body = json.dumps(answer).encode()
        answers.write(struct.pack(">I", len(body)) + body)
        answers.flush()


if __name__ == "__main__":
    main()
