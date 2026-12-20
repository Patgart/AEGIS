# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable WP-004 design probe for F-045 (COORD-20261220-PO-009): admission before
credential verification, shared by every worker.

Not product code. Exercises the revised ADR-034 D6 rules on PostgreSQL:

- Admission: before any password, TOTP or recovery-code check, one statement reserves an
  attempt slot per key (account digest; client address) for the current window:
  ``INSERT ... ON CONFLICT DO UPDATE SET attempts = attempts + 1 WHERE attempts < limit
  RETURNING attempts``. No row returned means refused. The row lock is held only for that
  statement, never while hashing. So at most ``limit`` verifications can start per key and
  window, however many workers and requests run at once.
- MFA attempts of one password-verified context: ``UPDATE ... SET mfa_attempts =
  mfa_attempts + 1 WHERE id = ... AND mfa_attempts < 5 AND expires_at > now() RETURNING``.
- Reset: only a completed sign-in (password and second factor) deletes the account row.
- Retention: rows of windows older than two windows are deleted; new address keys beyond a
  per-window cap share one overflow key, so state stays bounded under address spraying.

Parts: concurrent account admission from separate processes (8 processes x 8 threads, slow
verification); address admission across many accounts; MFA context attempts; a naive control
(count failures, verify, then record) that must exceed the limit; reset; retention and the
address cap.

