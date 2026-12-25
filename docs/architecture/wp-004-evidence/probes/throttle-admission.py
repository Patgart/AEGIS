# SPDX-License-Identifier: AGPL-3.0-only
# ruff: noqa: S608 -- SQL is assembled only from module constants; every value is a bound parameter.
"""Disposable WP-004 design probe for F-045 (COORD-20261220-PO-009): admission before
credential verification, shared by every worker. Revised for F-081 (COORD-20261223-PO-012):
every statement takes an explicit instant, so no result depends on the wall clock.

Not product code. Exercises the revised ADR-034 D6 rules on PostgreSQL:

- Admission: before any password, TOTP or recovery-code check, one statement reserves an
  attempt slot per key (account digest; client address) for the window of the attempt's
  instant: ``INSERT ... ON CONFLICT DO UPDATE SET attempts = attempts + 1 WHERE attempts <
  limit RETURNING attempts``. No row returned means refused. The row lock is held only for
  that statement, never while hashing. So at most ``limit`` verifications can start per key
  and window, however many workers and requests run at once.
- Windows: ``date_bin('15 minutes', <instant>, '2000-01-01')``, 15-minute windows aligned to
  the epoch as in ``backend/identity/admission.py`` (which also takes an explicit moment).
  An instant exactly on a boundary belongs to the new window.
- MFA attempts of one password-verified context: ``UPDATE ... SET mfa_attempts =
  mfa_attempts + 1 WHERE id = ... AND mfa_attempts < 5 AND expires_at > <instant> RETURNING``.
- Reset: only a completed sign-in (password and second factor) deletes the account row.
- Retention: rows of windows before the previous window are deleted; new address keys
  beyond a per-window cap share one overflow key per window, so state stays bounded under
  address spraying. The cap counts the attempt's window only: a new window starts with an
  empty allocation.

Parts:
- concurrent account admission from separate processes (8 x 8 threads, slow verification);
- address admission across many accounts;
- MFA context attempts;
- reset;
- same-window saturation: 1,400 addresses inside one window;
- boundary rollover: 700 addresses just before and 700 from exactly the boundary;
- saturation in two consecutive windows: 1,200 addresses in each;
- expiry relative to an explicit instant;
- controls that must fail or be detected:
  - a naive control (count failures, verify, then record) must exceed the limit;
  - the legacy whole-table assertion (F-081) must fail on the rollover state;
  - a cap counted over the whole table must be detected;
  - windows taken from the wall clock instead of the attempt's instant must be detected.

Usage: python3 -I throttle-admission.py <libpq DSN of a disposable database>
Synthetic data only. Drops and recreates schema ``wp004_probe`` (a literal in every statement).
"""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg

ACCOUNT_LIMIT = 10
ADDRESS_LIMIT = 30
MFA_LIMIT = 5
ADDRESS_CAP = 1000
VERIFY_S = 0.05  # stands in for the password hash
WINDOW = timedelta(minutes=15)

# Explicit instants (synthetic). W0 is a window start; T_MID lies in the middle of W0.
W0 = datetime(2030, 1, 1, 0, 0, tzinfo=UTC)
W1 = W0 + WINDOW
T_MID = W0 + timedelta(minutes=7, seconds=30)
TICK = timedelta(microseconds=1)

# Weakening flags, set only by the control checks.
MUTATION: str | None = None

WIN = "date_bin('15 minutes', %(at)s::timestamptz, timestamptz '2000-01-01')"
WALL = "date_bin('15 minutes', now(), timestamptz '2000-01-01')"


def window_sql() -> str:
    return WALL if MUTATION == "wall_clock_window" else WIN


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
        c.execute(
            "INSERT INTO wp004_probe.pending_mfa VALUES (1, 0, %s)", (T_MID + timedelta(minutes=5),)
        )


def admit(c: psycopg.Connection, kind: str, k: str, limit: int, at: datetime) -> bool:
    sql = (
        "INSERT INTO wp004_probe.login_counter AS lc VALUES (%(kind)s, %(key)s, "
        + window_sql()
        + ", 1) ON CONFLICT (kind, key_digest, window_start) "
        "DO UPDATE SET attempts = lc.attempts + 1 "
        "WHERE lc.attempts < %(limit)s RETURNING attempts"
    )
    return c.execute(sql, {"kind": kind, "key": k, "limit": limit, "at": at}).fetchone() is not None


def address_kind(c: psycopg.Connection, addr_key: str, at: datetime) -> tuple[str, str]:
    """Known address keys keep their row; new keys beyond the window's cap share the overflow
    key."""
    w = window_sql()
    exists = c.execute(
        "SELECT 1 FROM wp004_probe.login_counter WHERE kind = 'address' AND key_digest = %(k)s "
        "AND window_start = " + w,
        {"k": addr_key, "at": at},
    ).fetchone()
    if exists:
        return "address", addr_key
    scope = "" if MUTATION == "whole_table_cap" else " AND window_start = " + w
    n = c.execute(
        "SELECT count(*) FROM wp004_probe.login_counter WHERE kind = 'address'" + scope, {"at": at}
    ).fetchone()[0]
    return ("address", addr_key) if n < ADDRESS_CAP else ("address-overflow", key("overflow"))


