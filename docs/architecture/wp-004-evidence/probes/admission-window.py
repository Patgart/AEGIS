# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable WP-004 design probe for F-045 (COORD-20261220-PO-010): a hard admission limit
that holds for the whole window, with successful sign-ins, in-flight work and bounded keys.

Not product code. Exercises ADR-034 r3 D6 on PostgreSQL:

- Every verification start of any factor (password, TOTP code, recovery code) first reserves
  one slot on the address key and one on the account key of the current 15-minute window.
  Second-factor attempts first reserve one slot on their password-verified context (limit 5);
  a code refused there takes no address or account slot.
- Admission rows only grow inside their window. Nothing deletes, decrements or resets the
  current or previous window's rows, a completed sign-in included. So at most ``limit``
  verifications start per key and window, and at most ``2 * limit`` in any 15-minute interval.
- Failure state is separate: ``account.failed_streak`` counts consecutive failed
  verifications for security events, is reset by a completed sign-in and is never read by
  admission.
- Key lifecycle: keys of existing accounts are always their own (bounded by the number of
  accounts). Every other new key (unknown username digest, client address) first takes one
  unit of a per-kind, per-window budget with a conditional update; when the budget is spent,
  the request uses that kind's single overflow key, which has the same limit. Distinct keys per
  kind and window are therefore at most ``budget + 1`` exactly, under any concurrency. Rows of
  windows older than the previous window are deleted.

Parts (each PASS/FAIL, exit status 1 on any FAIL):
  1. hard account limit with a completion in flight: a legitimate sign-in (password, then code)
     completes while 8 attacker processes x 8 threads send wrong passwords; account starts stay
     exactly at the limit; a control with the r2 rule (delete on completion) exceeds it;
  2. address limit with a completion in flight, attackers spread over 20 accounts, one address;
  3. second-factor codes on one context: at most 5 checked, each consuming an account slot;
  4. exact key bound under concurrent spraying of unknown usernames and addresses (8 processes),
     with an existing account still keyed on its own row afterwards;
  5. window lifecycle: limit per window, 2x limit across a window boundary, retention;
  6. failure state: streak counts failures, completion resets it, admission rows unchanged.

The clock is a parameter (simulated timestamps), so windows are deterministic. Hashing is a
fixed sleep stand-in; no lock is held while it runs.