Usage: python3 -I throttle-admission.py <libpq DSN of a disposable database>
Synthetic data only. Drops and recreates schema ``wp004_probe`` (a literal in every statement).
"""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import sys
import threading
import time

import psycopg

ACCOUNT_LIMIT = 10
ADDRESS_LIMIT = 30
MFA_LIMIT = 5
ADDRESS_CAP = 1000
VERIFY_S = 0.05  # stands in for the password hash


def key(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def reset(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS wp004_probe CASCADE")
        c.execute("CREATE SCHEMA wp004_probe")
        c.execute(
            """CREATE TABLE wp004_probe.login_counter (
                 kind text NOT NULL CHECK (kind IN ('account', 'address', 'address-overflow')),
                 key_digest char(64) NOT NULL,
                 window_start timestamptz NOT NULL,
                 attempts integer NOT NULL CHECK (attempts > 0),
                 PRIMARY KEY (kind, key_digest, window_start))"""
        )
        c.execute(
            """CREATE TABLE wp004_probe.pending_mfa (
                 id bigint PRIMARY KEY, mfa_attempts integer NOT NULL DEFAULT 0,
                 expires_at timestamptz NOT NULL)"""
        )
        c.execute("INSERT INTO wp004_probe.pending_mfa VALUES (1, 0, now() + interval '5 minutes')")


ADMIT = (
    "INSERT INTO wp004_probe.login_counter AS lc VALUES (%(kind)s, %(key)s, "
    "date_bin('15 minutes', now(), timestamptz '2000-01-01'), 1) "
    "ON CONFLICT (kind, key_digest, window_start) DO UPDATE SET attempts = lc.attempts + 1 "
    "WHERE lc.attempts < %(limit)s RETURNING attempts"
)


def admit(c: psycopg.Connection, kind: str, k: str, limit: int) -> bool:
    return c.execute(ADMIT, {"kind": kind, "key": k, "limit": limit}).fetchone() is not None


def address_kind(c: psycopg.Connection, addr_key: str) -> tuple[str, str]:
    """Known address keys keep their row; new ones beyond the cap share the overflow key."""
    exists = c.execute(
        "SELECT 1 FROM wp004_probe.login_counter WHERE kind = 'address' AND key_digest = %s "
        "AND window_start = date_bin('15 minutes', now(), timestamptz '2000-01-01')",
        (addr_key,),
    ).fetchone()
    if exists:
        return "address", addr_key
    n = c.execute(
        "SELECT count(*) FROM wp004_probe.login_counter WHERE kind = 'address' "
        "AND window_start = date_bin('15 minutes', now(), timestamptz '2000-01-01')"
    ).fetchone()[0]
    return ("address", addr_key) if n < ADDRESS_CAP else ("address-overflow", key("overflow"))


def sign_in_attempt(dsn: str, account: str, address: str) -> str:
    """Admission for address and account, then the (simulated, always failing) verification."""
    with psycopg.connect(dsn, autocommit=True) as c:
        kind, ak = address_kind(c, key(address))
        if not admit(c, kind, ak, ADDRESS_LIMIT):
            return "refused"
        if not admit(c, "account", key(account), ACCOUNT_LIMIT):
            return "refused"
    time.sleep(VERIFY_S)  # no lock held while verifying
    return "verified"


def _proc(dsn: str, account: str, n_threads: int, q: mp.Queue) -> None:
    out: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(n_threads)

    def run(i: int) -> None:
        start.wait()
        r = sign_in_attempt(dsn, account, f"198.51.100.{i}")
        with lock:
            out.append(r)

    ts = [threading.Thread(target=run, args=(i,)) for i in range(n_threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    q.put(out)


def concurrent_account(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    q: mp.Queue = mp.Queue()
    ps = [mp.Process(target=_proc, args=(dsn, "admin", 8, q)) for _ in range(8)]
    for p in ps:
        p.start()
    res = [r for _ in ps for r in q.get()]
    for p in ps:
        p.join()
    started = res.count("verified")
    return (
        started == ACCOUNT_LIMIT,
        f"64 concurrent attempts from 8 processes: verifications started={started} (limit {ACCOUNT_LIMIT})",
    )


def concurrent_address(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    res: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(100)

    def run(i: int) -> None:
        start.wait()
        r = sign_in_attempt(dsn, f"user{i % 20}", "203.0.113.9")
        with lock:
            res.append(r)

    ts = [threading.Thread(target=run, args=(i,)) for i in range(100)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    started = res.count("verified")
    other = sign_in_attempt(dsn, "user0", "203.0.113.10")
    return started == ADDRESS_LIMIT and other == "verified", (
        f"100 concurrent attempts, 20 accounts, one address: started={started} (limit {ADDRESS_LIMIT}); "
        f"another address: {other}"
    )


def concurrent_mfa(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    res: list[bool] = []
    lock = threading.Lock()
    start = threading.Barrier(32)

    def run() -> None:
        start.wait()
        with psycopg.connect(dsn, autocommit=True) as c:
            ok = (
                c.execute(
                    "UPDATE wp004_probe.pending_mfa SET mfa_attempts = mfa_attempts + 1 "
                    "WHERE id = 1 AND mfa_attempts < %s AND expires_at > now() RETURNING mfa_attempts",
                    (MFA_LIMIT,),
                ).fetchone()
                is not None
            )
        with lock:
            res.append(ok)

    ts = [threading.Thread(target=run) for _ in range(32)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return res.count(
        True
    ) == MFA_LIMIT, f"32 concurrent codes on one context: checked={res.count(True)} (limit {MFA_LIMIT})"


def naive_control(dsn: str) -> tuple[bool, str]:
    """Count failures, verify, then record the failure: concurrent attempts all pass the check."""
    reset(dsn)
    res: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(64)

    def run() -> None:
        start.wait()
        with psycopg.connect(dsn, autocommit=True) as c:
            row = c.execute(
                "SELECT attempts FROM wp004_probe.login_counter WHERE kind = 'account' AND key_digest = %s",
                (key("admin"),),
            ).fetchone()
            if row and row[0] >= ACCOUNT_LIMIT:
                r = "refused"
            else:
                time.sleep(VERIFY_S)
                c.execute(
                    "INSERT INTO wp004_probe.login_counter AS lc VALUES ('account', %s, "
                    "date_bin('15 minutes', now(), timestamptz '2000-01-01'), 1) "
                    "ON CONFLICT (kind, key_digest, window_start) DO UPDATE SET attempts = lc.attempts + 1",
                    (key("admin"),),
                )
                r = "verified"
        with lock:
            res.append(r)

    ts = [threading.Thread(target=run) for _ in range(64)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    started = res.count("verified")
    return started > ACCOUNT_LIMIT, f"naive count-then-record: verifications started={started} (limit {ACCOUNT_LIMIT})"


def reset_semantics(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    for _ in range(ACCOUNT_LIMIT):
        sign_in_attempt(dsn, "admin", "192.0.2.1")
    refused = sign_in_attempt(dsn, "admin", "192.0.2.1")
    # A completed sign-in (both factors) deletes only the account row; here simulated directly,
    # because a refused account cannot complete. Recovery for that account is the host path.
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DELETE FROM wp004_probe.login_counter WHERE kind = 'account' AND key_digest = %s", (key("admin"),))
    after = sign_in_attempt(dsn, "admin", "192.0.2.2")
    return refused == "refused" and after == "verified", f"11th attempt: {refused}; after reset: {after}"


def retention_and_cap(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(
            "INSERT INTO wp004_probe.login_counter SELECT 'address', md5(g::text) || md5(g::text), "
            "date_bin('15 minutes', now() - interval '1 hour', timestamptz '2000-01-01'), 1 "
            "FROM generate_series(1, 500) g"
        )
        deleted = c.execute(
            "DELETE FROM wp004_probe.login_counter WHERE window_start < now() - interval '30 minutes'"
        ).rowcount
    for i in range(ADDRESS_CAP + 400):  # address spraying, sequential for an exact count
        sign_in_attempt_fast(dsn, f"user{i % 50}", f"2001:db8::{i:x}")
    with psycopg.connect(dsn) as c:
        rows = dict(c.execute("SELECT kind, count(*) FROM wp004_probe.login_counter GROUP BY kind").fetchall())
    bounded = rows.get("address", 0) == ADDRESS_CAP and rows.get("address-overflow", 0) == 1
    return (
        deleted == 500 and bounded,
        f"expired rows deleted={deleted}; after {ADDRESS_CAP + 400} distinct addresses: {rows}",
    )


def sign_in_attempt_fast(dsn: str, account: str, address: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        kind, ak = address_kind(c, key(address))
        if admit(c, kind, ak, ADDRESS_LIMIT):
            admit(c, "account", key(account), 10**6)


def main() -> int:
    dsn = sys.argv[1]
    ok_all = True
    for name, fn, control in (
        ("account admission across processes", concurrent_account, False),
        ("address admission", concurrent_address, False),
        ("MFA context attempts", concurrent_mfa, False),
        ("reset only after completed sign-in", reset_semantics, False),
        ("retention and address cap", retention_and_cap, False),
        ("control: naive count-then-record", naive_control, True),
    ):
        ok, summary = fn(dsn)
        ok_all &= ok
        verdict = (
            ("PASS (over-admission reproduced)" if ok else "FAIL (control stayed within limit)")
            if control
            else ("PASS" if ok else "FAIL")
        )
        print(f"{verdict} {name}: {summary}")
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA wp004_probe CASCADE")
    print("throttle admission probe:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
