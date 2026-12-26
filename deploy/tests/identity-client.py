# SPDX-License-Identifier: AGPL-3.0-only
"""TEST CLIENT (COORD-20261225-PO-004): the identity operations of the revision 6 draft over real
HTTPS against a disposable installation of the test-only identity release ``fidentity``.

python3 identity-client.py <connect-host> <port> <ca-file> <scenario> --state DIR [options]

Every request opens a new TLS connection with full chain and host-name verification for
``aegis.test`` (no verification is turned off) and is recorded twice:

- ``DIR/observations.jsonl`` (mode 0600, private to the suite): status, the contract-relevant
  headers, cookie names and attributes and the complete JSON body, for the parity check
  (``identity-parity.py``) and the canary scans; never printed or uploaded;
- stdout: the same observation with every secret value replaced (setup token, password, codes,
  TOTP secrets and URIs, recovery codes, CSRF tokens; cookie values only as a short SHA-256), so
  the suite log holds synthetic identifiers only.

Secrets the scenarios create or learn (passwords, TOTP secrets, recovery codes, cookie values)
are kept in ``DIR/secrets.json`` (0600) for later scenarios and for the canary scans of logs and
database dumps. All data is synthetic. Standard library only (runs in the app image's Python).

Scenarios (each checks its own expectations and exits 1 when one fails):
  preauth --expect-setup open|closed       getApiMeta, getAuthCsrf, getSetupState
  setup-refusals                           verifySetupToken/completeSetup refusals and precedence
  setup-contexts --n N                     N sessions each holding a verified setup context
  setup-race                               the N contexts complete concurrently: exactly one 201
  setup-single                             one context, one completion (relay installation)
  after-setup                              setup closed: 404, old token refused
  lifecycle                                sessions, rotation, TOTP re-enrolment, revocation, sign-out
  probe --jar NAME --expect CODE --n K     K x getCurrentSession with a stored session
  sign-out --jar NAME                      deleteSession with a stored session
  throttle-account --user U --n N          sequential sign-in attempts for one unknown account
  throttle-address --n N                   sequential attempts for N different unknown accounts
  throttle-concurrent --user U --n N       N concurrent attempts for one unknown account
  context-race --n N                       N concurrent wrong codes on one password-verified context
  recovery-code                            sign-in with a recovery code, restricted session, re-enrolment
  spoof                                    sign-in attempt with forged forwarding headers
  source --expect allowed|denied           a sign-in attempt and a session read under the source policy
  unavailable                              every identity operation while identity is unavailable
  login-csrf                               cross-site sign-in attempts (login CSRF) are refused
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import http.client
import json
import os
import secrets
import socket
import ssl
import struct
import sys
import threading
import time
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

HOST = "aegis.test"
ADMIN = {"username": "admin-synthetic", "display_name": "Synthetic Administrator"}
SECRET_FIELDS = {"csrf_token", "secret", "uri", "token", "password", "totp_code", "recovery_code"}
SECRET_LISTS = {"recovery_codes"}
RECORDED_HEADERS = (
    "content-type",
    "cache-control",
    "www-authenticate",
    "retry-after",
    "x-request-id",
    "location",
    "vary",
    "strict-transport-security",
    "server",
    "access-control-allow-origin",
)
LOCK = threading.Lock()
FAILURES: list[str] = []


# --- TOTP (RFC 6238, the client side of the authenticator) -------------------------------------


def b32(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def hotp(key: bytes, counter: int) -> str:
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def step_now() -> int:
    return int(time.time()) // 30


class Authenticator:
    """One TOTP device: never reuses a step it has already used (the server refuses replay),
    waits for the next step when the window (current step +1) is used up."""

    def __init__(self, secret: str, last: int | None = None) -> None:
        self.secret = secret
        self.last = last

    def code(self) -> str:
        while True:
            now = step_now()
            # The server accepts its own step -1 to +1. A code of step now-1 sent in the last
            # seconds of the step can reach a server already in now+1 (seen on arm64 CI, W setup
            # at hh:mm:59.98): near the boundary start from the current step instead.
            low = now - 1 if time.time() % 30 < 25 else now
            step = low if self.last is None else max(low, self.last + 1)
            if step <= now + 1:
                self.last = step
                return hotp(b32(self.secret), step)
            time.sleep(30 - time.time() % 30 + 0.2)


# --- HTTPS ----------------------------------------------------------------------------------


class Conn(http.client.HTTPSConnection):
    """Connects to connect_host but verifies and sends SNI for aegis.test."""

    def __init__(self, connect_host: str, port: int, context: ssl.SSLContext, source: str | None) -> None:
        super().__init__(HOST, port, context=context, timeout=30)
        self.connect_host = connect_host
        self.source = (source, 0) if source else None
        self.local: str | None = None

    def connect(self) -> None:
        raw = socket.create_connection((self.connect_host, self.port), self.timeout, self.source)
        self.local = raw.getsockname()[0]
        self.sock = self._context.wrap_socket(raw, server_hostname=HOST)  # type: ignore[attr-defined]


def short(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()[:8]


def redact(value: Any, key: str = "") -> Any:
    if key in SECRET_LISTS and isinstance(value, list):
        return [f"<redacted {len(v)} chars>" for v in value]
    if key in SECRET_FIELDS and isinstance(value, str):
        return f"<redacted {len(value)} chars>"
    if isinstance(value, dict):
        return {k: redact(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


class Client:
    """A browser-like session: one cookie jar, a CSRF token fetched through getAuthCsrf."""

    def __init__(self, ctx: Context, name: str, jar: dict[str, str] | None = None) -> None:
        self.ctx = ctx
        self.name = name
        self.jar: dict[str, str] = dict(jar or {})
        self.csrf: str | None = None
        self.csrf_cookie: str | None = None

    def send(
        self,
        case: str,
        method: str,
        path: str,
        body: Any = None,
        *,
        csrf: bool = True,
        origin: str | bool | None = True,
        referer: str | None = None,
        headers: dict[str, str] | None = None,
        content_type: str = "application/json",
        raw: bytes | None = None,
    ) -> dict[str, Any]:
        hdrs = {"Accept": "application/json", "User-Agent": "aegis-identity-test-client/1"}
        if method not in ("GET", "HEAD") and csrf:
            self.ensure_csrf(case)
            if self.csrf:
                hdrs["X-CSRFToken"] = self.csrf
        if method not in ("GET", "HEAD") and origin is True:
            hdrs["Origin"] = self.ctx.origin
        elif isinstance(origin, str):
            hdrs["Origin"] = origin
        if referer:
            hdrs["Referer"] = referer
        if self.jar:
            hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
        data = raw
        if data is None and body is not None:
            data = json.dumps(body).encode()
        if data is not None:
            hdrs["Content-Type"] = content_type
        hdrs.update(headers or {})
        conn = Conn(self.ctx.host, self.ctx.port, self.ctx.tls, self.ctx.source)
        if self.ctx.cert:
            conn._context.load_cert_chain(self.ctx.cert, self.ctx.key)  # type: ignore[attr-defined]
        started = time.time()
        conn.request(method, path, body=data, headers=hdrs)
        r = conn.getresponse()
        payload = r.read()
        elapsed = time.time() - started
        conn.close()
        cookies = []
        for name, value in r.getheaders():
            if name.lower() != "set-cookie":
                continue
            parsed: SimpleCookie[str] = SimpleCookie()
            parsed.load(value)
            for morsel in parsed.values():
                attrs = {
                    k: (morsel[k] if morsel[k] != "" else False)
                    for k in ("path", "domain", "max-age", "expires", "samesite")
                }
                low = value.lower()
                attrs["secure"] = "; secure" in low
                attrs["httponly"] = "; httponly" in low
                deleted = morsel.value in ("", '""') or str(morsel["max-age"]) == "0"
                cookies.append({"name": morsel.key, "value": morsel.value, "deleted": deleted, **attrs})
                if deleted:
                    self.jar.pop(morsel.key, None)
                else:
                    self.jar[morsel.key] = morsel.value
        try:
            parsed_body: Any = json.loads(payload) if payload else None
        except ValueError:
            parsed_body = {"<non-json>": payload[:200].decode("utf-8", "replace")}
        headers_out = {h: r.getheader(h) for h in RECORDED_HEADERS if r.getheader(h) is not None}
        obs = {
            "scenario": self.ctx.scenario,
            "case": case,
            "client": self.name,
            "method": method,
            "path": path,
            "status": r.status,
            "headers": headers_out,
            "cookies": cookies,
            "body": parsed_body,
            "elapsed_ms": round(elapsed * 1000),
            "local": conn.local,
            "sent": {
                k: v
                for k, v in hdrs.items()
                if k
                in (
                    "Origin",
                    "Referer",
                    "Sec-Fetch-Site",
                    "X-Forwarded-For",
                    "X-Aegis-Client-Ip",
                    "Forwarded",
                    "X-Real-IP",
                    "Content-Type",
                )
            },
            "at": round(started, 3),
        }
        self.ctx.record(obs)
        return obs

    def ensure_csrf(self, case: str) -> None:
        cookie = self.jar.get("csrftoken")
        if self.csrf is None or cookie != self.csrf_cookie:
            got = self.send(case + "/csrf", "GET", "/api/v1/auth/csrf")
            self.csrf = (got["body"] or {}).get("csrf_token")
            self.csrf_cookie = self.jar.get("csrftoken")

    def session_cookie(self) -> str | None:
        return self.jar.get("__Host-aegis_session")


class Context:
    def __init__(self, args: argparse.Namespace) -> None:
        self.host = args.host
        self.port = args.port
        self.source = args.source
        self.cert = args.cert
        self.key = args.key
        self.scenario = args.scenario
        self.origin = args.origin or (f"https://{HOST}" if args.port == 443 else f"https://{HOST}:{args.port}")
        self.state = Path(args.state)
        self.tls = ssl.create_default_context(cafile=args.ca)
        # Full chain and host-name verification stay on. Only Python's additional strict RFC 5280
        # profile check is relaxed: the suite's synthetic server CA carries no keyUsage extension.
        self.tls.verify_flags &= ~ssl.VERIFY_X509_STRICT
        self.state.mkdir(mode=0o700, exist_ok=True)
        self.obs_path = self.state / "observations.jsonl"
        self.secrets_path = self.state / "secrets.json"

    def record(self, obs: dict[str, Any]) -> None:
        line = json.dumps(obs, sort_keys=True)
        with LOCK:
            fd = os.open(self.obs_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a") as fh:
                fh.write(line + "\n")
            shown = dict(obs)
            shown["body"] = redact(obs["body"])
            shown["cookies"] = [{**c, "value": short(c["value"]) if c["value"] else ""} for c in obs["cookies"]]
            shown["sent"] = redact(obs["sent"])
            print(json.dumps(shown, sort_keys=True), flush=True)

    def secrets(self) -> dict[str, Any]:
        if not self.secrets_path.exists():
            return {}
        data: dict[str, Any] = json.loads(self.secrets_path.read_text())
        return data

    def save_secrets(self, data: dict[str, Any]) -> None:
        fd = os.open(self.secrets_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, sort_keys=True)

    def remember(self, **items: Any) -> None:
        with LOCK:
            data = self.secrets()
            data.update(items)
            self.save_secrets(data)

    def canary(self, value: str, kind: str) -> None:
        """Remember a secret value of this run (with its kind) for the canary scans."""
        with LOCK:
            data = self.secrets()
            known = data.setdefault("canaries", [])
            if value and len(value) >= 6 and not any(c["value"] == value for c in known):
                known.append({"kind": kind, "value": value})
            self.save_secrets(data)


def expect(label: str, condition: bool, detail: Any = "") -> bool:
    line = f"{'PASS' if condition else 'FAIL'} {label}" + (f": {detail}" if detail != "" and not condition else "")
    with LOCK:
        print(line, flush=True)
        if not condition:
            FAILURES.append(label)
    return condition


def code_of(obs: dict[str, Any]) -> str | None:
    body = obs.get("body")
    return body.get("code") if isinstance(body, dict) else None


def problem(obs: dict[str, Any], status: int, code: str, label: str) -> bool:
    return expect(
        f"{label}: {status} {code}",
        obs["status"] == status and code_of(obs) == code,
        f"got {obs['status']} {code_of(obs)}",
    )


def field_codes(obs: dict[str, Any]) -> list[str]:
    body = obs.get("body") or {}
    errors = body.get("errors") or body.get("invalid_params") or []
    return sorted(str(e.get("code")) for e in errors if isinstance(e, dict))


def token(ctx: Context) -> str:
    value = Path(ctx.state / "setup-token").read_text().strip()
    ctx.canary(value, "setup-token")
    return value


def jar_path(ctx: Context, name: str) -> Path:
    return ctx.state / f"jar-{name}.json"


def save_jar(ctx: Context, name: str, client: Client) -> None:
    fd = os.open(jar_path(ctx, name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(client.jar, fh)
    for name, value in client.jar.items():
        ctx.canary(value, "session-key" if name == "__Host-aegis_session" else "csrf-cookie")


def load_jar(ctx: Context, name: str) -> dict[str, str]:
    data: dict[str, str] = json.loads(jar_path(ctx, name).read_text())
    return data


# --- scenarios ----------------------------------------------------------------------------


def preauth(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, "preauth")
    meta = c.send("meta", "GET", "/api/v1/meta")
    expect(
        "getApiMeta 200 with the revision 5 body",
        meta["status"] == 200
        and meta["body"] == {"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []},
        meta["body"],
    )
    got = c.send("csrf", "GET", "/api/v1/auth/csrf")
    expect("getAuthCsrf 200 with a token", got["status"] == 200 and bool((got["body"] or {}).get("csrf_token")))
    expect("getAuthCsrf sets the csrftoken cookie", any(k["name"] == "csrftoken" for k in got["cookies"]))
    ctx.canary((got["body"] or {}).get("csrf_token", ""), "csrf-token")
    state = c.send("setup-state", "GET", "/api/v1/setup")
    if args.expect_setup == "open":
        expect("getSetupState 200 open", state["status"] == 200 and state["body"] == {"state": "open"}, state["body"])
    else:
        problem(state, 404, "setup-unavailable", "getSetupState after setup")
    head = c.send("setup-state-head", "HEAD", "/api/v1/setup")
    expect("HEAD getSetupState answers like GET without a body", head["status"] == state["status"])
    post = c.send("meta-post", "POST", "/api/v1/meta", {})
    expect("unsafe method on getApiMeta is refused (403 csrf before 405)", post["status"] in (403, 405), post["status"])
    unknown = c.send("unknown", "GET", "/api/v1/identity-not-a-route")
    expect("unknown API path 404", unknown["status"] == 404)


def setup_refusals(ctx: Context, args: argparse.Namespace) -> None:
    good = token(ctx)
    c = Client(ctx, "refusals")
    path = "/api/v1/setup/token"
    problem(
        c.send("no-csrf-header", "POST", path, {"token": good}, csrf=False),
        403,
        "csrf-failed",
        "verifySetupToken without X-CSRFToken",
    )
    problem(
        c.send("wrong-origin", "POST", path, {"token": good}, origin="https://evil.example"),
        403,
        "csrf-failed",
        "verifySetupToken with a foreign Origin",
    )
    problem(
        c.send("http-origin", "POST", path, {"token": good}, origin=f"http://{HOST}:{ctx.port}"),
        403,
        "csrf-failed",
        "verifySetupToken with an http Origin",
    )
    problem(
        c.send("no-origin-no-referer", "POST", path, {"token": good}, origin=None),
        403,
        "csrf-failed",
        "verifySetupToken without Origin and Referer",
    )
    problem(
        c.send("cross-site-fetch", "POST", path, {"token": good}, headers={"Sec-Fetch-Site": "cross-site"}),
        403,
        "csrf-failed",
        "verifySetupToken with Sec-Fetch-Site cross-site",
    )
    bad_csrf = Client(ctx, "refusals-badcsrf", c.jar)
    bad_csrf.csrf, bad_csrf.csrf_cookie = "A" * 64, c.jar.get("csrftoken")
    problem(
        bad_csrf.send("wrong-csrf-token", "POST", path, {"token": good}),
        403,
        "csrf-failed",
        "verifySetupToken with a wrong CSRF token",
    )
    # Precedence: CSRF before body validation, body before the token check.
    problem(
        c.send("precedence-csrf-before-body", "POST", path, {"nope": 1}, csrf=False),
        403,
        "csrf-failed",
        "CSRF failure wins over an invalid body",
    )
    problem(
        c.send("unknown-member", "POST", path, {"token": good, "extra": 1}),
        400,
        "validation-error",
        "verifySetupToken with an unknown member",
    )
    problem(c.send("missing-token", "POST", path, {}), 400, "validation-error", "verifySetupToken without token")
    problem(
        c.send("not-json", "POST", path, raw=b"token=x", content_type="application/x-www-form-urlencoded"),
        415,
        "unsupported-media-type",
        "verifySetupToken form body",
    )
    problem(
        c.send("wrong-token", "POST", path, {"token": "SYNTHETIC-WRONG-TOKEN-0000"}),
        409,
        "setup-unavailable",
        "verifySetupToken with a wrong token",
    )
    referer = c.send(
        "referer-only",
        "POST",
        path,
        {"token": "SYNTHETIC-WRONG-TOKEN-0001"},
        origin=None,
        referer=f"{ctx.origin}/setup",
    )
    problem(
        referer,
        409,
        "setup-unavailable",
        "HTTPS Referer on the trusted origin passes CSRF (then the wrong token is refused)",
    )
    # completeSetup without a context, then with a real context and refused inputs.
    complete = "/api/v1/setup/complete"
    body = {**ADMIN, "password": "synthetic-passphrase-refusals-0001", "totp_code": "000000"}
    problem(
        c.send("complete-no-context", "POST", complete, body),
        409,
        "setup-unavailable",
        "completeSetup without a setup context",
    )
    ok = c.send("verify-for-refusals", "POST", path, {"token": good})
    expect("verifySetupToken with the current token 200", ok["status"] == 200, ok["status"])
    if ok["status"] != 200:
        return
    secret = ok["body"]["totp"]["secret"]
    ctx.canary(secret, "totp-secret")
    expect(
        "setup context rotates the session cookie",
        any(k["name"] == "__Host-aegis_session" and not k["deleted"] for k in ok["cookies"]),
    )
    auth = Authenticator(secret)
    wrong = c.send(
        "complete-wrong-code",
        "POST",
        complete,
        {**body, "totp_code": "000001" if auth.code() != "000001" else "000002"},
    )
    expect(
        "completeSetup with a wrong code: 400 totp-code-invalid",
        wrong["status"] == 400 and "totp-code-invalid" in field_codes(wrong),
        (wrong["status"], field_codes(wrong)),
    )
    weak = c.send("complete-weak-password", "POST", complete, {**body, "password": "short", "totp_code": auth.code()})
    expect(
        "completeSetup with a short password: 400 validation-error",
        weak["status"] == 400 and code_of(weak) == "validation-error",
        (weak["status"], field_codes(weak)),
    )
    common = c.send(
        "complete-common-password", "POST", complete, {**body, "password": "password1234", "totp_code": auth.code()}
    )
    expect(
        "completeSetup with a common password: 400 validation-error",
        common["status"] == 400,
        (common["status"], field_codes(common)),
    )
    problem(
        c.send("complete-no-csrf", "POST", complete, body, csrf=False),
        403,
        "csrf-failed",
        "completeSetup without X-CSRFToken",
    )


def token_check(ctx: Context, args: argparse.Namespace) -> None:
    """PO-006 item 3: a setup token that was valid once (expired, or superseded by a reissue) is
    refused over HTTPS like a wrong one (409 setup-unavailable), without a setup context."""
    value = Path(ctx.state / args.token_file).read_text().strip()
    ctx.canary(value, "setup-token")
    c = Client(ctx, f"token-{args.expect}")
    got = c.send(f"token-{args.expect}", "POST", "/api/v1/setup/token", {"token": value})
    problem(got, 409, "setup-unavailable", f"verifySetupToken with the {args.expect} token")
    problem(
        c.send(
            f"token-{args.expect}-complete",
            "POST",
            "/api/v1/setup/complete",
            {**ADMIN, "password": "synthetic-passphrase-token-0001", "totp_code": "000000"},
        ),
        409,
        "setup-unavailable",
        f"completeSetup after the {args.expect} token (no setup context)",
    )


def setup_contexts(ctx: Context, args: argparse.Namespace) -> None:
    good = token(ctx)
    secrets_out: dict[str, str] = {}
    for i in range(args.n):
        c = Client(ctx, f"ctx{i:02d}")
        got = c.send(f"context-{i:02d}", "POST", "/api/v1/setup/token", {"token": good})
        if expect(f"context {i:02d}: verifySetupToken 200", got["status"] == 200, got["status"]):
            secrets_out[f"{i:02d}"] = got["body"]["totp"]["secret"]
            ctx.canary(got["body"]["totp"]["secret"], "totp-secret")
            save_jar(ctx, f"ctx{i:02d}", c)
    ctx.remember(contexts=secrets_out)


def setup_race(ctx: Context, args: argparse.Namespace) -> None:
    contexts: dict[str, str] = ctx.secrets()["contexts"]
    password = "race-" + secrets.token_urlsafe(24)  # no word of the admin attributes: the similarity rule never fires
    ctx.canary(password, "password")
    clients = {i: Client(ctx, f"race{i}", load_jar(ctx, f"ctx{i}")) for i in contexts}
    for i, c in clients.items():
        c.ensure_csrf(f"race-{i}")
    barrier = threading.Barrier(len(clients))
    results: dict[str, dict[str, Any]] = {}

    def run(i: str) -> None:
        code = Authenticator(contexts[i]).code()
        body = {**ADMIN, "password": password, "totp_code": code}
        barrier.wait()
        results[i] = clients[i].send(f"race-complete-{i}", "POST", "/api/v1/setup/complete", body)

    threads = [threading.Thread(target=run, args=(i,)) for i in clients]
    # DEV-098: the codes are computed for the previous step (Authenticator); near a step boundary
    # some requests could reach the server one step later, outside its window, and fail as
    # totp-code-invalid (seen once locally). Start clear of the boundary; nothing else changes.
    if 30 - time.time() % 30 < 5:
        time.sleep(30 - time.time() % 30 + 0.2)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    statuses = sorted(r["status"] for r in results.values())
    winners = [i for i, r in results.items() if r["status"] == 201]
    expect(f"{len(clients)} concurrent completions: exactly one 201", len(winners) == 1, statuses)
    expect(
        "every other completion: 409 setup-unavailable",
        all(code_of(r) == "setup-unavailable" for i, r in results.items() if i not in winners),
        statuses,
    )
    if len(winners) == 1:
        w = winners[0]
        body = results[w]["body"]
        expect("ten recovery codes returned once", len(body.get("recovery_codes", [])) == 10)
        for code in body["recovery_codes"]:
            ctx.canary(code, "recovery-code")
        save_jar(ctx, "admin-s1", clients[w])
        ctx.remember(
            admin={
                "password": password,
                "secret": contexts[w],
                "recovery_codes": body["recovery_codes"],
                "last_step": step_now() - 1,
            }
        )


def setup_single(ctx: Context, args: argparse.Namespace) -> None:
    good = token(ctx)
    c = Client(ctx, "single")
    got = c.send("verify", "POST", "/api/v1/setup/token", {"token": good})
    if not expect("verifySetupToken 200", got["status"] == 200, got["status"]):
        return
    secret = got["body"]["totp"]["secret"]
    ctx.canary(secret, "totp-secret")
    password = "relay-" + secrets.token_urlsafe(24)  # no word of the admin attributes: the similarity rule never fires
    ctx.canary(password, "password")
    auth = Authenticator(secret)
    done = c.send(
        "complete", "POST", "/api/v1/setup/complete", {**ADMIN, "password": password, "totp_code": auth.code()}
    )
    if expect("completeSetup 201", done["status"] == 201, done["status"]):
        for code in done["body"]["recovery_codes"]:
            ctx.canary(code, "recovery-code")
        save_jar(ctx, "admin-s1", c)
        ctx.remember(
            admin={
                "password": password,
                "secret": secret,
                "recovery_codes": done["body"]["recovery_codes"],
                "last_step": auth.last,
            }
        )


def after_setup(ctx: Context, args: argparse.Namespace) -> None:
    good = token(ctx)
    c = Client(ctx, "after")
    problem(c.send("setup-state", "GET", "/api/v1/setup"), 404, "setup-unavailable", "getSetupState after completion")
    problem(
        c.send("token-replay", "POST", "/api/v1/setup/token", {"token": good}),
        409,
        "setup-unavailable",
        "the consumed token is refused (replay)",
    )


def admin_auth(ctx: Context) -> tuple[dict[str, Any], Authenticator]:
    admin: dict[str, Any] = ctx.secrets()["admin"]
    return admin, Authenticator(admin["secret"], admin.get("last_step"))


def sign_in(ctx: Context, name: str, admin: dict[str, Any], auth: Authenticator, case: str) -> Client:
    c = Client(ctx, name)
    pw = c.send(
        f"{case}/password", "POST", "/api/v1/session", {"username": ADMIN["username"], "password": admin["password"]}
    )
    expect(
        f"{case}: createSession 200 next second_factor",
        pw["status"] == 200 and (pw["body"] or {}).get("next") == "second_factor",
        pw["status"],
    )
    sf = c.send(f"{case}/totp", "POST", "/api/v1/session/second_factor", {"totp_code": auth.code()})
    expect(
        f"{case}: verifySessionSecondFactor 200 next done",
        sf["status"] == 200 and (sf["body"] or {}).get("next") == "done",
        sf["status"],
    )
    return c


def lifecycle(ctx: Context, args: argparse.Namespace) -> None:
    admin, auth = admin_auth(ctx)
    s1 = Client(ctx, "s1", load_jar(ctx, "admin-s1"))
    got = s1.send("s1-session", "GET", "/api/v1/session")
    expect(
        "getCurrentSession 200 with the setup session",
        got["status"] == 200 and got["body"]["principal"]["display_name"] == ADMIN["display_name"],
        got["status"],
    )
    ctx.canary(got["body"].get("csrf_token", "") if got["status"] == 200 else "", "csrf-token")
    # A second session (S2) of the same account: sign-in with password and TOTP.
    s2 = Client(ctx, "s2")
    s2.ensure_csrf("s2")
    pre = s2.session_cookie()
    pw = s2.send(
        "s2-password", "POST", "/api/v1/session", {"username": ADMIN["username"], "password": admin["password"]}
    )
    expect(
        "createSession 200 next second_factor",
        pw["status"] == 200 and pw["body"].get("next") == "second_factor",
        pw["body"],
    )
    mid = s2.session_cookie()
    expect("password step rotates the session key", mid is not None and mid != pre)
    restricted = Client(ctx, "s2-mid", s2.jar)
    problem(
        restricted.send("password-verified-session-get", "GET", "/api/v1/session"),
        401,
        "unauthenticated",
        "password-verified session cannot read the session",
    )
    problem(
        restricted.send("password-verified-totp-start", "POST", "/api/v1/session/totp"),
        401,
        "unauthenticated",
        "password-verified session cannot start TOTP enrolment",
    )
    # The restricted client fetched a new CSRF token; keep the two clients' tokens in step.
    s2.jar, s2.csrf, s2.csrf_cookie = dict(restricted.jar), restricted.csrf, restricted.csrf_cookie
    sf = s2.send("s2-totp", "POST", "/api/v1/session/second_factor", {"totp_code": auth.code()})
    expect(
        "verifySessionSecondFactor 200 next done with a session",
        sf["status"] == 200 and sf["body"].get("next") == "done" and "session" in sf["body"],
        sf["status"],
    )
    after = s2.session_cookie()
    expect("second factor rotates the session key", after is not None and after != mid)
    old = Client(ctx, "s2-old", {**s2.jar, "__Host-aegis_session": mid or ""})
    problem(
        old.send("pre-rotation-key", "GET", "/api/v1/session"),
        401,
        "unauthenticated",
        "the pre-rotation session key gets 401",
    )
    save_jar(ctx, "admin-s2", s2)
    # TOTP re-enrolment on S1: wrong code first, then the new device; S2 is revoked, S1 rotated.
    start = s1.send("totp-start", "POST", "/api/v1/session/totp")
    if not expect("startTotpEnrolment 200", start["status"] == 200, start["status"]):
        return
    new_secret = start["body"]["secret"]
    ctx.canary(new_secret, "totp-secret")
    ctx.canary(start["body"]["uri"], "totp-uri")
    new_auth = Authenticator(new_secret)
    s1_key = s1.session_cookie()
    wrong = s1.send("totp-confirm-wrong", "POST", "/api/v1/session/totp/confirm", {"totp_code": auth.code()})
    expect(
        "confirmTotpEnrolment with a code of the old device: 400 totp-code-invalid",
        wrong["status"] == 400 and "totp-code-invalid" in field_codes(wrong),
        (wrong["status"], field_codes(wrong)),
    )
    conf = s1.send("totp-confirm", "POST", "/api/v1/session/totp/confirm", {"totp_code": new_auth.code()})
    if expect(
        "confirmTotpEnrolment 200 with ten new recovery codes",
        conf["status"] == 200 and len(conf["body"].get("recovery_codes", [])) == 10,
        conf["status"],
    ):
        for code in conf["body"]["recovery_codes"]:
            ctx.canary(code, "recovery-code")
    expect("confirmation rotates this session's key", s1.session_cookie() not in (None, s1_key))
    problem(
        Client(ctx, "s1-old", {**s1.jar, "__Host-aegis_session": s1_key or ""}).send(
            "s1-pre-confirm-key", "GET", "/api/v1/session"
        ),
        401,
        "unauthenticated",
        "S1's key from before the confirmation gets 401",
    )
    problem(
        Client(ctx, "s2-revoked", load_jar(ctx, "admin-s2")).send("other-session-revoked", "GET", "/api/v1/session"),
        401,
        "unauthenticated",
        "the account's other session (S2) is revoked",
    )
    expect("S1 stays signed in", s1.send("s1-after-confirm", "GET", "/api/v1/session")["status"] == 200)
    save_jar(ctx, "admin-s1", s1)
    admin.update(secret=new_secret, recovery_codes=conf["body"].get("recovery_codes", []), last_step=new_auth.last)
    ctx.remember(admin=admin)
    # Sign-in refusals: wrong password and unknown account answer identically.
    w = Client(ctx, "wrong")
    wp = w.send(
        "wrong-password",
        "POST",
        "/api/v1/session",
        {"username": ADMIN["username"], "password": "synthetic-wrong-password-0001"},
    )
    up = w.send(
        "unknown-account",
        "POST",
        "/api/v1/session",
        {"username": "nobody-synthetic-0001", "password": "synthetic-wrong-password-0001"},
    )
    problem(wp, 401, "invalid-credentials", "createSession with a wrong password")
    problem(up, 401, "invalid-credentials", "createSession for an unknown account")
    strip = lambda o: {k: v for k, v in (o["body"] or {}).items() if k != "request_id"}  # noqa: E731
    expect(
        "wrong password and unknown account: same status, headers and body",
        (wp["status"], strip(wp), wp["headers"].get("www-authenticate"))
        == (up["status"], strip(up), up["headers"].get("www-authenticate")),
    )
    # Second factor: wrong code, then replay of an already used step, then the right code.
    s3 = Client(ctx, "s3")
    s3.send("s3-password", "POST", "/api/v1/session", {"username": ADMIN["username"], "password": admin["password"]})
    used = new_auth.last  # the step the server accepted at the confirmation
    valid = {hotp(b32(new_secret), st) for st in range(step_now() - 1, step_now() + 2)}
    wrong_code = next(c for c in ("999999", "999998", "999997", "999996") if c not in valid)
    problem(
        s3.send("s3-wrong-code", "POST", "/api/v1/session/second_factor", {"totp_code": wrong_code}),
        401,
        "invalid-credentials",
        "verifySessionSecondFactor with a wrong code",
    )
    problem(
        s3.send("s3-replay", "POST", "/api/v1/session/second_factor", {"totp_code": hotp(b32(new_secret), used)}),
        401,
        "invalid-credentials",
        "the TOTP code of the step already used at the confirmation is refused (replay)",
    )
    problem(
        s3.send(
            "s3-both",
            "POST",
            "/api/v1/session/second_factor",
            {"totp_code": "123456", "recovery_code": "AAAA-BBBB-CCCC"},
        ),
        400,
        "validation-error",
        "both totp_code and recovery_code: 400",
    )
    ok = s3.send("s3-totp", "POST", "/api/v1/session/second_factor", {"totp_code": new_auth.code()})
    expect("verifySessionSecondFactor 200 after the refusals", ok["status"] == 200, ok["status"])
    save_jar(ctx, "admin-s3", s3)
    admin.update(last_step=new_auth.last)
    ctx.remember(admin=admin)
    # Sign-out: CSRF conditions, then 204, cookie cleared, idempotent.
    problem(
        s1.send("signout-no-csrf", "POST" if False else "DELETE", "/api/v1/session", csrf=False),
        403,
        "csrf-failed",
        "deleteSession without X-CSRFToken",
    )
    key = s1.session_cookie()
    out = s1.send("signout", "DELETE", "/api/v1/session")
    expect("deleteSession 204", out["status"] == 204, out["status"])
    expect(
        "deleteSession clears the session cookie",
        any(k["name"] == "__Host-aegis_session" and k["deleted"] for k in out["cookies"]),
    )
    again = s1.send("signout-again", "DELETE", "/api/v1/session")
    expect("deleteSession without a session: 204 (idempotent)", again["status"] == 204, again["status"])
    save_jar(ctx, "admin-s1-signed-out", Client(ctx, "s1-revoked", {**s1.jar, "__Host-aegis_session": key or ""}))


def probe(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, f"probe-{args.jar}", load_jar(ctx, args.jar))
    statuses = []
    for i in range(args.n):
        got = c.send(f"probe-{args.jar}-{i}", "GET", "/api/v1/session")
        statuses.append(got["status"])
        if got["status"] == 401:
            expect(
                f"401 carries the challenge ({i})",
                got["headers"].get("www-authenticate") == 'AEGIS-Session realm="aegis"',
                got["headers"],
            )
    expect(
        f"{args.n} x getCurrentSession with {args.jar}: all {args.expect}",
        all(s == args.expect for s in statuses),
        statuses,
    )


def sign_in_jar(ctx: Context, args: argparse.Namespace) -> None:
    """PO-008 item 2: one administrator sign-in (password and TOTP), stored as jar ``--jar``."""
    admin, auth = admin_auth(ctx)
    c = sign_in(ctx, f"signin-{args.jar}", admin, auth, f"sign-in {args.jar}")
    me = c.send(f"signin-{args.jar}-me", "GET", "/api/v1/session")
    if expect("the new session answers getCurrentSession 200", me["status"] == 200, me["status"]):
        save_jar(ctx, args.jar, c)
    admin.update(last_step=auth.last)
    ctx.remember(admin=admin)


def sign_out(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, f"signout-{args.jar}", load_jar(ctx, args.jar))
    got = c.send(f"signout-{args.jar}", "DELETE", "/api/v1/session")
    expect("deleteSession 204", got["status"] == 204, got["status"])


def avoid_window_edge() -> None:
    """Admission windows are aligned 15-minute buckets (identity.admission.WINDOW): a burst that
    crossed a boundary would be counted in two windows, so start only with 30 s left at least."""
    left = 900 - time.time() % 900
    if left < 30:
        print(f"waiting {left + 1:.0f} s for the next admission window", flush=True)
        time.sleep(left + 1)


def attempt(c: Client, case: str, user: str, extra: dict[str, str] | None = None) -> dict[str, Any]:
    return c.send(
        case, "POST", "/api/v1/session", {"username": user, "password": "synthetic-wrong-password-0002"}, headers=extra
    )


def throttle_account(ctx: Context, args: argparse.Namespace) -> None:
    avoid_window_edge()
    c = Client(ctx, "throttle-account")
    statuses = [attempt(c, f"account-{i:02d}", args.user)["status"] for i in range(args.n)]
    last = attempt(c, "account-over", args.user)
    expect(f"{args.n} attempts for one account: all 401", statuses == [401] * args.n, statuses)
    problem(last, 429, "too-many-attempts", "the next attempt for that account")
    ra = last["headers"].get("retry-after", "")
    expect("429 carries Retry-After 1..900", ra.isdigit() and 1 <= int(ra) <= 900, ra)


def throttle_address(ctx: Context, args: argparse.Namespace) -> None:
    avoid_window_edge()
    c = Client(ctx, "throttle-address")
    statuses = [attempt(c, f"address-{i:02d}", f"nobody-address-{i:02d}")["status"] for i in range(args.n)]
    last = attempt(c, "address-over", "nobody-address-over")
    expect(f"{args.n} attempts from one address for different accounts: all 401", statuses == [401] * args.n, statuses)
    problem(last, 429, "too-many-attempts", "the next attempt from that address")
    expect("429 carries Retry-After", (last["headers"].get("retry-after") or "").isdigit())


def throttle_concurrent(ctx: Context, args: argparse.Namespace) -> None:
    avoid_window_edge()
    clients = [Client(ctx, f"conc{i:02d}") for i in range(args.n)]
    for i, c in enumerate(clients):
        c.ensure_csrf(f"conc-{i:02d}")
    barrier = threading.Barrier(args.n)
    statuses: list[int] = []

    def run(i: int) -> None:
        barrier.wait()
        got = attempt(clients[i], f"concurrent-{i:02d}", args.user)
        with LOCK:
            statuses.append(got["status"])

    threads = [threading.Thread(target=run, args=(i,)) for i in range(args.n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    admitted = statuses.count(401)
    expect(
        f"{args.n} concurrent attempts for one account: exactly {args.limit} admitted (401), the rest 429",
        admitted == args.limit and statuses.count(429) == args.n - args.limit,
        sorted(statuses),
    )


def context_race(ctx: Context, args: argparse.Namespace) -> None:
    avoid_window_edge()
    admin, auth = admin_auth(ctx)
    c = Client(ctx, "ctxrace")
    pw = c.send(
        "ctxrace-password", "POST", "/api/v1/session", {"username": ADMIN["username"], "password": admin["password"]}
    )
    expect("createSession 200", pw["status"] == 200, pw["status"])
    clients = [Client(ctx, f"ctxrace{i:02d}", c.jar) for i in range(args.n)]
    for i, cl in enumerate(clients):
        cl.ensure_csrf(f"ctxrace-{i:02d}")
    barrier = threading.Barrier(args.n)
    statuses: list[int] = []

    def run(i: int) -> None:
        barrier.wait()
        got = clients[i].send(
            f"ctxrace-code-{i:02d}", "POST", "/api/v1/session/second_factor", {"totp_code": f"{900000 + i:06d}"}
        )
        with LOCK:
            statuses.append(got["status"])

    threads = [threading.Thread(target=run, args=(i,)) for i in range(args.n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    expect(
        f"{args.n} concurrent wrong codes on one context: all refused",
        all(s in (401, 429) for s in statuses),
        sorted(statuses),
    )
    after = clients[0].send("ctxrace-after", "POST", "/api/v1/session/second_factor", {"totp_code": auth.code()})
    expect("the right code on the exhausted context is refused", after["status"] in (401, 429), after["status"])
    admin.update(last_step=auth.last)
    ctx.remember(admin=admin)


def recovery_code(ctx: Context, args: argparse.Namespace) -> None:
    admin, _ = admin_auth(ctx)
    c = Client(ctx, "recovery")
    c.send(
        "recovery-password", "POST", "/api/v1/session", {"username": ADMIN["username"], "password": admin["password"]}
    )
    code = admin["recovery_codes"][0]
    got = c.send("recovery-code", "POST", "/api/v1/session/second_factor", {"recovery_code": code})
    expect(
        "a recovery code: 200 next enrol_totp",
        got["status"] == 200 and got["body"].get("next") == "enrol_totp",
        got["body"],
    )
    problem(
        c.send("restricted-session-get", "GET", "/api/v1/session"),
        401,
        "unauthenticated",
        "a session restricted to TOTP re-enrolment cannot read the session",
    )
    start = c.send("restricted-totp-start", "POST", "/api/v1/session/totp")
    if not expect("restricted session: startTotpEnrolment 200", start["status"] == 200, start["status"]):
        return
    secret = start["body"]["secret"]
    ctx.canary(secret, "totp-secret")
    ctx.canary(start["body"]["uri"], "totp-uri")
    new_auth = Authenticator(secret)
    conf = c.send("restricted-totp-confirm", "POST", "/api/v1/session/totp/confirm", {"totp_code": new_auth.code()})
    expect("restricted session: confirmTotpEnrolment 200", conf["status"] == 200, conf["status"])
    for value in conf["body"].get("recovery_codes", []):
        ctx.canary(value, "recovery-code")
    expect("the restriction is lifted", c.send("recovered-session-get", "GET", "/api/v1/session")["status"] == 200)
    save_jar(ctx, "admin-recovered", c)
    admin.update(
        secret=secret,
        recovery_codes=conf["body"].get("recovery_codes", []),
        last_step=new_auth.last,
        used_recovery_code=code,
    )
    ctx.remember(admin=admin)
    # A second redemption of the used code is shown in the database (the account's ten codes are new
    # after the confirmation): a further sign-in here would exceed the account budget of the window.


def spoof(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, "spoof")
    forged = {
        "X-Aegis-Client-Ip": "203.0.113.7",
        "X-Forwarded-For": "203.0.113.8",
        "Forwarded": "for=203.0.113.9",
        "X-Real-IP": "203.0.113.10",
    }
    got = attempt(c, "spoofed-headers", args.user, forged)
    problem(
        got,
        401,
        "invalid-credentials",
        "sign-in attempt with forged forwarding headers (evaluated with the real address)",
    )
    print(json.dumps({"client_local_address": got["local"]}), flush=True)


def source(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, f"source-{args.expect}")
    got = attempt(c, f"source-{args.expect}", args.user)
    if args.expect == "allowed":
        problem(got, 401, "invalid-credentials", "address inside AEGIS_ADMIN_SOURCE_CIDRS reaches admission")
    else:
        problem(got, 403, "source-not-allowed", "address outside AEGIS_ADMIN_SOURCE_CIDRS: 403 before admission")
    if args.jar:
        s = Client(ctx, f"source-session-{args.expect}", load_jar(ctx, args.jar))
        read = s.send(f"source-session-{args.expect}", "GET", "/api/v1/session")
        want = 200 if args.expect == "allowed" else 401
        expect(f"session read from an {args.expect} address: {want}", read["status"] == want, read["status"])


FORM = b"token=synthetic"  # a non-empty body that is not JSON (a plain HTML form's shape)
FORM_TYPE = "application/x-www-form-urlencoded"
PRE_AUTH_UNSAFE = (
    ("verifySetupToken", "POST", "/api/v1/setup/token", 400),
    ("completeSetup", "POST", "/api/v1/setup/complete", 400),
    ("createSession", "POST", "/api/v1/session", 400),
    ("verifySessionSecondFactor", "POST", "/api/v1/session/second_factor", 400),
    ("deleteSession", "DELETE", "/api/v1/session", 204),
)
SESSION_UNSAFE = (
    ("startTotpEnrolment", "POST", "/api/v1/session/totp", 200),
    ("confirmTotpEnrolment", "POST", "/api/v1/session/totp/confirm", 400),
)


def media(ctx: Context, args: argparse.Namespace) -> None:
    """DEC-074 D-1 (PO-006 item 2): every unsafe identity operation with a non-empty non-JSON
    body (415 after availability, session and CSRF), an empty body with a non-JSON declared type
    and a valid JSON body (both pass the media check), at the stage each operation needs.
    Bodies of the JSON and empty cases are invalid on purpose ({} or nothing), so no secret is
    verified and no admission slot is taken."""
    for op, method, path, empty_status in PRE_AUTH_UNSAFE:
        c = Client(ctx, f"media-{op}")
        problem(
            c.send("form-no-csrf", method, path, raw=FORM, content_type=FORM_TYPE, csrf=False),
            403,
            "csrf-failed",
            f"{op} form body without CSRF (CSRF before the media check)",
        )
        problem(
            c.send("form", method, path, raw=FORM, content_type=FORM_TYPE),
            415,
            "unsupported-media-type",
            f"{op} form body",
        )
        empty = c.send("empty-form-type", method, path, raw=b"", content_type=FORM_TYPE)
        json_ = c.send("json", method, path, {})
        for label, obs in (("empty body, form type", empty), ("JSON {}", json_)):
            if empty_status == 400:
                problem(obs, 400, "validation-error", f"{op} {label} passes the media check")
            else:
                expect(f"{op} {label}: {empty_status}", obs["status"] == empty_status, obs["status"])
    jar = load_jar(ctx, args.jar) if args.jar else {}
    for op, method, path, empty_status in SESSION_UNSAFE:
        anonymous = Client(ctx, f"media-{op}-anonymous")
        problem(
            anonymous.send("form-no-session", method, path, raw=FORM, content_type=FORM_TYPE),
            401,
            "unauthenticated",
            f"{op} form body without a session (session before the media check)",
        )
        c = Client(ctx, f"media-{op}", dict(jar))
        problem(
            c.send("form-no-csrf", method, path, raw=FORM, content_type=FORM_TYPE, csrf=False),
            403,
            "csrf-failed",
            f"{op} form body without CSRF",
        )
        problem(
            c.send("form", method, path, raw=FORM, content_type=FORM_TYPE),
            415,
            "unsupported-media-type",
            f"{op} form body",
        )
        empty = c.send("empty-form-type", method, path, raw=b"", content_type=FORM_TYPE)
        json_ = c.send("json", method, path, {})
        for label, obs in (("empty body, form type", empty), ("JSON {}", json_)):
            if empty_status == 400:
                problem(obs, 400, "validation-error", f"{op} {label} passes the media check")
            else:
                expect(f"{op} {label}: {empty_status}", obs["status"] == empty_status, obs["status"])


def unavailable(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, "unavailable")
    expect("getAuthCsrf still 200", c.send("csrf", "GET", "/api/v1/auth/csrf")["status"] == 200)
    state = c.send("setup-state", "GET", "/api/v1/setup")
    expect("getSetupState is answered (reads state only)", state["status"] in (200, 404), state["status"])
    problem(
        c.send("verify-token", "POST", "/api/v1/setup/token", {"token": "SYNTHETIC-WRONG-TOKEN-0002"}),
        503,
        "identity-unavailable",
        "verifySetupToken",
    )
    problem(
        c.send(
            "complete",
            "POST",
            "/api/v1/setup/complete",
            {**ADMIN, "password": "synthetic-passphrase-0003", "totp_code": "000000"},
        ),
        503,
        "identity-unavailable",
        "completeSetup",
    )
    problem(
        c.send(
            "create-session",
            "POST",
            "/api/v1/session",
            {"username": ADMIN["username"], "password": "synthetic-wrong-password-0003"},
        ),
        503,
        "identity-unavailable",
        "createSession",
    )
    problem(
        c.send("second-factor", "POST", "/api/v1/session/second_factor", {"totp_code": "000000"}),
        503,
        "identity-unavailable",
        "verifySessionSecondFactor",
    )
    problem(c.send("totp-start", "POST", "/api/v1/session/totp"), 503, "identity-unavailable", "startTotpEnrolment")
    problem(
        c.send("totp-confirm", "POST", "/api/v1/session/totp/confirm", {"totp_code": "000000"}),
        503,
        "identity-unavailable",
        "confirmTotpEnrolment",
    )
    problem(c.send("get-session", "GET", "/api/v1/session"), 401, "unauthenticated", "getCurrentSession")
    problem(
        c.send("delete-session-no-csrf", "DELETE", "/api/v1/session", csrf=False),
        403,
        "csrf-failed",
        "deleteSession without CSRF (failed sign-out) while identity is unavailable",
    )
    expect("deleteSession still 204", c.send("delete-session", "DELETE", "/api/v1/session")["status"] == 204)
    if args.jar:
        s = Client(ctx, "unavailable-session", load_jar(ctx, args.jar))
        problem(
            s.send("existing-session", "GET", "/api/v1/session"),
            401,
            "unauthenticated",
            "an existing session while identity is unavailable",
        )
        problem(
            s.send("existing-session-totp", "POST", "/api/v1/session/totp"),
            503,
            "identity-unavailable",
            "startTotpEnrolment with an existing session while identity is unavailable",
        )
        problem(
            s.send("existing-session-signout-no-csrf", "DELETE", "/api/v1/session", csrf=False),
            403,
            "csrf-failed",
            "failed sign-out of an existing session",
        )
        if not args.keep_session:
            out = s.send("existing-session-signout", "DELETE", "/api/v1/session")
            expect("CSRF-checked sign-out of an existing session: 204", out["status"] == 204, out["status"])
            expect(
                "sign-out clears the session cookie",
                any(k["name"] == "__Host-aegis_session" and k["deleted"] for k in out["cookies"]),
            )


def login_csrf(ctx: Context, args: argparse.Namespace) -> None:
    c = Client(ctx, "login-csrf")
    body = {"username": "nobody-login-csrf", "password": "synthetic-wrong-password-0004"}
    problem(
        c.send("no-token", "POST", "/api/v1/session", body, csrf=False, origin="https://evil.example"),
        403,
        "csrf-failed",
        "cross-site sign-in without token",
    )
    problem(
        c.send("cross-origin", "POST", "/api/v1/session", body, origin="https://evil.example"),
        403,
        "csrf-failed",
        "sign-in with a foreign Origin",
    )
    problem(
        c.send("cross-site", "POST", "/api/v1/session", body, headers={"Sec-Fetch-Site": "cross-site"}),
        403,
        "csrf-failed",
        "sign-in with Sec-Fetch-Site cross-site",
    )
    problem(
        c.send("same-site", "POST", "/api/v1/session", body, headers={"Sec-Fetch-Site": "same-site"}),
        403,
        "csrf-failed",
        "sign-in with Sec-Fetch-Site same-site",
    )
    no_cookie = Client(ctx, "login-csrf-nocookie")
    no_cookie.csrf, no_cookie.csrf_cookie = c.csrf, None
    no_cookie.jar = {}
    problem(
        no_cookie.send("token-without-cookie", "POST", "/api/v1/session", body),
        403,
        "csrf-failed",
        "sign-in with a token but no CSRF cookie",
    )


SCENARIOS = {
    "preauth": preauth,
    "setup-refusals": setup_refusals,
    "setup-contexts": setup_contexts,
    "setup-race": setup_race,
    "setup-single": setup_single,
    "after-setup": after_setup,
    "lifecycle": lifecycle,
    "probe": probe,
    "sign-in": sign_in_jar,
    "sign-out": sign_out,
    "throttle-account": throttle_account,
    "throttle-address": throttle_address,
    "throttle-concurrent": throttle_concurrent,
    "context-race": context_race,
    "recovery-code": recovery_code,
    "spoof": spoof,
    "source": source,
    "unavailable": unavailable,
    "login-csrf": login_csrf,
    "media": media,
    "token-check": token_check,
}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("host")
    p.add_argument("port", type=int)
    p.add_argument("ca")
    p.add_argument("scenario", choices=sorted(SCENARIOS))
    p.add_argument("--state", required=True)
    p.add_argument("--origin")
    p.add_argument("--source")
    p.add_argument("--cert")
    p.add_argument("--key")
    p.add_argument("--n", type=int, default=16)
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--user", default="nobody-synthetic-throttle")
    p.add_argument("--jar")
    p.add_argument("--token-file", default="setup-token")
    p.add_argument("--keep-session", action="store_true")
    p.add_argument("--expect")
    p.add_argument("--expect-setup", choices=["open", "closed"], default="open")
    args = p.parse_args()
    if args.scenario == "probe":
        args.expect = int(args.expect)
    ctx = Context(args)
    SCENARIOS[args.scenario](ctx, args)
    print(json.dumps({"scenario": args.scenario, "failures": FAILURES}), flush=True)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
