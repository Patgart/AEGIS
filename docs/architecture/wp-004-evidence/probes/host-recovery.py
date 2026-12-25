# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable WP-004 design probe for F-046 (COORD-20261220-PO-010): operator recovery that
completes on the trusted host, independent of the browser route, the proxy and the source policy.

Not product code. Models ADR-034 r3 D9 with PostgreSQL and the standard library:

- Host completion (`aegisctl identity recover <user>` in the design): an interactive host command
  on the operator's terminal. It reads the new password with echo off (never argv, environment,
  history or logs), shows a new TOTP secret once, requires one code from it, generates new
  recovery codes, and then commits ONE transaction: lock the account row, replace password,
  TOTP and recovery codes, bump the credential version, delete every session and pending
  second-factor context of the account, record an event. The revocation point is that commit.
  If the command stops before the commit, nothing changes and the outcome is recorded.
- Web sign-in creates a session only if the credential version it verified is still current
  (row lock), so an in-flight sign-in that verified old credentials cannot outlive recovery.
- Policy repair (`aegisctl configure`) is a validated host change; it never adds a bypass:
  wildcard relay trust or source ranges are refused.
- Key ring loss: TOTP checks fail closed. `keyring reset` (host) creates a new ring, revokes all
  sessions and marks every account for re-enrolment; host completion re-enrols each account.

Sealing here is a STAND-IN (HMAC-SHA256 keystream + tag from the standard library), not K1.
K1 itself is evidenced by k1-probe/ and k1-image/. Password hashing is PBKDF2-HMAC-SHA256 from
hashlib with a reduced iteration count (speed); the product uses Django's PBKDF2 hasher.

Cases: R1 relay identity unavailable; R2 source address denied; R3 lost authenticator;
R4 key ring unavailable; R5 recovery aborted before commit; R6 in-flight sign-in races recovery;
R7 secret hygiene of the host command under a pseudo-terminal.

Usage: python3 -I host-recovery.py <libpq DSN of a disposable database>
       (the script re-executes itself as the host command: host-recovery.py --host-command <user>)