def retain(c: psycopg.Connection, at: datetime) -> int:
    """Delete rows of windows before the previous window of ``at``."""
    return c.execute(
        "DELETE FROM wp004_probe.login_counter WHERE window_start < "
        + WIN
        + " - interval '15 minutes'",
        {"at": at},
    ).rowcount


def sign_in_attempt(dsn: str, account: str, address: str, at: datetime = T_MID) -> str:
    """Admission for address and account, then the (simulated, always failing) verification."""
    with psycopg.connect(dsn, autocommit=True) as c:
        kind, ak = address_kind(c, key(address), at)
        if not admit(c, kind, ak, ADDRESS_LIMIT, at):
            return "refused"
        if not admit(c, "account", key(account), ACCOUNT_LIMIT, at):
            return "refused"
    time.sleep(VERIFY_S)  # no lock held while verifying
    return "verified"


def spray(c: psycopg.Connection, n: int, first: int, at_of) -> int:
    """Sequential address spraying on one connection; returns the number admitted."""
    admitted = 0
    for i in range(first, first + n):
        at = at_of(i - first)
        kind, ak = address_kind(c, key(f"2001:db8::{i:x}"), at)
        if admit(c, kind, ak, ADDRESS_LIMIT, at):
            admit(c, "account", key(f"user{i % 50}"), 10**6, at)
            admitted += 1
    return admitted


