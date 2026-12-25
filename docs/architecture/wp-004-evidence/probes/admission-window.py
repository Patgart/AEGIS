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
     F-097 (COORD-20261225-PO-008): in parts 1 and 2 the attackers are released by an explicit,
     bounded synchronisation point (a multiprocessing Event set after the legitimate code step's
     admission has committed), not by a sleep; each case runs REPEAT times and records ordering
     (legitimate admission before the first attack), completion and counters; a negative control
     releases the attackers first and shows the legitimate step refused at the limit;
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
SYNC_TIMEOUT_S = 20.0  # F-097: bound on every synchronisation wait; a timeout is a failure
REPEAT = 5  # F-097: repetitions of the ordered account and address cases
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
    dsn: str,
    ctx: int,
    name: str,
    code: str,
    address: str,
    ts: datetime,
    starts: list,
    reset_rule: str,
    on_admitted=None,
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
        if on_admitted is not None:
            on_admitted()  # F-097: the admission above is committed (autocommit) before this call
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
    """8 threads repeating wrong-password attempts until stop_at (wall clock), all in window T0.

    F-097: every thread waits on ``go`` with a bound (SYNC_TIMEOUT_S) instead of sleeping. Reports
    the verification starts, the wall-clock time of the first attempt and whether the
    synchronisation point was reached in time."""
    starts: list = []
    first: list[int] = []
    released: list[bool] = []
    lock = threading.Lock()

    def run(i: int) -> None:
        local: list = []
        ok = go.wait(SYNC_TIMEOUT_S)
        with lock:
            released.append(ok)
        if not ok:
            return
        n = 0
        while time.time() < stop_at:
            name = target or f"user{(seed * 8 + i + n) % 20}"
            address = f"198.51.100.{seed * 8 + i}" if address_mode == "spread" else "203.0.113.9"
            if n == 0:
                with lock:
                    first.append(time.time_ns())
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
    q.put((starts, min(first) if first else None, all(released)))


def _attempts(dsn: str, kind: str, key: str) -> int:
    with psycopg.connect(dsn, autocommit=True) as c:
        row = c.execute(
            "SELECT attempts FROM wp004_adm.admission WHERE kind = %s AND key_digest = %s", (kind, digest(key))
        ).fetchone()
    return row[0] if row else 0


def flood_with_completion(dsn: str, target: str, address_mode: str, rule: str, order: str = "legit-first") -> dict:
    """A legitimate sign-in (password, then code) completes while 8 attacker processes are in flight.

    F-097 ordering (explicit synchronisation point, no sleep):

    - ``legit-first``: the attackers are released by ``go`` only after the legitimate code step's
      admission has committed (``on_admitted``), so its verification is in flight while they
      compete. The legitimate request must complete.
    - ``attackers-first`` (negative control): the attackers are released first and the
      legitimate code step waits, bounded, until the contested key is at its limit; it must then
      be refused, and the limit must still hold.

    Returns the verification starts, completion, a second legitimate attempt, and the ordering
    record (admission time of the legitimate step, first attacker attempt, release in time)."""
    reset(dsn)
    legit = target or "user0"
    legit_addr = "192.0.2.77" if address_mode == "spread" else "203.0.113.9"
    contested = ("account", legit) if address_mode == "spread" else ("address", "ip:" + legit_addr)
    limit = ACCOUNT_LIMIT if contested[0] == "account" else ADDRESS_LIMIT
    starts: list = []
    ctx = password_step(dsn, legit, "right", legit_addr, T0, starts)
    go = mp.Event()
    q: mp.Queue = mp.Queue()
    stop_at = time.time() + 1.5
    ps = [mp.Process(target=_attacker, args=(dsn, s, target, address_mode, go, stop_at, q)) for s in range(8)]
    for p in ps:
        p.start()
    admitted_at: list[int] = []

    def release() -> None:
        admitted_at.append(time.time_ns())
        go.set()

    waited_to_limit = None
    if order == "legit-first":
        completed = code_step(dsn, ctx, legit, "123456", legit_addr, T0, starts, rule, on_admitted=release)
        go.set()  # also when the legitimate step was refused before admission: never strand attackers
    else:
        go.set()
        deadline = time.time() + SYNC_TIMEOUT_S
        while _attempts(dsn, *contested) < limit and time.time() < deadline:
            time.sleep(0.005)
        waited_to_limit = _attempts(dsn, *contested) >= limit
        completed = code_step(dsn, ctx, legit, "123456", legit_addr, T0, starts, rule, on_admitted=release)
    for p in ps:
        p.join(timeout=SYNC_TIMEOUT_S + 5)
    firsts = []
    released = True
    for _ in ps:
        more, first, ok = q.get(timeout=5)
        starts += more
        released = released and ok
        if first is not None:
            firsts.append(first)
    again = password_step(dsn, legit, "right", legit_addr, T0, starts) is not None
    first_attack = min(firsts) if firsts else None
    ordered = bool(admitted_at) and first_attack is not None and admitted_at[0] < first_attack
    return {
        "starts": starts,
        "completed": completed,
        "again": again,
        "released": released,
        "ordered": ordered,
        "waited_to_limit": waited_to_limit,
        "contested_attempts": _attempts(dsn, *contested),
        "limit": limit,
    }