Synthetic data only. Drops and recreates schema ``wp004_rec`` (a literal in every statement).
"""

from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import pty
import secrets
import select
import shutil
import struct
import sys
import tempfile
import threading
import time

import psycopg

ITER = 2000  # probe only
PEPPER = b"probe-only-recovery-code-key"


# ---------- primitives (stand-ins, see module docstring) ----------


def pw_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITER)
    return f"pbkdf2_sha256${ITER}${salt.hex()}${dk.hex()}"


def pw_check(password: str, stored: str) -> bool:
    _, it, salt, dk = stored.split("$")
    cand = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it))
    return hmac.compare_digest(cand.hex(), dk)


def totp(secret: bytes, t: float | None = None, step: int = 30) -> str:
    counter = int((time.time() if t is None else t) // step)
    mac = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = mac[-1] & 0x0F
    return f"{(struct.unpack('>I', mac[o : o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


class KeyRing:
    """Directory outside the database: key-<id> files and a 'current' pointer (mode 0600)."""

    def __init__(self, path: str) -> None:
        self.path = path

    def available(self) -> bool:
        return os.path.exists(os.path.join(self.path, "current"))

    def create(self) -> str:
        os.makedirs(self.path, mode=0o700, exist_ok=True)
        kid = secrets.token_hex(4)
        self._write(f"key-{kid}", secrets.token_bytes(32))
        self._write("current", kid.encode())
        return kid

    def _write(self, name: str, data: bytes) -> None:
        fd = os.open(os.path.join(self.path, name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)

    def _key(self, kid: str) -> bytes:
        with open(os.path.join(self.path, f"key-{kid}"), "rb") as f:
            return f.read()

    def seal(self, secret: bytes, aad: str) -> tuple[str, str]:
        with open(os.path.join(self.path, "current"), "rb") as f:
            kid = f.read().decode()
        k = self._key(kid)
        nonce = secrets.token_bytes(16)
        stream = hmac.new(k, b"enc" + nonce, hashlib.sha256).digest()
        ct = bytes(a ^ b for a, b in zip(secret, stream, strict=False))
        tag = hmac.new(k, b"tag" + nonce + ct + aad.encode(), hashlib.sha256).digest()
        return kid, base64.b64encode(nonce + ct + tag).decode()

    def open(self, kid: str, blob: str, aad: str) -> bytes:
        k = self._key(kid)  # raises if the ring or the key is unavailable: fail closed
        raw = base64.b64decode(blob)
        nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
        if not hmac.compare_digest(tag, hmac.new(k, b"tag" + nonce + ct + aad.encode(), hashlib.sha256).digest()):
            raise ValueError("sealed secret does not verify")
        stream = hmac.new(k, b"enc" + nonce, hashlib.sha256).digest()
        return bytes(a ^ b for a, b in zip(ct, stream, strict=False))


def code_digest(code: str) -> str:
    return hmac.new(PEPPER, code.encode(), hashlib.sha256).hexdigest()


# ---------- database ----------


def reset(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS wp004_rec CASCADE")
        c.execute("CREATE SCHEMA wp004_rec")
        c.execute(
            """CREATE TABLE wp004_rec.account (
                 id serial PRIMARY KEY, username text UNIQUE NOT NULL, password text NOT NULL,
                 totp_key_id text, totp_sealed text, needs_reenrolment boolean NOT NULL DEFAULT false,
                 credential_version integer NOT NULL DEFAULT 1)"""
        )
        c.execute(
            """CREATE TABLE wp004_rec.recovery_code (
                 account_id integer NOT NULL REFERENCES wp004_rec.account, digest char(64) NOT NULL,
                 used boolean NOT NULL DEFAULT false, PRIMARY KEY (account_id, digest))"""
        )
        c.execute(
            """CREATE TABLE wp004_rec.session (
                 id text PRIMARY KEY, account_id integer NOT NULL REFERENCES wp004_rec.account,
                 credential_version integer NOT NULL)"""
        )
        c.execute(
            """CREATE TABLE wp004_rec.pending_mfa (
                 id serial PRIMARY KEY, account_id integer NOT NULL REFERENCES wp004_rec.account)"""
        )
        c.execute(
            """CREATE TABLE wp004_rec.event (
                 id serial PRIMARY KEY, kind text NOT NULL, account text, detail jsonb NOT NULL)"""
        )


def event(c: psycopg.Connection, kind: str, account: str | None, **detail: object) -> None:
    c.execute(
        "INSERT INTO wp004_rec.event (kind, account, detail) VALUES (%s, %s, %s)",
        (kind, account, json.dumps(detail)),
    )


def create_account(dsn: str, ring: KeyRing, name: str, password: str) -> tuple[bytes, list[str]]:
    secret = secrets.token_bytes(20)
    kid, blob = ring.seal(secret, f"totp:{name}")
    codes = [secrets.token_hex(5) for _ in range(10)]
    with psycopg.connect(dsn, autocommit=True) as c, c.transaction():
        aid = c.execute(
            "INSERT INTO wp004_rec.account (username, password, totp_key_id, totp_sealed) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (name, pw_hash(password), kid, blob),
        ).fetchone()[0]
        for code in codes:
            c.execute("INSERT INTO wp004_rec.recovery_code VALUES (%s, %s)", (aid, code_digest(code)))
    return secret, codes


# ---------- web path (model of the browser route behind Caddy) ----------


class Policy:
    def __init__(self, mode: str = "integrated", relay_attested: bool = True, admin_cidrs: list[str] | None = None):
        self.mode = mode
        self.relay_attested = relay_attested
        self.admin_cidrs = admin_cidrs or []


def web_sign_in(
    dsn: str,
    ring: KeyRing,
    policy: Policy,
    client: str,
    name: str,
    password: str,
    code: str,
    *,
    recovery_code: str | None = None,
    pause: threading.Event | None = None,
    resume: threading.Event | None = None,
) -> str:
    if policy.mode == "relay" and not policy.relay_attested:
        return "refused: identity-unavailable (relay client address not attested)"
    if policy.admin_cidrs and not any(
        ipaddress.ip_address(client) in ipaddress.ip_network(n) for n in policy.admin_cidrs
    ):
        return "refused: source-denied"
    with psycopg.connect(dsn, autocommit=True) as c:
        row = c.execute(
            "SELECT id, password, totp_key_id, totp_sealed, needs_reenrolment, credential_version "
            "FROM wp004_rec.account WHERE username = %s",
            (name,),
        ).fetchone()
        if row is None or not pw_check(password, row[1]):
            return "refused: invalid-credentials"
        aid, _, kid, blob, reenrol, version = row
        if reenrol:
            return "refused: identity-unavailable (second factor must be re-enrolled on the host)"
        if recovery_code is not None:
            used = c.execute(
                "UPDATE wp004_rec.recovery_code SET used = true WHERE account_id = %s AND digest = %s "
                "AND NOT used RETURNING 1",
                (aid, code_digest(recovery_code)),
            ).fetchone()
            if not used:
                return "refused: invalid-credentials"
        else:
            try:
                secret = ring.open(kid, blob, f"totp:{name}")
            except (OSError, ValueError):
                return "refused: identity-unavailable (key ring)"  # fail closed, no password-only fallback
            if not hmac.compare_digest(totp(secret), code):
                return "refused: invalid-credentials"
        if pause is not None:
            pause.set()
            resume.wait(10)
        with c.transaction():
            current = c.execute(
                "SELECT credential_version FROM wp004_rec.account WHERE id = %s FOR SHARE", (aid,)
            ).fetchone()[0]
            if current != version:
                return "refused: credentials changed during sign-in"
            sid = secrets.token_hex(16)
            c.execute("INSERT INTO wp004_rec.session VALUES (%s, %s, %s)", (sid, aid, version))
        return "session"


def sessions(dsn: str, name: str) -> int:
    with psycopg.connect(dsn, autocommit=True) as c:
        return c.execute(
            "SELECT count(*) FROM wp004_rec.session s JOIN wp004_rec.account a ON a.id = s.account_id "
            "WHERE a.username = %s",
            (name,),
        ).fetchone()[0]


# ---------- host side ----------


def repair_policy(policy: Policy, *, relay_cidrs: list[str] | None = None, admin_cidrs: list[str] | None = None) -> str:
    """Model of `aegisctl configure` validation: corrections only, never a wildcard."""
    for n in (relay_cidrs or []) + (admin_cidrs or []):
        net = ipaddress.ip_network(n, strict=True)
        if net.prefixlen == 0:
            return f"refused: {n} would trust or admit every address"
    if relay_cidrs is not None:
        policy.relay_attested = True  # the installer re-attests after validating the relay ranges
    if admin_cidrs is not None:
        policy.admin_cidrs = admin_cidrs
    return "applied"


def keyring_reset(dsn: str, ring: KeyRing) -> None:
    """Host: new key ring; old sealed secrets become unusable; every session revoked."""
    ring.create()
    with psycopg.connect(dsn, autocommit=True) as c, c.transaction():
        c.execute("LOCK TABLE wp004_rec.account IN SHARE ROW EXCLUSIVE MODE")
        c.execute(
            "UPDATE wp004_rec.account SET needs_reenrolment = true, totp_key_id = NULL, totp_sealed = NULL, "
            "credential_version = credential_version + 1"
        )
        c.execute("DELETE FROM wp004_rec.session")
        c.execute("DELETE FROM wp004_rec.pending_mfa")
        event(c, "keyring-reset", None)


def host_command(user: str) -> int:
    """The interactive host command. DSN and key ring path come from the probe's environment
    (the product command runs inside the app container with its existing secret files)."""
    dsn = os.environ["PROBE_DSN"]
    ring = KeyRing(os.environ["PROBE_RING"])
    pw1 = getpass.getpass("New password: ")
    pw2 = getpass.getpass("Repeat: ")
    if pw1 != pw2 or len(pw1) < 12:
        print("outcome: not changed (passwords differ or too short)")
        return 3
    secret = secrets.token_bytes(20)
    print("Scan this secret now; it is shown once:")
    print("otpauth://totp/AEGIS:" + user + "?secret=" + base64.b32encode(secret).decode().rstrip("="))
    sys.stdout.flush()
    code = input("Code from the authenticator: ").strip()
    if not hmac.compare_digest(totp(secret), code):
        print("outcome: not changed (code did not verify)")
        return 3
    codes = [secrets.token_hex(5) for _ in range(10)]
    if not ring.available():
        ring.create()
    kid, blob = ring.seal(secret, f"totp:{user}")
    with psycopg.connect(dsn, autocommit=True) as c:
        try:
            with c.transaction():
                row = c.execute("SELECT id FROM wp004_rec.account WHERE username = %s FOR UPDATE", (user,)).fetchone()
                if row is None:
                    raise LookupError("no such account")
                aid = row[0]
                c.execute(
                    "UPDATE wp004_rec.account SET password = %s, totp_key_id = %s, totp_sealed = %s, "
                    "needs_reenrolment = false, credential_version = credential_version + 1 WHERE id = %s",
                    (pw_hash(pw1), kid, blob, aid),
                )
                c.execute("DELETE FROM wp004_rec.recovery_code WHERE account_id = %s", (aid,))
                for rc in codes:
                    c.execute("INSERT INTO wp004_rec.recovery_code VALUES (%s, %s)", (aid, code_digest(rc)))
                revoked = c.execute(
                    "DELETE FROM wp004_rec.session WHERE account_id = %s RETURNING 1", (aid,)
                ).fetchall()
                c.execute("DELETE FROM wp004_rec.pending_mfa WHERE account_id = %s", (aid,))
                if os.environ.get("PROBE_FAIL_BEFORE_COMMIT"):
                    raise RuntimeError("injected failure before commit")
                event(c, "host-recovery-completed", user, sessions_revoked=len(revoked))
        except Exception as exc:  # every failure leaves the account unchanged
            event(c, "host-recovery-aborted", user, reason=type(exc).__name__)
            print("outcome: not changed (" + type(exc).__name__ + "); sessions and credentials unchanged")
            return 4
    print("outcome: recovered; sessions revoked at commit:", len(revoked))
    print("New recovery codes (shown once):", " ".join(codes))
    return 0


def run_host_command(dsn: str, ring_path: str, user: str, password: str, *, fail: bool = False) -> dict:
    """Drive the host command on a pseudo-terminal; observe argv, environment and transcript."""
    env = {"PROBE_DSN": dsn, "PROBE_RING": ring_path, "PATH": os.environ.get("PATH", "/usr/bin")}
    if fail:
        env["PROBE_FAIL_BEFORE_COMMIT"] = "1"
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, "-I", os.path.abspath(__file__), "--host-command", user], env)  # noqa: S606 - fixed argv, no shell
    transcript = b""
    seen = {"argv": "", "environ": ""}
    sent = set()

    def feed(prompt: bytes, data: str) -> None:
        if prompt in transcript and prompt not in sent:
            sent.add(prompt)
            os.write(fd, data.encode() + b"\n")

    deadline = time.time() + 20
    secret = None
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            transcript += chunk
        if not seen["argv"]:
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    seen["argv"] = f.read().decode(errors="replace")
                with open(f"/proc/{pid}/environ", "rb") as f:
                    seen["environ"] = f.read().decode(errors="replace")
            except OSError:
                pass
        feed(b"New password: ", password)
        feed(b"Repeat: ", password)
        if secret is None and b"secret=" in transcript and b"\n" in transcript.split(b"secret=", 1)[1]:
            b32 = transcript.split(b"secret=", 1)[1].split(b"\r", 1)[0].split(b"\n", 1)[0].decode()
            secret = base64.b32decode(b32 + "=" * (-len(b32) % 8))
        if secret is not None:
            feed(b"Code from the authenticator: ", totp(secret))
    _, status = os.waitpid(pid, 0)
    text = transcript.decode(errors="replace")
    codes = text.split("New recovery codes (shown once):", 1)[1].split() if "New recovery codes" in text else []
    return {
        "exit": os.waitstatus_to_exitcode(status),
        "transcript": text,
        "secret": secret,
        "codes": codes,
        **seen,
    }


# ---------- cases ----------


def main(dsn: str) -> int:
    tmp = tempfile.mkdtemp(prefix="wp004-rec-")
    ring = KeyRing(os.path.join(tmp, "ring"))
    results: list[tuple[bool, str]] = []
    old_pw, new_pw = "old-passphrase-probe-1", "new-passphrase-probe-2"
    try:
        # R1: relay identity unavailable
        reset(dsn)
        ring.create()
        old_secret, _ = create_account(dsn, ring, "admin", old_pw)
        pol = Policy(mode="relay", relay_attested=False)
        before = web_sign_in(dsn, ring, pol, "192.0.2.10", "admin", old_pw, totp(old_secret))
        h = run_host_command(dsn, ring.path, "admin", new_pw)
        wildcard = repair_policy(Policy(mode="relay", relay_attested=False), relay_cidrs=["0.0.0.0/0"])
        still = web_sign_in(dsn, ring, pol, "192.0.2.10", "admin", new_pw, totp(h["secret"] or b"x"))
        fixed = repair_policy(pol, relay_cidrs=["172.30.0.10/32"])
        after = web_sign_in(dsn, ring, pol, "192.0.2.10", "admin", new_pw, totp(h["secret"] or b"x"))
        ok = (
            before.startswith("refused: identity-unavailable")
            and h["exit"] == 0
            and still.startswith("refused: identity-unavailable")
            and wildcard.startswith("refused")
            and fixed == "applied"
            and after == "session"
        )
        results.append(
            (
                ok,
                f"R1 relay identity unavailable: web before={before!r}; host completion exit={h['exit']}; "
                f"web still refused before repair={still!r}; wildcard relay repair={wildcard!r}; "
                f"validated repair={fixed!r}; web after repair={after!r}",
            )
        )

        # R2: source address denied by the admin source policy
        reset(dsn)
        old_secret, _ = create_account(dsn, ring, "admin", old_pw)
        pol = Policy(admin_cidrs=["10.20.0.0/24"])
        before = web_sign_in(dsn, ring, pol, "192.0.2.10", "admin", old_pw, totp(old_secret))
        h = run_host_command(dsn, ring.path, "admin", new_pw)
        wildcard = repair_policy(pol, admin_cidrs=["0.0.0.0/0"])
        fixed = repair_policy(pol, admin_cidrs=["10.20.0.0/24", "192.0.2.10/32"])
        after = web_sign_in(dsn, ring, pol, "192.0.2.10", "admin", new_pw, totp(h["secret"] or b"x"))
        other = web_sign_in(dsn, ring, pol, "198.51.100.7", "admin", new_pw, totp(h["secret"] or b"x"))
        ok = (
            before == "refused: source-denied"
            and h["exit"] == 0
            and wildcard.startswith("refused")
            and fixed == "applied"
            and after == "session"
            and other == "refused: source-denied"
        )
        results.append(
            (
                ok,
                f"R2 source denied: web before={before!r}; host completion exit={h['exit']}; "
                f"wildcard source repair={wildcard!r}; operator /32 added={fixed!r}; web from operator={after!r}; "
                f"web from another address={other!r}",
            )
        )

        # R3: lost authenticator, with live sessions and unused recovery codes
        reset(dsn)
        old_secret, old_codes = create_account(dsn, ring, "admin", old_pw)
        open_pol = Policy()
        s1 = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", old_pw, totp(old_secret))
        s2 = web_sign_in(dsn, ring, open_pol, "192.0.2.11", "admin", old_pw, totp(old_secret))
        live = sessions(dsn, "admin")
        h = run_host_command(dsn, ring.path, "admin", new_pw)
        after_sessions = sessions(dsn, "admin")
        old_code = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", new_pw, totp(old_secret))
        old_rc = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", new_pw, "", recovery_code=old_codes[0])
        new_rc = web_sign_in(
            dsn, ring, open_pol, "192.0.2.10", "admin", new_pw, "", recovery_code=(h["codes"] or ["x"])[0]
        )
        ok = (
            s1 == s2 == "session"
            and live == 2
            and h["exit"] == 0
            and after_sessions == 0
            and old_code == "refused: invalid-credentials"
            and old_rc == "refused: invalid-credentials"
            and new_rc == "session"
            and len(h["codes"]) == 10
        )
        results.append(
            (
                ok,
                f"R3 lost authenticator: sessions before={live}; host completion exit={h['exit']}; "
                f"sessions after commit={after_sessions}; old TOTP={old_code!r}; old recovery code={old_rc!r}; "
                f"new recovery code={new_rc!r} ({len(h['codes'])} issued)",
            )
        )

        # R4: key ring unavailable
        reset(dsn)
        a_secret, _ = create_account(dsn, ring, "admin", old_pw)
        o_secret, _ = create_account(dsn, ring, "operator2", old_pw)
        web_sign_in(dsn, ring, open_pol, "192.0.2.10", "operator2", old_pw, totp(o_secret))
        shutil.rmtree(ring.path)
        lost = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", old_pw, totp(a_secret))
        keyring_reset(dsn, ring)
        revoked_all = sessions(dsn, "operator2")
        not_reenrolled = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "operator2", old_pw, totp(o_secret))
        h = run_host_command(dsn, ring.path, "admin", new_pw)
        after = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", new_pw, totp(h["secret"] or b"x"))
        ok = (
            lost == "refused: identity-unavailable (key ring)"
            and revoked_all == 0
            and not_reenrolled.startswith("refused: identity-unavailable (second factor must be re-enrolled")
            and h["exit"] == 0
            and after == "session"
        )
        results.append(
            (
                ok,
                f"R4 key ring unavailable: web={lost!r} (no password-only fallback); after host keyring reset "
                f"sessions of other accounts={revoked_all}; account not yet re-enrolled={not_reenrolled!r}; "
                f"host completion exit={h['exit']}; web after={after!r}",
            )
        )

        # R5: recovery aborted before commit
        reset(dsn)
        old_secret, _ = create_account(dsn, ring, "admin", old_pw)
        web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", old_pw, totp(old_secret))
        h = run_host_command(dsn, ring.path, "admin", new_pw, fail=True)
        kept_sessions = sessions(dsn, "admin")
        old_still = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", old_pw, totp(old_secret))
        new_refused = web_sign_in(dsn, ring, open_pol, "192.0.2.10", "admin", new_pw, totp(old_secret))
        with psycopg.connect(dsn, autocommit=True) as c:
            ev = [r[0] for r in c.execute("SELECT kind FROM wp004_rec.event ORDER BY id").fetchall()]
        ok = (
            h["exit"] == 4
            and "outcome: not changed" in h["transcript"]
            and kept_sessions == 1
            and old_still == "session"
            and new_refused == "refused: invalid-credentials"
            and ev == ["host-recovery-aborted"]
        )
        results.append(
            (
                ok,
                f"R5 aborted before commit: exit={h['exit']}; sessions kept={kept_sessions}; old credentials="
                f"{old_still!r}; new password={new_refused!r}; events={ev}",
            )
        )

        # R6: an in-flight sign-in that verified the old credentials races the recovery commit
        reset(dsn)
        old_secret, _ = create_account(dsn, ring, "admin", old_pw)
        pause, resume = threading.Event(), threading.Event()
        out: dict[str, str] = {}
        t = threading.Thread(
            target=lambda: out.update(
                r=web_sign_in(
                    dsn, ring, open_pol, "192.0.2.10", "admin", old_pw, totp(old_secret), pause=pause, resume=resume
                )
            )
        )
        t.start()
        pause.wait(10)
        h = run_host_command(dsn, ring.path, "admin", new_pw)
        resume.set()
        t.join()
        ok = (
            h["exit"] == 0
            and out.get("r") == "refused: credentials changed during sign-in"
            and sessions(dsn, "admin") == 0
        )
        results.append(
            (
                ok,
                f"R6 race: sign-in verified old credentials, then recovery committed (exit={h['exit']}); "
                f"the paused sign-in then got {out.get('r')!r}; sessions={sessions(dsn, 'admin')}",
            )
        )

        # R7: secret hygiene of the host command (uses the R6 run and one more)
        h = run_host_command(dsn, ring.path, "admin", "third-passphrase-probe-3")
        b32 = base64.b32encode(h["secret"] or b"").decode().rstrip("=")
        with psycopg.connect(dsn, autocommit=True) as c:
            dump = json.dumps(
                [
                    c.execute("SELECT row_to_json(a)::text FROM wp004_rec.account a").fetchall(),
                    c.execute("SELECT row_to_json(r)::text FROM wp004_rec.recovery_code r").fetchall(),
                    c.execute("SELECT row_to_json(e)::text FROM wp004_rec.event e").fetchall(),
                ]
            )
        pw = "third-passphrase-probe-3"
        checks = {
            "password not in argv": pw not in h["argv"],
            "password not in environment": pw not in h["environ"],
            "password not echoed": pw not in h["transcript"],
            "password not in database or events": pw not in dump,
            "TOTP secret not in database in clear": b32 not in dump and (h["secret"] or b"").hex() not in dump,
            "recovery codes not in database in clear": not any(rc in dump for rc in h["codes"]),
            "argv observed": "--host-command" in h["argv"],
        }
        results.append(
            (
                h["exit"] == 0 and all(checks.values()),
                "R7 secret hygiene: " + "; ".join(f"{k}={v}" for k, v in checks.items()),
            )
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute("DROP SCHEMA IF EXISTS wp004_rec CASCADE")
    for ok, msg in results:
        print(("PASS " if ok else "FAIL ") + msg)
    verdict = len(results) == 7 and all(ok for ok, _ in results)
    print("host recovery probe: " + ("PASS" if verdict else "FAIL"))
    return 0 if verdict else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--host-command":
        sys.exit(host_command(sys.argv[2]))
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
