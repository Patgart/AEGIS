# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable WP-004 design probe for F-044 (COORD-20261220-PO-009): enrolment token issue,
reissue and completion share one transaction boundary.

Not product code. Exercises the revised ADR-034 D1 state machine on PostgreSQL:

- One singleton row ``enrolment_state`` holds the state (``open`` or ``completed``), a token
  version, the SHA-256 digest of the only valid token and its expiry. Issue, reissue and
  completion each lock that row (``SELECT ... FOR UPDATE``) and decide on what they find there.
- Issue/reissue: refused once completed; otherwise bump the version and replace digest and
  expiry. The earlier token stops working at that commit.
- Completion: needs state ``open``, the token version bound to the setup context, the
  matching digest and an unexpired token. In the same transaction it creates the
  administrator and sets ``completed``, clearing digest and expiry. Any failure rolls the
  whole transaction back and consumes nothing.

Parts:
 1. Randomised concurrent rounds: reissuers and completers (some holding superseded tokens)
    run at once. Invariants: at most one administrator; administrator exists iff completed;
    after completion no digest/expiry remains and every token ever issued is refused; the
    winner held the final version; every completer with a superseded version failed; if
    still open, only the last issued token validates.
 2. Deterministic interleavings against the design and against the DEV-040 shape (separate
    token table, unlocked check, singleton insert, delete-all), which serve as negative
    controls: (a) a completion that validated a token before a reissue commits; (b) a reissue
    that commits while a completion is deleting tokens.
 3. Failure rollback: a completion that fails after creating the account leaves the state
    open, no account, and the same token still valid.

