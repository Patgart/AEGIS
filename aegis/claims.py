"""Users add domains themselves and prove that they control them."""

import json
import logging
import secrets

from . import checks, sync
from .store import now

log = logging.getLogger("aegis.claims")

MAX_OPEN = 50
RETRY = 600
GIVE_UP = 14 * 86400


def label(domain):
    return f"_aegis.{domain}"


def value(code):
    return f"aegis-verify={code}"


def allowed(db, user) -> set | None:
    """Domains this person may see; None means all."""
    if user["role"] == "admin":
        return None
    return {r[0] for r in db.execute("SELECT c.domain FROM claims c JOIN domains d ON d.name=c.domain "
                                     "WHERE c.user_id=? AND c.proven_at IS NOT NULL", (user["id"],))}


def start(store, user_id, domain) -> None:
    """Remember the wish. The code belongs to this person and this domain only."""
    with store.db() as db:
        if db.execute("SELECT 1 FROM claims WHERE user_id=? AND domain=?", (user_id, domain)).fetchone():
            return
        if db.execute("SELECT count(*) FROM claims WHERE user_id=? AND proven_at IS NULL", (user_id,)).fetchone()[0] >= MAX_OPEN:
            raise ValueError("Too many domains are waiting for proof. Finish or remove some first.")
        db.execute("INSERT INTO claims (user_id, domain, code, created_at) VALUES (?,?,?,?)",
                   (user_id, domain, secrets.token_hex(16), now()))


def grant(store, user_id, domain, how) -> bool:
    """Give access. The domain is monitored, and its reports are read, only from now on."""
    with store.db() as db:
        changed = db.execute("UPDATE claims SET proven_at=?, how=?, preview=NULL WHERE user_id=? AND domain=? AND proven_at IS NULL",
                             (now(), how, user_id, domain)).rowcount
        known = db.execute("SELECT 1 FROM domains WHERE name=?", (domain,)).fetchone()
    if changed and not known:
        sync.add_domain(store, domain)
    return bool(changed)


def look(store, dns, user_id, domain) -> str:
    """Search the TXT record. Returns proven, missing or unknown."""
    with store.db() as db:
        row = db.execute("SELECT * FROM claims WHERE user_id=? AND domain=?", (user_id, domain)).fetchone()
        if row is None:
            return "missing"
        db.execute("UPDATE claims SET looked_at=? WHERE user_id=? AND domain=?", (now(), user_id, domain))
    if row["proven_at"]:
        return "proven"
    answer = dns.get(label(domain), "TXT")
    if value(row["code"]) in (v.strip() for v in answer.values):
        grant(store, user_id, domain, "dns")
        return "proven"
    return "missing" if answer.known else "unknown"


def work(store, make_dns) -> bool:
    """Background part: first look at public DNS, then search for the proof. Returns whether a domain was proven."""
    proven = False
    with store.db() as db:
        rows = db.execute("SELECT user_id, domain, preview FROM claims WHERE proven_at IS NULL AND created_at>? "
                          "AND (preview IS NULL OR coalesce(looked_at,0)<?)", (now() - GIVE_UP, now() - RETRY)).fetchall()
    for row in rows:
        try:
            dns = make_dns()
            if row["preview"] is None:
                result = checks.examine(dns, row["domain"], checks.Reports(), now=now())
                with store.db() as db:
                    db.execute("UPDATE claims SET preview=? WHERE user_id=? AND domain=? AND proven_at IS NULL", (json.dumps(
                        {"findings": result.findings, "internal": result.internal}), row["user_id"], row["domain"]))
            proven |= look(store, dns, row["user_id"], row["domain"]) == "proven"
        except Exception:
            log.exception("Looking at a new domain failed unexpectedly")
            with store.db() as db:  # do not try again at once
                db.execute("UPDATE claims SET preview=coalesce(preview,'{}'), looked_at=? WHERE user_id=? AND domain=?",
                           (now(), row["user_id"], row["domain"]))
    return proven