def part1(dsn: str) -> list[tuple[bool, str]]:
    out = []
    runs = []
    for _ in range(REPEAT):
        r = flood_with_completion(dsn, "admin", "spread", "r3-hard-window")
        r["n"] = sum(1 for s in r["starts"] if s[1] == "admin")
        runs.append(r)
    ok = all(
        r["released"]
        and r["ordered"]
        and r["completed"]
        and r["n"] == ACCOUNT_LIMIT
        and r["contested_attempts"] == ACCOUNT_LIMIT
        and not r["again"]
        for r in runs
    )
    out.append(
        (
            ok,
            f"hard account limit with a completion in flight, {REPEAT} runs: attackers released only after the "
            f"legitimate code step's admission committed (bounded wait {SYNC_TIMEOUT_S:.0f} s, no sleep); "
            f"per run: released={[r['released'] for r in runs]}, legitimate admission before the first attack="
            f"{[r['ordered'] for r in runs]}, completed={[r['completed'] for r in runs]}, account starts="
            f"{[r['n'] for r in runs]} (limit {ACCOUNT_LIMIT}), "
            f"row attempts={[r['contested_attempts'] for r in runs]}, "
            f"later legitimate attempt admitted={[r['again'] for r in runs]}",
        )
    )
    c = flood_with_completion(dsn, "admin", "spread", "r3-hard-window", order="attackers-first")
    n = sum(1 for s in c["starts"] if s[1] == "admin")
    out.append(
        (
            c["waited_to_limit"]
            and not c["completed"]
            and n == ACCOUNT_LIMIT
            and c["contested_attempts"] == ACCOUNT_LIMIT,
            f"(negative control) attackers released first, legitimate code step after the account key reached "
            f"its limit (reached={c['waited_to_limit']}): completed={c['completed']} (refused), account starts={n}, "
            f"row attempts={c['contested_attempts']} (limit {ACCOUNT_LIMIT})",
        )
    )
    r2 = flood_with_completion(dsn, "admin", "spread", "r2-delete-on-completion")
    n = sum(1 for s in r2["starts"] if s[1] == "admin")
    out.append(
        (
            r2["completed"] and n > ACCOUNT_LIMIT,
            f"(over-admission reproduced) control, r2 rule deleting the row on completion: "
            f"completed={r2['completed']}, starts={n} (limit {ACCOUNT_LIMIT})",
        )
    )
    return out


def part2(dsn: str) -> list[tuple[bool, str]]:
    out = []
    runs = []
    for _ in range(REPEAT):
        r = flood_with_completion(dsn, "", "one", "r3-hard-window")
        with psycopg.connect(dsn, autocommit=True) as c:
            r["other"] = admit_request(c, "user1", "203.0.113.10", T0)
            r["per_account"] = c.execute(
                "SELECT max(attempts) FROM wp004_adm.admission WHERE kind = 'account'"
            ).fetchone()[0]
        runs.append(r)
    # A slot reserved on the address stays spent when the account key then refuses, so
    # verification starts can stay below the limit while the reservations reach it.
    ok = all(
        r["released"]
        and r["ordered"]
        and r["completed"]
        and len(r["starts"]) <= ADDRESS_LIMIT
        and r["contested_attempts"] == ADDRESS_LIMIT
        and r["other"]
        and r["per_account"] <= ACCOUNT_LIMIT
        for r in runs
    )
    out.append(
        (
            ok,
            f"address limit with a completion in flight, {REPEAT} runs: 8 processes x 8 threads over 20 accounts "
            f"from one address, released only after the legitimate code step's admission committed; per run: "
            f"released={[r['released'] for r in runs]}, legitimate admission before the first attack="
            f"{[r['ordered'] for r in runs]}, completed={[r['completed'] for r in runs]}, address reservations="
            f"{[r['contested_attempts'] for r in runs]} (limit {ADDRESS_LIMIT}), verification starts="
            f"{[len(r['starts']) for r in runs]} (<= limit; slots taken before an account refusal stay spent), "
            f"max per account={[r['per_account'] for r in runs]}, "
            f"another address admitted={[r['other'] for r in runs]}",
        )
    )
    c = flood_with_completion(dsn, "", "one", "r3-hard-window", order="attackers-first")
    out.append(
        (
            c["waited_to_limit"]
            and not c["completed"]
            and c["contested_attempts"] == ADDRESS_LIMIT
            and len(c["starts"]) <= ADDRESS_LIMIT,
            f"(negative control) attackers released first, legitimate code step after the address key reached its "
            f"limit (reached={c['waited_to_limit']}): completed={c['completed']} (refused), address reservations="
            f"{c['contested_attempts']} (limit {ADDRESS_LIMIT}), verification starts={len(c['starts'])}",
        )
    )
    return out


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
    results = [*part1(dsn), *part2(dsn), part3(dsn), part4(dsn), part5(dsn), part6(dsn)]
    for ok, msg in results:
        print(("PASS " if ok else "FAIL ") + msg)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA wp004_adm CASCADE")
    verdict = all(ok for ok, _ in results)
    print("admission window probe: " + ("PASS" if verdict else "FAIL"))
    return 0 if verdict else 1


if __name__ == "__main__":
    sys.exit(main())