Usage: python3 -I enrolment-lifecycle.py <libpq DSN of a disposable database> [rounds]
Synthetic data only. Drops and recreates schema ``wp004_probe`` (a literal in every statement).
"""

from __future__ import annotations

import hashlib
import random
import secrets
import sys
import threading
import time

import psycopg


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS wp004_probe CASCADE")
        c.execute("CREATE SCHEMA wp004_probe")
        c.execute(
            """CREATE TABLE wp004_probe.enrolment_state (
                 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                 state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'completed')),
                 token_version bigint NOT NULL DEFAULT 0,
                 token_sha256 char(64),
                 expires_at timestamptz,
                 completed_at timestamptz,
                 CHECK (state = 'open' OR (token_sha256 IS NULL AND expires_at IS NULL)))"""
        )
        c.execute("INSERT INTO wp004_probe.enrolment_state DEFAULT VALUES")
        c.execute(
            """CREATE TABLE wp004_probe.account (
                 id bigserial PRIMARY KEY, username text NOT NULL UNIQUE, is_admin boolean NOT NULL)"""
        )
        # DEV-040 shape, for the negative controls only.
        c.execute(
            """CREATE TABLE wp004_probe.old_token (
                 token_sha256 char(64) PRIMARY KEY, expires_at timestamptz NOT NULL)"""
        )
        c.execute(
            """CREATE TABLE wp004_probe.old_completion (
                 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton))"""
        )


# ---- design ----------------------------------------------------------------------------


def issue(dsn: str, token: str, ttl_s: int = 3600) -> int | None:
    """Issue or reissue; the new version, or None once enrolment is completed."""
    with psycopg.connect(dsn) as c, c.transaction():
        state, _ = c.execute("SELECT state, token_version FROM wp004_probe.enrolment_state FOR UPDATE").fetchone()
        if state != "open":
            return None
        return c.execute(
            "UPDATE wp004_probe.enrolment_state SET token_version = token_version + 1, "
            "token_sha256 = %s, expires_at = now() + make_interval(secs => %s) "
            "RETURNING token_version",
            (digest(token), ttl_s),
        ).fetchone()[0]


def begin_setup(dsn: str, token: str) -> int | None:
    """Validate a token without consuming it; the version the setup context is bound to."""
    with psycopg.connect(dsn) as c:
        row = c.execute(
            "SELECT token_version FROM wp004_probe.enrolment_state "
            "WHERE state = 'open' AND token_sha256 = %s AND expires_at > now()",
            (digest(token),),
        ).fetchone()
        return None if row is None else row[0]


class Injected(Exception):
    pass


def complete(
    dsn: str, token: str, version: int, name: str, fail_after_account: bool = False, pause: float = 0.0
) -> str:
    try:
        with psycopg.connect(dsn) as c, c.transaction():
            c.execute("SET LOCAL lock_timeout = '10s'")
            state, ver, dig, live = c.execute(
                "SELECT state, token_version, token_sha256, expires_at > now() "
                "FROM wp004_probe.enrolment_state FOR UPDATE"
            ).fetchone()
            if state != "open" or ver != version or dig != digest(token) or not live:
                return "refused"
            time.sleep(pause)
            c.execute("INSERT INTO wp004_probe.account (username, is_admin) VALUES (%s, true)", (name,))
            if fail_after_account:
                raise Injected
            c.execute(
                "UPDATE wp004_probe.enrolment_state SET state = 'completed', token_sha256 = NULL, "
                "expires_at = NULL, completed_at = clock_timestamp()"
            )
        return "enrolled"
    except Injected:
        return "failed"


def snapshot(dsn: str) -> tuple[str, int, str | None, int]:
    with psycopg.connect(dsn) as c:
        state, ver, dig = c.execute(
            "SELECT state, token_version, token_sha256 FROM wp004_probe.enrolment_state"
        ).fetchone()
        admins = c.execute("SELECT count(*) FROM wp004_probe.account WHERE is_admin").fetchone()[0]
    return state, ver, dig, admins


def random_round(dsn: str, rnd: random.Random) -> tuple[bool, str]:
    reset(dsn)
    issued: list[tuple[int, str]] = []
    lock = threading.Lock()
    t0 = secrets.token_urlsafe(32)
    issued.append((issue(dsn, t0), t0))
    results: list[tuple[str, int, str]] = []  # (outcome, version, name)
    refused_issues: list[str] = []
    start = threading.Barrier(12)

    def reissuer() -> None:
        start.wait()
        for _ in range(3):
            time.sleep(rnd.random() * 0.01)
            tok = secrets.token_urlsafe(32)
            v = issue(dsn, tok)
            with lock:
                if v is None:
                    refused_issues.append(tok)
                else:
                    issued.append((v, tok))

    def completer(i: int) -> None:
        start.wait()
        # Up to three tries, as a user retrying in the browser: mostly with the newest token
        # (racing further reissues), sometimes with the first, superseded one.
        for _ in range(3):
            time.sleep(rnd.random() * 0.02)
            with lock:
                v, tok = max(issued) if rnd.random() < 0.7 else issued[0]
            out = complete(dsn, tok, v, f"admin{i}", pause=rnd.random() * 0.005)
            with lock:
                results.append((out, v, f"admin{i}"))
            if out == "enrolled":
                break

    threads = [threading.Thread(target=reissuer) for _ in range(4)]
    threads += [threading.Thread(target=completer, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    state, final_ver, dig, admins = snapshot(dsn)
    winners = [r for r in results if r[0] == "enrolled"]
    problems = []
    if admins > 1 or len(winners) > 1:
        problems.append(f"{admins} administrators, {len(winners)} winners")
    if (state == "completed") != (admins == 1):
        problems.append(f"state {state} with {admins} administrators")
    if state == "completed":
        if dig is not None:
            problems.append("digest left after completion")
        if winners and winners[0][1] != final_ver:
            problems.append("winner did not hold the final version")
        if any(begin_setup(dsn, tok) is not None for _, tok in issued):
            problems.append("a token still validates after completion")
        if any(issue(dsn, secrets.token_urlsafe(8)) is not None for _ in range(1)):
            problems.append("issue accepted after completion")
    else:
        valid = [tok for _, tok in issued if begin_setup(dsn, tok) is not None]
        last = max(issued)[1]
        if valid != [last]:
            problems.append(f"{len(valid)} tokens validate while open (expected only the last)")
    for out, v, _ in results:
        if out == "enrolled" and v != final_ver:
            problems.append("superseded version accepted")
    summary = (
        f"state={state} admins={admins} versions_issued={len(issued)} issues_refused={len(refused_issues)} "
        f"completions={sorted((o for o, _, _ in results))}"
    )
    return not problems, summary + ("" if not problems else " PROBLEMS: " + "; ".join(problems))


# ---- deterministic interleavings -------------------------------------------------------


def design_interleaving_a(dsn: str) -> tuple[bool, str]:
    """Completion validated token v1 (setup context); a reissue commits; completion runs."""
    reset(dsn)
    t1 = secrets.token_urlsafe(32)
    v1 = issue(dsn, t1)
    ctx = begin_setup(dsn, t1)
    t2 = secrets.token_urlsafe(32)
    issue(dsn, t2)
    out = complete(dsn, t1, ctx, "late")
    state, _, _, admins = snapshot(dsn)
    ok = ctx == v1 and out == "refused" and state == "open" and admins == 0 and begin_setup(dsn, t2) is not None
    return ok, f"completion with superseded v{v1}: {out}; state={state} admins={admins}; new token valid"


def design_interleaving_b(dsn: str) -> tuple[bool, str]:
    """A reissue arrives while a completion holds the state row."""
    reset(dsn)
    t1 = secrets.token_urlsafe(32)
    v1 = issue(dsn, t1)
    out: dict[str, object] = {}
    th = threading.Thread(target=lambda: out.__setitem__("c", complete(dsn, t1, v1, "admin", pause=0.5)))
    th.start()
    time.sleep(0.15)  # completion now holds the row lock
    t2 = secrets.token_urlsafe(32)
    out["r"] = issue(dsn, t2)  # waits for the completion, then sees 'completed'
    th.join()
    state, _, dig, admins = snapshot(dsn)
    ok = out["c"] == "enrolled" and out["r"] is None and dig is None and admins == 1 and begin_setup(dsn, t2) is None
    return (
        ok,
        f"completion={out['c']} reissue={'refused' if out['r'] is None else out['r']} "
        f"state={state} admins={admins} digest={'none' if dig is None else 'LEFT'}",
    )


def old_interleaving_a(dsn: str) -> tuple[bool, str]:
    """DEV-040 shape: unlocked token check, then a reissue commits, then the completion."""
    reset(dsn)
    t1, t2 = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("INSERT INTO wp004_probe.old_token VALUES (%s, now() + interval '1 hour')", (digest(t1),))
    with psycopg.connect(dsn) as c, c.transaction():
        ok = c.execute("SELECT 1 FROM wp004_probe.old_token WHERE token_sha256 = %s", (digest(t1),)).fetchone()
        with psycopg.connect(dsn) as r, r.transaction():  # reissue commits in between
            r.execute("DELETE FROM wp004_probe.old_token")
            r.execute("INSERT INTO wp004_probe.old_token VALUES (%s, now() + interval '1 hour')", (digest(t2),))
        if ok:
            c.execute("INSERT INTO wp004_probe.old_completion DEFAULT VALUES")
            c.execute("DELETE FROM wp004_probe.old_token")
            c.execute("INSERT INTO wp004_probe.account (username, is_admin) VALUES ('late', true)")
    state_admins = snapshot(dsn)[3]
    anomaly = state_admins == 1
    return anomaly, f"superseded token accepted: {'YES' if anomaly else 'no'} (admins={state_admins})"


def old_interleaving_b(dsn: str) -> tuple[bool, str]:
    """DEV-040 shape: a reissue (delete + insert) commits while the completion deletes tokens."""
    reset(dsn)
    t1, t2 = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("INSERT INTO wp004_probe.old_token VALUES (%s, now() + interval '1 hour')", (digest(t1),))
    reissued = threading.Event()
    deleting = threading.Event()

    def reissue() -> None:
        with psycopg.connect(dsn) as r, r.transaction():
            r.execute("DELETE FROM wp004_probe.old_token")
            r.execute("INSERT INTO wp004_probe.old_token VALUES (%s, now() + interval '1 hour')", (digest(t2),))
            reissued.set()
            deleting.wait()
            time.sleep(0.3)  # commit while the completion's DELETE waits on the old row

    th = threading.Thread(target=reissue)
    th.start()
    reissued.wait()
    with psycopg.connect(dsn) as c, c.transaction():
        ok = c.execute("SELECT 1 FROM wp004_probe.old_token WHERE token_sha256 = %s", (digest(t1),)).fetchone()
        if ok:
            c.execute("INSERT INTO wp004_probe.old_completion DEFAULT VALUES")
            deleting.set()
            c.execute("DELETE FROM wp004_probe.old_token")
            c.execute("INSERT INTO wp004_probe.account (username, is_admin) VALUES ('admin', true)")
    th.join()
    with psycopg.connect(dsn) as c:
        orphans = c.execute("SELECT count(*) FROM wp004_probe.old_token WHERE expires_at > now()").fetchone()[0]
    admins = snapshot(dsn)[3]
    anomaly = admins == 1 and orphans == 1
    return anomaly, f"completed with admins={admins}; unexpired setup token left: {orphans}"


def rollback_case(dsn: str) -> tuple[bool, str]:
    reset(dsn)
    t1 = secrets.token_urlsafe(32)
    v1 = issue(dsn, t1)
    out = complete(dsn, t1, v1, "admin", fail_after_account=True)
    state, ver, _, admins = snapshot(dsn)
    still = begin_setup(dsn, t1)
    again = complete(dsn, t1, v1, "admin")
    _, _, dig2, admins2 = snapshot(dsn)
    ok = (
        out == "failed"
        and state == "open"
        and admins == 0
        and ver == v1
        and still == v1
        and again == "enrolled"
        and admins2 == 1
        and dig2 is None
    )
    return ok, (
        f"failed completion: state={state} admins={admins} token still valid={still == v1}; "
        f"retry={again} admins={admins2}"
    )


def main() -> int:
    dsn = sys.argv[1]
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    rnd = random.Random(20261220)  # noqa: S311 - schedule of sleeps and choices only; tokens use secrets
    ok_all = True
    completed = 0
    for r in range(rounds):
        ok, summary = random_round(dsn, rnd)
        ok_all &= ok
        completed += summary.startswith("state=completed")
        print(f"{'PASS' if ok else 'FAIL'} round {r + 1}: {summary}")
    print(f"rounds ending completed: {completed}/{rounds}")
    for name, fn, expect_anomaly in (
        ("design (a) superseded context", design_interleaving_a, False),
        ("design (b) reissue during completion", design_interleaving_b, False),
        ("design failure rollback", rollback_case, False),
        ("control DEV-040 (a) superseded token accepted", old_interleaving_a, True),
        ("control DEV-040 (b) orphaned valid setup token", old_interleaving_b, True),
    ):
        ok, summary = fn(dsn)
        verdict = "PASS" if ok else "FAIL"
        if expect_anomaly:
            verdict = "PASS (anomaly reproduced)" if ok else "FAIL (control did not reproduce)"
        ok_all &= ok
        print(f"{verdict} {name}: {summary}")
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA wp004_probe CASCADE")
    print("enrolment lifecycle probe:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