def per_window(c: psycopg.Connection) -> dict[str, dict[str, int]]:
    """Rows per window and kind, plus the overflow attempts per window."""
    out: dict[str, dict[str, int]] = {}
    for w, kind, n, attempts in c.execute(
        "SELECT window_start, kind, count(*), sum(attempts) FROM wp004_probe.login_counter "
        "GROUP BY 1, 2 ORDER BY 1, 2"
    ).fetchall():
        d = out.setdefault(w.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ"), {})
        d[kind] = n
        if kind == "address-overflow":
            d["overflow-attempts"] = attempts
    return out


def whole_table(c: psycopg.Connection) -> dict[str, int]:
    return dict(
        c.execute("SELECT kind, count(*) FROM wp004_probe.login_counter GROUP BY kind").fetchall()
    )


def legacy_assertion(rows: dict[str, int]) -> bool:
    """The pre-F-081 check: whole-table counts, independent of the window."""
    return rows.get("address", 0) == ADDRESS_CAP and rows.get("address-overflow", 0) == 1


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
        f"64 concurrent attempts from 8 processes: verifications started={started} "
        f"(limit {ACCOUNT_LIMIT})",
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
        f"100 concurrent attempts, 20 accounts, one address: started={started} "
        f"(limit {ADDRESS_LIMIT}); "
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
                    "WHERE id = 1 AND mfa_attempts < %s AND expires_at > %s RETURNING mfa_attempts",
                    (MFA_LIMIT, T_MID),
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
    return (
        res.count(True) == MFA_LIMIT,
        f"32 concurrent codes on one context: checked={res.count(True)} (limit {MFA_LIMIT})",
    )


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
                "SELECT attempts FROM wp004_probe.login_counter "
                "WHERE kind = 'account' AND key_digest = %s",
                (key("admin"),),
            ).fetchone()
            if row and row[0] >= ACCOUNT_LIMIT:
                r = "refused"
            else:
                time.sleep(VERIFY_S)
                c.execute(
                    "INSERT INTO wp004_probe.login_counter AS lc VALUES ('account', %(k)s, "
                    + WIN
                    + ", 1) ON CONFLICT (kind, key_digest, window_start) "
                    "DO UPDATE SET attempts = lc.attempts + 1",
                    {"k": key("admin"), "at": T_MID},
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
    return (
        started > ACCOUNT_LIMIT,
        f"naive count-then-record: verifications started={started} (limit {ACCOUNT_LIMIT})",
    )


def reset_semantics(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    for _ in range(ACCOUNT_LIMIT):
        sign_in_attempt(dsn, "admin", "192.0.2.1")
    refused = sign_in_attempt(dsn, "admin", "192.0.2.1")
    # A completed sign-in (both factors) deletes only the account row; here simulated directly,
    # because a refused account cannot complete. Recovery for that account is the host path.
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(
            "DELETE FROM wp004_probe.login_counter WHERE kind = 'account' AND key_digest = %s",
            (key("admin"),),
        )
    after = sign_in_attempt(dsn, "admin", "192.0.2.2")
    return (
        refused == "refused" and after == "verified",
        f"11th attempt: {refused}; after reset: {after}",
    )


W0K = W0.strftime("%Y-%m-%dT%H:%MZ")
W1K = W1.strftime("%Y-%m-%dT%H:%MZ")


def same_window(dsn: str) -> tuple[bool, str]:
    """1,400 distinct addresses, all inside W0 (0.5 s apart from its start)."""
    reset(dsn)
    with psycopg.connect(dsn, autocommit=True) as c:
        admitted = spray(c, ADDRESS_CAP + 400, 0, lambda j: W0 + j * timedelta(milliseconds=500))
        pw = per_window(c)
    want = {
        W0K: {
            "account": 50,
            "address": ADDRESS_CAP,
            "address-overflow": 1,
            "overflow-attempts": ADDRESS_LIMIT,
        }
    }
    ok = pw == want and admitted == ADDRESS_CAP + ADDRESS_LIMIT
    return ok, f"admitted={admitted} (expected {ADDRESS_CAP + ADDRESS_LIMIT}); per window {pw}"


def rollover(dsn: str) -> tuple[bool, str]:
    """700 addresses ending 1 microsecond before the boundary, 700 starting exactly at it."""
    reset(dsn)
    with psycopg.connect(dsn, autocommit=True) as c:
        a = spray(c, 700, 0, lambda j: W1 - TICK - (699 - j) * timedelta(milliseconds=100))
        b = spray(c, 700, 700, lambda j: W1 + j * timedelta(milliseconds=100))
        pw = per_window(c)
        whole = whole_table(c)
    want = {W0K: {"account": 50, "address": 700}, W1K: {"account": 50, "address": 700}}
    ok = pw == want and a == 700 and b == 700
    return ok, f"admitted {a}+{b}; per window {pw}; whole table {whole}"


def rollover_saturated(dsn: str) -> tuple[bool, str]:
    """1,200 addresses in W0, then 1,200 new addresses in W1: each window has its own cap."""
    reset(dsn)
    with psycopg.connect(dsn, autocommit=True) as c:
        a = spray(c, 1200, 0, lambda j: W0 + j * timedelta(milliseconds=500))
        b = spray(c, 1200, 1200, lambda j: W1 + j * timedelta(milliseconds=500))
        pw = per_window(c)
    one = {
        "account": 50,
        "address": ADDRESS_CAP,
        "address-overflow": 1,
        "overflow-attempts": ADDRESS_LIMIT,
    }
    ok = pw == {W0K: one, W1K: one} and a == b == ADDRESS_CAP + ADDRESS_LIMIT
    return ok, f"admitted {a}+{b}; per window {pw}"


def expiry(dsn: str) -> tuple[bool, str]:
    """Retention at T_MID (in W0): windows before W0 - 15 min go; the previous window and W0
    stay."""
    reset(dsn)
    with psycopg.connect(dsn, autocommit=True) as c:
        for n, start in (
            (500, W0 - timedelta(hours=1)),
            (10, W0 - 2 * WINDOW),
            (10, W0 - WINDOW),
            (10, W0),
        ):
            c.execute(
                "INSERT INTO wp004_probe.login_counter "
                "SELECT 'address', md5(%s || g::text) || md5(g::text), %s, 1 "
                "FROM generate_series(1, %s) g",
                (start.isoformat(), start, n),
            )
        deleted = retain(c, T_MID)
        kept = per_window(c)
        again = retain(c, T_MID)
    prev = (W0 - WINDOW).strftime("%Y-%m-%dT%H:%MZ")
    ok = deleted == 510 and again == 0 and kept == {prev: {"address": 10}, W0K: {"address": 10}}
    return ok, f"deleted={deleted} (expected 510), second run deleted={again}; kept {kept}"


def legacy_control(dsn: str) -> tuple[bool, str]:
    """F-081: the old whole-table assertion fails on the correct rollover state."""
    ok, _summary = rollover(dsn)
    with psycopg.connect(dsn, autocommit=True) as c:
        rows = whole_table(c)
    return ok and not legacy_assertion(
        rows
    ), f"rollover state {rows}; legacy assertion holds: {legacy_assertion(rows)}"


def mutation_control(name: str, check) -> tuple[bool, str]:
    global MUTATION
    MUTATION = name
    try:
        ok, summary = check()
    finally:
        MUTATION = None
    return (
        not ok,
        f"mutation {name}: check "
        f"{'passed (NOT detected)' if ok else 'failed (detected)'}: {summary}",
    )


def main() -> int:
    dsn = sys.argv[1]
    ok_all = True
    for name, fn, control in (
        ("account admission across processes", concurrent_account, False),
        ("address admission", concurrent_address, False),
        ("MFA context attempts", concurrent_mfa, False),
        ("reset only after completed sign-in", reset_semantics, False),
        ("same-window saturation", same_window, False),
        ("boundary rollover", rollover, False),
        ("saturation in two windows", rollover_saturated, False),
        ("expiry at an explicit instant", expiry, False),
        ("control: naive count-then-record", naive_control, True),
        ("control: legacy whole-table assertion", legacy_control, True),
        (
            "control: cap over the whole table",
            lambda d: mutation_control("whole_table_cap", lambda: rollover_saturated(d)),
            True,
        ),
        (
            "control: wall-clock window",
            lambda d: mutation_control("wall_clock_window", lambda: rollover(d)),
            True,
        ),
    ):
        ok, summary = fn(dsn)
        ok_all &= ok
        verdict = (
            ("PASS (control behaves as expected)" if ok else "FAIL (control not reproduced)")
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