Usage: python3 -I admission-window.py <libpq DSN of a disposable database>
Synthetic data only. Drops and recreates schema ``wp004_adm`` (a literal in every statement).
"""

from __future__ import annotations

import hashlib
import hmac
import multiprocessing as mp
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg

ACCOUNT_LIMIT = 10
ADDRESS_LIMIT = 30
CONTEXT_LIMIT = 5
BUDGET = {"account": 200, "address": 200}  # product proposal: 10,000 each; scaled for the probe
VERIFY_S = 0.03  # stands in for PBKDF2 / TOTP verification
PEPPER = b"probe-only-hmac-key"
T0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=UTC)  # a window start
WINDOW = timedelta(minutes=15)
OVERFLOW = "0" * 64


def digest(s: str) -> str:
    return hmac.new(PEPPER, s.encode(), hashlib.sha256).hexdigest()


def reset(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS wp004_adm CASCADE")
        c.execute("CREATE SCHEMA wp004_adm")
        c.execute(
            """CREATE TABLE wp004_adm.account (
                 name_key char(64) PRIMARY KEY, password text NOT NULL, totp text NOT NULL,
                 failed_streak integer NOT NULL DEFAULT 0)"""
        )
        c.execute(
            """CREATE TABLE wp004_adm.admission (
                 kind text NOT NULL CHECK (kind IN ('account', 'address')),
                 key_digest char(64) NOT NULL,
                 window_start timestamptz NOT NULL,
                 attempts integer NOT NULL CHECK (attempts > 0),
                 PRIMARY KEY (kind, key_digest, window_start))"""
        )
        c.execute(
            """CREATE TABLE wp004_adm.key_budget (
                 kind text NOT NULL, window_start timestamptz NOT NULL,
                 used integer NOT NULL, PRIMARY KEY (kind, window_start))"""
        )
        c.execute(
            """CREATE TABLE wp004_adm.pending_mfa (
                 id bigserial PRIMARY KEY, name_key char(64) NOT NULL,
                 attempts integer NOT NULL DEFAULT 0, expires_at timestamptz NOT NULL)"""
        )
        c.execute(
            """CREATE TABLE wp004_adm.session (
                 id bigserial PRIMARY KEY, name_key char(64) NOT NULL)"""
        )
        for i in range(20):
            c.execute(
                "INSERT INTO wp004_adm.account (name_key, password, totp) VALUES (%s, %s, %s)",
                (digest(f"user{i}"), "right", "123456"),
            )
        c.execute(
            "INSERT INTO wp004_adm.account (name_key, password, totp) VALUES (%s, 'right', '123456')",
            (digest("admin"),),
        )


def window_of(ts: datetime) -> datetime:
    return T0 + ((ts - T0) // WINDOW) * WINDOW


def admit(c: psycopg.Connection, kind: str, key: str, limit: int, ts: datetime) -> bool:
    """Reserve one slot for key in the window of ts. One short transaction; no lock survives it."""
    w = window_of(ts)
    with c.transaction():
        if c.execute(
            "UPDATE wp004_adm.admission SET attempts = attempts + 1 WHERE kind = %s "
            "AND key_digest = %s AND window_start = %s AND attempts < %s RETURNING attempts",
            (kind, key, w, limit),
        ).fetchone():
            return True
        if c.execute(
            "SELECT 1 FROM wp004_adm.admission WHERE kind = %s AND key_digest = %s AND window_start = %s",
            (kind, key, w),
        ).fetchone():
            return False  # the key exists and is at its limit
        own = kind == "account" and (
            c.execute("SELECT 1 FROM wp004_adm.account WHERE name_key = %s", (key,)).fetchone() is not None
        )
        if not own and key != OVERFLOW:
            c.execute(
                "INSERT INTO wp004_adm.key_budget VALUES (%s, %s, 0) ON CONFLICT DO NOTHING",
                (kind, w),
            )
            got = c.execute(
                "UPDATE wp004_adm.key_budget SET used = used + 1 WHERE kind = %s AND window_start = %s "
                "AND used < %s RETURNING used",
                (kind, w, BUDGET[kind]),
            ).fetchone()
            if not got:
                key = OVERFLOW
        return (
            c.execute(
                "INSERT INTO wp004_adm.admission AS a VALUES (%s, %s, %s, 1) "
                "ON CONFLICT (kind, key_digest, window_start) DO UPDATE SET attempts = a.attempts + 1 "
                "WHERE a.attempts < %s RETURNING attempts",
                (kind, key, w, limit),
            ).fetchone()
            is not None
        )


def admit_request(c: psycopg.Connection, name: str, address: str, ts: datetime) -> bool:
    return admit(c, "address", digest("ip:" + address), ADDRESS_LIMIT, ts) and admit(
        c, "account", digest(name), ACCOUNT_LIMIT, ts
    )


def record_failure(c: psycopg.Connection, name: str) -> None:
    # Same statement for unknown names (matches no row): no existence signal from the write.
    c.execute(
        "UPDATE wp004_adm.account SET failed_streak = failed_streak + 1 WHERE name_key = %s",
        (digest(name),),
    )


def password_step(dsn: str, name: str, password: str, address: str, ts: datetime, starts: list) -> int | None:
    """Returns a pending second-factor context id, or None."""
    with psycopg.connect(dsn, autocommit=True) as c:
        if not admit_request(c, name, address, ts):
            return None
        starts.append(("password", name))
        row = c.execute("SELECT password FROM wp004_adm.account WHERE name_key = %s", (digest(name),)).fetchone()
        time.sleep(VERIFY_S)  # no lock held
        if row is None or not hmac.compare_digest(row[0], password):
            record_failure(c, name)
            return None
        return c.execute(
            "INSERT INTO wp004_adm.pending_mfa (name_key, expires_at) VALUES (%s, %s) RETURNING id",
            (digest(name), ts + timedelta(minutes=5)),
        ).fetchone()[0]


def code_step(
    dsn: str, ctx: int, name: str, code: str, address: str, ts: datetime, starts: list, reset_rule: str
) -> bool:
    with psycopg.connect(dsn, autocommit=True) as c:
        # Context first: a code refused by the context consumes no address or account slot.
        if not c.execute(
            "UPDATE wp004_adm.pending_mfa SET attempts = attempts + 1 WHERE id = %s AND attempts < %s "
            "AND expires_at > %s RETURNING attempts",
            (ctx, CONTEXT_LIMIT, ts),
        ).fetchone():
            return False
        if not admit_request(c, name, address, ts):
            return False
        starts.append(("code", name))
        time.sleep(VERIFY_S)
        row = c.execute("SELECT totp FROM wp004_adm.account WHERE name_key = %s", (digest(name),)).fetchone()
        if not hmac.compare_digest(row[0], code):
            record_failure(c, name)
            return False
        with c.transaction():
            c.execute("DELETE FROM wp004_adm.pending_mfa WHERE id = %s", (ctx,))
            c.execute("INSERT INTO wp004_adm.session (name_key) VALUES (%s)", (digest(name),))
            c.execute("UPDATE wp004_adm.account SET failed_streak = 0 WHERE name_key = %s", (digest(name),))
            if reset_rule == "r2-delete-on-completion":  # control: the DEV-041 rule
                c.execute(
                    "DELETE FROM wp004_adm.admission WHERE kind = 'account' AND key_digest = %s",
                    (digest(name),),
                )
        return True


def _attacker(dsn: str, seed: int, target: str, address_mode: str, go, stop_at: float, q: mp.Queue) -> None:
    """8 threads repeating wrong-password attempts until stop_at (wall clock), all in window T0."""
    starts: list = []
    lock = threading.Lock()

    def run(i: int) -> None:
        local: list = []
        go.wait()
        time.sleep(0.01)  # the legitimate code step is admitted first; its verification is in flight
        n = 0
        while time.time() < stop_at:
            name = target or f"user{(seed * 8 + i + n) % 20}"
            address = f"198.51.100.{seed * 8 + i}" if address_mode == "spread" else "203.0.113.9"
            password_step(dsn, name, "wrong", address, T0, local)
            n += 1
            time.sleep(0.002)
        with lock:
            starts.extend(local)

    ts = [threading.Thread(target=run, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    q.put(starts)


def flood_with_completion(dsn: str, target: str, address_mode: str, rule: str) -> tuple[list, bool, bool]:
    """A legitimate sign-in (password, then code) completes while 8 attacker processes are in flight.

    Returns (all verification starts, legitimate completion, a second legitimate attempt admitted)."""
    reset(dsn)
    legit = target or "user0"
    legit_addr = "192.0.2.77" if address_mode == "spread" else "203.0.113.9"
    starts: list = []
    ctx = password_step(dsn, legit, "right", legit_addr, T0, starts)
    go = mp.Event()
    q: mp.Queue = mp.Queue()
    stop_at = time.time() + 1.5
    ps = [mp.Process(target=_attacker, args=(dsn, s, target, address_mode, go, stop_at, q)) for s in range(8)]
    for p in ps:
        p.start()
    go.set()
    completed = code_step(dsn, ctx, legit, "123456", legit_addr, T0, starts, rule)
    time.sleep(0.5)
    again = password_step(dsn, legit, "right", legit_addr, T0, starts) is not None
    for _ in ps:
        starts += q.get()
    for p in ps:
        p.join()
    return starts, completed, again


def part1(dsn: str) -> list[tuple[bool, str]]:
    out = []
    for rule in ("r3-hard-window", "r2-delete-on-completion"):
        starts, completed, again = flood_with_completion(dsn, "admin", "spread", rule)
        n = sum(1 for s in starts if s[1] == "admin")
        with psycopg.connect(dsn, autocommit=True) as c:
            row = c.execute(
                "SELECT attempts FROM wp004_adm.admission WHERE kind = 'account' AND key_digest = %s",
                (digest("admin"),),
            ).fetchone()
        if rule == "r3-hard-window":
            ok = n == ACCOUNT_LIMIT and completed and row == (ACCOUNT_LIMIT,) and not again
            out.append(
                (
                    ok,
                    f"hard account limit with a completion in flight: legitimate sign-in completed={completed} "
                    f"while 8 processes x 8 threads attacked for 1.5 s; verification starts on the account "
                    f"(password + code)={n} (limit {ACCOUNT_LIMIT}); row attempts={row[0] if row else None}; "
                    f"later legitimate attempt in the same window admitted={again}",
                )
            )
        else:
            out.append(
                (
                    completed and n > ACCOUNT_LIMIT,
                    f"(over-admission reproduced) control, r2 rule deleting the row on completion: "
                    f"completed={completed}, starts={n} (limit {ACCOUNT_LIMIT})",
                )
            )
    return out


def part2(dsn: str) -> tuple[bool, str]:
    starts, completed, _ = flood_with_completion(dsn, "", "one", "r3-hard-window")
    n = len(starts)
    with psycopg.connect(dsn, autocommit=True) as c:
        reserved = c.execute(
            "SELECT attempts FROM wp004_adm.admission WHERE kind = 'address' AND key_digest = %s",
            (digest("ip:203.0.113.9"),),
        ).fetchone()[0]
        other = admit_request(c, "user1", "203.0.113.10", T0)
        per_account = c.execute("SELECT max(attempts) FROM wp004_adm.admission WHERE kind = 'account'").fetchone()[0]
    # A slot reserved on the address stays spent when the account key then refuses, so
    # verification starts can stay below the limit while the reservations reach it.
    ok = n <= ADDRESS_LIMIT and reserved == ADDRESS_LIMIT and completed and other and per_account <= ACCOUNT_LIMIT
    return ok, (
        f"address limit with a completion in flight: 8 processes x 8 threads over 20 accounts from one "
        f"address; legitimate completion={completed}; address reservations={reserved} (limit {ADDRESS_LIMIT}); "
        f"verification starts from the address={n} (<= limit; slots taken before an account refusal stay "
        f"spent); max per account={per_account}; another address admitted={other}"
    )


def part3(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    starts: list = []
    ctx = password_step(dsn, "user3", "right", "192.0.2.1", T0, starts)
    res: list[bool] = []
    lock = threading.Lock()
    barrier = threading.Barrier(32)

    def run(i: int) -> None:
        local: list = []
        barrier.wait()
        r = code_step(dsn, ctx, "user3", "000000", f"192.0.2.{i + 2}", T0, local, "r3-hard-window")
        with lock:
            res.append(r)
            starts.extend(local)

    ts = [threading.Thread(target=run, args=(i,)) for i in range(32)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    codes = sum(1 for s in starts if s[0] == "code")
    with psycopg.connect(dsn, autocommit=True) as c:
        acct = c.execute(
            "SELECT attempts FROM wp004_adm.admission WHERE kind = 'account' AND key_digest = %s",
            (digest("user3"),),
        ).fetchone()[0]
    ok = codes == CONTEXT_LIMIT and acct == 1 + CONTEXT_LIMIT
    return ok, (
        f"second factor on one context: 32 concurrent codes, checked={codes} (limit {CONTEXT_LIMIT}); "
        f"account slots used={acct} (1 password + {CONTEXT_LIMIT} codes; refused codes take none)"
    )


def _spray(dsn: str, seed: int, q: mp.Queue) -> None:
    done = 0
    with psycopg.connect(dsn, autocommit=True) as c:
        for i in range(175):
            admit(c, "account", digest(f"nobody-{seed}-{i}"), ACCOUNT_LIMIT, T0)
            admit(c, "address", digest(f"ip:10.{seed}.{i // 250}.{i % 250}"), ADDRESS_LIMIT, T0)
            done += 1
    q.put(done)


def part4(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    q: mp.Queue = mp.Queue()
    ps = [mp.Process(target=_spray, args=(dsn, s, q)) for s in range(8)]
    for p in ps:
        p.start()
    total = sum(q.get() for _ in ps)
    for p in ps:
        p.join()
    with psycopg.connect(dsn, autocommit=True) as c:
        own = admit(c, "account", digest("admin"), ACCOUNT_LIMIT, T0)
        rows = dict(
            c.execute(
                "SELECT kind || CASE WHEN key_digest = %s THEN '-overflow' ELSE '' END, count(*) "
                "FROM wp004_adm.admission GROUP BY 1",
                (OVERFLOW,),
            ).fetchall()
        )
        budget = dict(c.execute("SELECT kind, used FROM wp004_adm.key_budget").fetchall())
        admin_row = c.execute(
            "SELECT attempts FROM wp004_adm.admission WHERE kind = 'account' AND key_digest = %s",
            (digest("admin"),),
        ).fetchone()
    unknown_accounts = rows.get("account", 0) - 1  # minus the admin's own key
    ok = (
        own
        and admin_row == (1,)
        and unknown_accounts <= BUDGET["account"]
        and rows.get("address", 0) <= BUDGET["address"]
        and rows.get("account-overflow") == 1
        and rows.get("address-overflow") == 1
        and budget == BUDGET
    )
    return ok, (
        f"exact key bound: {total} unknown usernames and {total} addresses sprayed by 8 processes; "
        f"rows={rows}; budget used={budget} (budget {BUDGET}); existing account keyed on its own row="
        f"{admin_row is not None}"
    )


def part5(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    name = "user5"
    got = {}
    with psycopg.connect(dsn, autocommit=True) as c:
        late = T0 + WINDOW - timedelta(seconds=1)
        early = T0 + WINDOW
        got["window0"] = sum(admit(c, "account", digest(name), ACCOUNT_LIMIT, late) for _ in range(15))
        got["window1"] = sum(admit(c, "account", digest(name), ACCOUNT_LIMIT, early) for _ in range(15))
        got["2s across the boundary"] = got["window0"] + got["window1"]
        # Retention, as run at admission in window 2: keep the current and the previous window.
        w2 = T0 + 2 * WINDOW
        c.execute("DELETE FROM wp004_adm.admission WHERE window_start < %s", (w2 - WINDOW,))
        c.execute("DELETE FROM wp004_adm.key_budget WHERE window_start < %s", (w2 - WINDOW,))
        kept = c.execute(
            "SELECT array_agg(DISTINCT window_start ORDER BY window_start) FROM wp004_adm.admission"
        ).fetchone()[0]
    ok = got["window0"] == ACCOUNT_LIMIT and got["window1"] == ACCOUNT_LIMIT and kept == [T0 + WINDOW]
    return ok, (
        f"window lifecycle: last second of window 0 admitted {got['window0']}, first second of window 1 "
        f"admitted {got['window1']} (2 x limit within 2 s, the documented worst case); "
        f"after retention in window 2 the kept windows are {[k.isoformat() for k in kept]}"
    )


def part6(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    starts: list = []
    name = "user6"
    for _ in range(3):
        password_step(dsn, name, "wrong", "192.0.2.50", T0, starts)
    with psycopg.connect(dsn, autocommit=True) as c:
        streak_before = c.execute(
            "SELECT failed_streak FROM wp004_adm.account WHERE name_key = %s", (digest(name),)
        ).fetchone()[0]
    ctx = password_step(dsn, name, "right", "192.0.2.50", T0, starts)
    done = code_step(dsn, ctx, name, "123456", "192.0.2.50", T0, starts, "r3-hard-window")
    with psycopg.connect(dsn, autocommit=True) as c:
        streak_after = c.execute(
            "SELECT failed_streak FROM wp004_adm.account WHERE name_key = %s", (digest(name),)
        ).fetchone()[0]
        attempts = c.execute(
            "SELECT attempts FROM wp004_adm.admission WHERE kind = 'account' AND key_digest = %s",
            (digest(name),),
        ).fetchone()[0]
        more = sum(admit(c, "account", digest(name), ACCOUNT_LIMIT, T0) for _ in range(10))
    ok = streak_before == 3 and done and streak_after == 0 and attempts == 5 and more == ACCOUNT_LIMIT - 5
    return ok, (
        f"failure state separate from admission: streak after 3 failures={streak_before}; completed sign-in={done}; "
        f"streak after={streak_after}; account slots used (unchanged by completion)={attempts}; "
        f"further admissions in the window={more} (= limit - used)"
    )


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    dsn = sys.argv[1]
    results = [*part1(dsn), part2(dsn), part3(dsn), part4(dsn), part5(dsn), part6(dsn)]
    for ok, msg in results:
        print(("PASS " if ok else "FAIL ") + msg)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA wp004_adm CASCADE")
    verdict = all(ok for ok, _ in results)
    print("admission window probe: " + ("PASS" if verdict else "FAIL"))
    return 0 if verdict else 1


if __name__ == "__main__":
    sys.exit(main())
