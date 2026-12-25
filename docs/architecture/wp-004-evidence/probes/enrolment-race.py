# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable WP-004 design probe: one-time enrolment under concurrency (COORD-20261220-PO-008).

Not product code. Shows the database primitive the design relies on (DEC-029 draft, ADR-034
draft section "Enrolment"): the first administrator is created in the same transaction that
inserts a singleton completion row, so of N concurrent completions with the same valid token
exactly one commits. A naive check-then-insert variant runs as a negative control and must be
able to create more than one administrator, otherwise the probe would not detect a race.

Usage: python3 -I enrolment-race.py <libpq DSN of a disposable database> [workers] [rounds]
Synthetic data only. Drops and recreates schema ``wp004_probe`` (a literal in every statement).
"""

from __future__ import annotations

import hashlib
import secrets
import sys
import threading

import psycopg
from psycopg import errors


def setup(dsn: str, token_hash: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS wp004_probe CASCADE")
        c.execute("CREATE SCHEMA wp004_probe")
        c.execute(
            """CREATE TABLE wp004_probe.enrolment_token (
                  token_sha256 char(64) PRIMARY KEY,
                  expires_at timestamptz NOT NULL)"""
        )
        c.execute(
            """CREATE TABLE wp004_probe.enrolment_completion (
                  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                  completed_at timestamptz NOT NULL DEFAULT clock_timestamp())"""
        )
        c.execute(
            """CREATE TABLE wp004_probe.account (
                  id bigserial PRIMARY KEY, username text NOT NULL UNIQUE,
                  is_admin boolean NOT NULL)"""
        )
        c.execute(
            "INSERT INTO wp004_probe.enrolment_token VALUES (%s, now() + interval '1 hour')",
            (token_hash,),
        )


def complete_design(dsn: str, token: str, name: str) -> str:
    """The proposed completion: token check, singleton insert and account in one transaction."""
    digest = hashlib.sha256(token.encode()).hexdigest()
    with psycopg.connect(dsn) as c:
        try:
            with c.transaction():
                c.execute("SET LOCAL lock_timeout = '5s'")
                row = c.execute(
                    "SELECT 1 FROM wp004_probe.enrolment_token WHERE token_sha256 = %s AND expires_at > now()",
                    (digest,),
                ).fetchone()
                if row is None:
                    return "invalid-token"
                c.execute("INSERT INTO wp004_probe.enrolment_completion DEFAULT VALUES")
                c.execute("DELETE FROM wp004_probe.enrolment_token")
                c.execute("INSERT INTO wp004_probe.account (username, is_admin) VALUES (%s, true)", (name,))
            return "enrolled"
        except errors.UniqueViolation:
            return "already-enrolled"


def complete_naive(dsn: str, token: str, name: str, gate: threading.Barrier) -> str:
    """Negative control: check, then insert, with no singleton row."""
    digest = hashlib.sha256(token.encode()).hexdigest()
    with psycopg.connect(dsn) as c:
        with c.transaction():
            ok = c.execute("SELECT 1 FROM wp004_probe.enrolment_token WHERE token_sha256 = %s", (digest,)).fetchone()
            admins = c.execute("SELECT count(*) FROM wp004_probe.account WHERE is_admin").fetchone()[0]
            gate.wait()  # widen the window as a slow request would
            if ok is None or admins:
                return "refused"
            c.execute("INSERT INTO wp004_probe.account (username, is_admin) VALUES (%s, true)", (name,))
        return "enrolled"


def run(dsn: str, workers: int, naive: bool) -> tuple[dict[str, int], int, int]:
    token = secrets.token_urlsafe(32)
    setup(dsn, hashlib.sha256(token.encode()).hexdigest())
    start = threading.Barrier(workers)
    gate = threading.Barrier(workers)
    results: list[str] = []
    lock = threading.Lock()

    def worker(i: int) -> None:
        start.wait()
        r = complete_naive(dsn, token, f"admin{i}", gate) if naive else complete_design(dsn, token, f"admin{i}")
        with lock:
            results.append(r)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with psycopg.connect(dsn) as c:
        admins = c.execute("SELECT count(*) FROM wp004_probe.account WHERE is_admin").fetchone()[0]
        completions = c.execute("SELECT count(*) FROM wp004_probe.enrolment_completion").fetchone()[0]
    counts: dict[str, int] = {}
    for r in results:
        counts[r] = counts.get(r, 0) + 1
    return counts, admins, completions


def main() -> int:
    dsn = sys.argv[1]
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 16
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    ok = True
    for r in range(rounds):
        counts, admins, done = run(dsn, workers, naive=False)
        good = counts.get("enrolled") == 1 and admins == 1 and done == 1
        ok &= good
        verdict = "PASS" if good else "FAIL"
        print(f"design round {r + 1}: {sorted(counts.items())} admins={admins} completions={done} {verdict}")
    counts, admins, _ = run(dsn, workers, naive=True)
    detected = admins > 1
    ok &= detected
    verdict = "PASS (race reproduced)" if detected else "FAIL (control did not race)"
    print(f"naive control: {sorted(counts.items())} admins={admins} {verdict}")
    # Replay after completion: the token row is gone, so a late request is refused.
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("TRUNCATE wp004_probe.account, wp004_probe.enrolment_completion, wp004_probe.enrolment_token")
    token = secrets.token_urlsafe(32)
    setup(dsn, hashlib.sha256(token.encode()).hexdigest())
    first = complete_design(dsn, token, "first")
    replay = complete_design(dsn, token, "replay")
    wrong = complete_design(dsn, secrets.token_urlsafe(32), "wrong")
    seq = first == "enrolled" and replay == "invalid-token" and wrong == "invalid-token"
    ok &= seq
    print(f"sequential: first={first} replay={replay} wrong={wrong} {'PASS' if seq else 'FAIL'}")
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA wp004_probe CASCADE")
    print("enrolment race probe:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
