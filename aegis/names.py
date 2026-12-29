"""More names below a domain: from a zone export that somebody pastes, and from the public logs of certificates."""

import json
import logging
import re

import dns.exception
import dns.rdatatype
import dns.zone

from .dnsclient import is_name, within
from .store import now
from .web_fetch import FetchError, fetch

log = logging.getLogger("aegis.names")

# The kinds of records that can lead to somebody else, the most dangerous first.
KINDS = ("CNAME", "NS", "MX", "A", "AAAA")
MAX_EXTRA = 500  # typed or pasted for one domain
SOURCE = "https://crt.sh/?q=%25.{}&output=json&deduplicate=Y"
VALID = "&exclude=expired"  # a much smaller question, for when the service cannot answer the whole one
WEEK = 7 * 86400
AGAIN = 6 * 3600  # the service is often busy


def from_zone(text, domain) -> list[str]:
    """The names in a zone export, those that lead elsewhere first. Raises ValueError if it holds none."""
    found = {}

    def add(name, kind):
        name = name.lower().rstrip(".")
        if kind in KINDS and name != domain and within(name, domain) and is_name(name):
            found[name] = min(found.get(name, 9), KINDS.index(kind))

    try:
        zone = dns.zone.from_text(text, origin=domain + ".", relativize=False, check_origin=False)
        for name, node in zone.items():
            for data in node:
                add(name.to_text(), dns.rdatatype.to_text(data.rdtype))
    except (dns.exception.DNSException, ValueError, KeyError, IndexError):  # a list or a table of another tool
        found.clear()
        for line in text.splitlines():
            words = [w.strip('"\'') for w in re.split(r"[\s,;]+", line.strip()) if w.strip('"\'')]
            kind = next((w.upper() for w in words[1:5] if w.upper() in KINDS), "")
            if kind:
                name = domain if words[0] == "@" else words[0]
                add(name if within(name.lower().rstrip("."), domain) or name.endswith(".") else f"{name}.{domain}", kind)
    if not found:
        raise ValueError(f"No name below {domain} was found. Paste the zone as your DNS provider exports it, with one record per line.")
    return sorted(found, key=lambda n: (found[n], n))


def on(store) -> bool:
    return store.setting("certificate_logs") == "on"


def look(store, dns_client) -> bool:
    """Ask the certificate logs about one domain that is due. Returns whether there was one."""
    if not on(store):
        return False
    with store.db() as db:
        row = db.execute("SELECT d.name FROM domains d LEFT JOIN log_looks l ON l.domain=d.name WHERE coalesce(l.due,0)<=? ORDER BY coalesce(l.due,0) LIMIT 1",
                         (now(),)).fetchone()
    if row is None:
        return False
    domain, found, error = row["name"], None, ""
    try:
        try:
            found = _ask(dns_client, domain)
        except FetchError:
            found = _ask(dns_client, domain, VALID)
    except (FetchError, ValueError, TypeError, AttributeError, RecursionError) as e:
        error = (str(e) if isinstance(e, FetchError) else "the answer is not readable")[:200]
    with store.db() as db:
        if db.execute("SELECT 1 FROM domains WHERE name=?", (domain,)).fetchone():
            db.execute("INSERT INTO log_looks (domain, due, at, error) VALUES (?,?,?,?) ON CONFLICT DO UPDATE SET due=excluded.due, error=excluded.error, "
                       "at=coalesce(excluded.at, at)", (domain, now() + (AGAIN if error else WEEK), None if error else now(), error))
            if found is not None:
                db.execute("DELETE FROM log_names WHERE domain=?", (domain,))
                db.executemany("INSERT INTO log_names VALUES (?,?)", [(domain, n) for n in found])
                db.execute("UPDATE domain_state SET due=0 WHERE domain=?", (domain,))
    return True


def _ask(dns_client, domain, more="") -> list[str]:
    status, body = fetch(dns_client, SOURCE.format(domain) + more, 30_000_000, "application/json", timeout=45)
    if status != 200:
        raise FetchError(f"HTTP {status}")
    return read(body, domain)


def read(body, domain) -> list[str]:
    """The names in the answer, those of the latest certificates first."""
    found = {}
    for entry in json.loads(body):
        for name in f"{entry.get('name_value') or ''}\n{entry.get('common_name') or ''}".lower().split("\n"):
            name = name.strip().rstrip(".").removeprefix("*.")
            if name != domain and within(name, domain) and is_name(name):
                found[name] = max(found.get(name, ""), str(entry.get("not_after") or ""))
    return sorted(sorted(found), key=found.get, reverse=True)[:MAX_EXTRA]
