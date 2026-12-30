"""Web interface. Pages are rendered on the server and work without JavaScript. app.js only adds copy buttons and filtering while typing."""

import csv
import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.middleware.sessions import SessionMiddleware

from . import __version__, alerts, backups, chart, checks, claims, codes, compare, explain, flow, incoming, mailmap, names, news, origin, senders, status, sync, trial, watch, weekly
from .connectors import connect
from .connectors.base import StepError
from .connectors.graph import new_certificate
from .dnsclient import clean_domain
from .monitor import Monitor, gather, valid_extra
from .status import ORDER, state
from .store import CHOSEN, TRUSTED, Store, now

log = logging.getLogger("aegis")
HERE = Path(__file__).parent
KINDS = {"graph": "Exchange Online", "ews": "Local Exchange", "imap": "Other mail server (IMAP)"}
FIELDS = {
    "graph": ("mailbox", "folder", "control_mailbox", "tenant_id", "app_id", "object_id"),
    "ews": ("server", "mailbox", "folder", "control_mailbox", "username", "auth", "ca", "any_name"),
    "imap": ("server", "folder", "username", "ca", "any_name"),
}
REQUIRED = {
    "graph": ("mailbox", "control_mailbox", "tenant_id", "app_id", "object_id"),
    "ews": ("server", "mailbox", "username"),
    "imap": ("server", "username"),
}
ADDRESS = re.compile(r"[A-Za-z0-9._%+&-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
GUID = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
FOLDER = re.compile(r"[^\x00-\x1f'\"`$‘’‚‛“”„]*")  # also goes into the PowerShell shown to the administrator
MIN_PASSWORD = 12
CSP = "default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"

class Hasher:
    """Each hash needs 64 MB, so only a few run at once. Otherwise many sign-in attempts could use up the memory."""

    def __init__(self):
        self._hasher, self._slots = PasswordHasher(), threading.BoundedSemaphore(4)

    def hash(self, password):
        with self._slots:
            return self._hasher.hash(password)

    def verify(self, known, password):
        with self._slots:
            return self._hasher.verify(known, password)


hasher = Hasher()
UNKNOWN = hasher.hash(secrets.token_hex(16))  # checked for unknown names, so that they take as long as known ones
DEVICE = "aegis_device"
YEAR = 365 * 86400
templates = Jinja2Templates(directory=HERE / "templates")


def _time(value, form="%Y-%m-%d %H:%M UTC"):
    return datetime.fromtimestamp(value, UTC).strftime(form) if value else "never"


def _ago(value):
    if not value:
        return "never"
    minutes = max(0, now() - value) // 60
    if minutes < 60:
        return f"{minutes} min ago"
    return f"{minutes // 60} h ago" if minutes < 2880 else f"{minutes // 1440} days ago"


RECORD = re.compile(r'(\S+)\s+(TXT|CNAME|MX|TLSA|CAA|NS|DS|A|AAAA)\s+(\S.*)')


def record_parts(text):
    """[(name, type, value)] as the forms of DNS providers ask for them, or nothing if a line is no complete record."""
    found = [RECORD.fullmatch(line.strip()) for line in (text or "").strip().splitlines()]
    if not found or not all(found):
        return []
    # A long text in several quoted parts stays as it is.
    return [(m[1], m[2], m[3][1:-1] if m[2] == "TXT" and re.fullmatch(r'"[^"]*"', m[3]) else m[3]) for m in found]


def anchor(text) -> str:
    """A short name for a place on a page. The names of senders contain signs that do not fit into an address."""
    return "s" + hashlib.sha256(text.encode()).hexdigest()[:10]


templates.env.filters.update(record_parts=record_parts, anchor=anchor, time=_time, day=lambda v: _time(v, "%Y-%m-%d"), ago=_ago, loads=lambda v: json.loads(v or "null"), why=explain.why, tags=explain.tags)
templates.env.globals.update(kinds=KINDS, marked=compare.marked, version=__version__)


def families(domains) -> list[dict]:
    """The domains with each subdomain below its main domain. A main domain that is not in the list gets a line of its own for two or more."""
    groups = {}
    for d in domains:
        groups.setdefault(checks.registrable(d["name"]) or d["name"], []).append(d)
    rows = []
    for main, members in sorted(groups.items()):
        members.sort(key=lambda d: d["name"].split(".")[::-1])
        listed = members[0]["name"] == main
        if not listed and len(members) > 1:
            rows.append({"name": main, "missing": True})
        rows += [{**d, "below": d["name"] != main and len(members) > 1} for d in members]
    return rows


def cell(value):
    """A spreadsheet would run a text that starts like a formula."""
    return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


class NeedLogin(Exception):
    pass


class Throttle:
    """After five wrong passwords for a name, only one attempt per 30 seconds is looked at."""

    def __init__(self):
        self.failures, self.lock = {}, threading.Lock()

    def allowed(self, name=""):
        with self.lock:
            count, last = self.failures.get(name.lower(), (0, 0.0))
            return count < 5 or time.monotonic() - last > 30

    def failed(self, name=""):
        with self.lock:
            if len(self.failures) > 1000:
                self.failures.pop(next(iter(self.failures)))
            count, _ = self.failures.pop(name.lower(), (0, 0.0))
            self.failures[name.lower()] = (count + 1, time.monotonic())

    def reset(self, name=""):
        with self.lock:
            self.failures.pop(name.lower(), None)


def clean_config(kind, form) -> dict:
    config = {f: str(form.get(f, "")).strip() for f in FIELDS[kind]}
    missing = [f.replace("_", " ") for f in REQUIRED[kind] if not config[f]]
    if missing:
        raise ValueError("Please fill in: " + ", ".join(missing) + ".")
    for f in ("mailbox", "control_mailbox"):
        if config.get(f) and not ADDRESS.fullmatch(config[f]):
            raise ValueError(f"The {f.replace('_', ' ')} is not a valid email address.")
    if "server" in config and not HOST.fullmatch(config["server"]):
        raise ValueError("Enter only the server name, for example mail.example.com, without https:// or a path.")
    for f in ("tenant_id", "app_id", "object_id"):
        if config.get(f) and not GUID.fullmatch(config[f]):
            raise ValueError(f"The {f.replace('_', ' ')} must look like 00000000-0000-0000-0000-000000000000.")
    if not FOLDER.fullmatch(config["folder"]):
        raise ValueError("The folder name contains characters that AEGIS does not support, such as quotes.")
    if config.get("any_name") not in (None, "", "yes"):
        raise ValueError("Unknown certificate option.")
    if config.get("auth") not in (None, "ntlm", "basic"):
        raise ValueError("Unknown sign-in method.")
    if config.get("control_mailbox") and config["control_mailbox"].lower() == config["mailbox"].lower():
        raise ValueError("The second mailbox must be a different one.")
    return config


def new_epoch() -> int:
    """Random, so that an old cookie never fits an account that was created later."""
    return secrets.randbelow(2**62)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_smtp(c):
    if not HOST.fullmatch(c["server"]):
        raise ValueError("Enter the name of the mail server, for example mail.example.com.")
    if not c["port"].isdigit() or int(c["port"]) not in (25, 465, 587, 2525):
        raise ValueError("The port must be 25, 465, 587 or 2525.")
    if c["security"] not in ("starttls", "tls", "none"):
        raise ValueError("Unknown encryption.")
    if c["any_name"] not in ("", "yes"):
        raise ValueError("Unknown certificate option.")
    if c["security"] == "none" and c["username"]:
        raise ValueError("A password is never sent without encryption. Choose an encryption or leave the user name empty.")
    for f in ("sender", "recipient"):
        if not ADDRESS.fullmatch(c[f]):
            raise ValueError(f"The {f} is not a valid email address.")
    if c["url"] and (urlsplit(c["url"]).scheme not in ("http", "https") or not urlsplit(c["url"]).hostname
                     or any(ch.isspace() for ch in c["url"])):
        raise ValueError("The address of AEGIS must begin with http:// or https://.")


def ps(text: str) -> str:
    """Quote for PowerShell, which also treats typographic quotes as quotes."""
    return "'" + re.sub("(['‘’‚‛])", r"\1\1", text) + "'"


LISTED = 200  # issues on the overview; more would make the page slow, and the domain pages have them all
VIEWS = {"overview": "Overview", "senders": "Senders", "dns": "DNS", "incoming": "Incoming mail", "reports": "Reports", "manage": "Manage"}


def create_app(data_dir=None, secrets_dir=None) -> FastAPI:
    store = Store(data_dir or os.environ.get("AEGIS_DATA", "/data"),
                  secrets_dir or os.environ.get("AEGIS_SECRETS", "/secrets"))
    def read_all():
        with store.db() as db:
            for row in db.execute("SELECT id FROM mailboxes WHERE enabled=1").fetchall():
                syncer.request(row["id"])

    monitor = Monitor(store, on_new_domain=read_all)
    syncer = sync.Syncer(store, on_new_reports=monitor.request)
    alerter = alerts.Alerter(store)
    throttle = Throttle()
    setup_code = secrets.token_urlsafe(18)
    https = os.environ.get("AEGIS_HTTPS") == "1"
    setup_lock = threading.Lock()

    def has_user():
        with store.db() as db:
            return db.execute("SELECT 1 FROM users").fetchone() is not None

    @asynccontextmanager
    async def lifespan(_):
        if not has_user():
            print(f"\nAEGIS setup code: {setup_code}\n"
                  "Open AEGIS in the browser and enter this code to create the administrator.\n", flush=True)
        syncer.start()
        monitor.start()
        alerter.start()
        yield
        alerter.stop()
        monitor.stop()
        syncer.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.monitor, app.state.setup_code = store, monitor, setup_code
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.method not in ("GET", "HEAD"):
            # Browsers always send Origin with a cross-site POST; it must name this site.
            origin = request.headers.get("origin")
            if not origin or urlsplit(origin).netloc != request.headers.get("host"):
                return PlainTextResponse("This request did not come from AEGIS itself.", 403)
            limit = 5_000_000 if request.url.path.endswith("/zone") else 200_000
            if int(request.headers.get("content-length") or 10**9) > limit:
                return PlainTextResponse("Too large.", 413)
        response = await call_next(request)
        response.headers.update({
            "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"})
        if not request.url.path.startswith("/static"):
            response.headers["Cache-Control"] = "no-store"
        if https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    app.add_middleware(SessionMiddleware, secret_key=store.session_key.decode(), session_cookie="aegis",
                       same_site="strict", https_only=https, max_age=12 * 3600)

    def user(request: Request):
        with store.db() as db:
            row = db.execute("SELECT * FROM users WHERE id=? AND session_epoch=?",
                             (request.session.get("user"), request.session.get("epoch"))).fetchone()
        if row is None:
            raise NeedLogin
        return row

    def admin(row=Depends(user)):
        if row["role"] != "admin":
            raise HTTPException(403, "Only an administrator can open this page.")
        return row

    signed_in, admin_only = [Depends(user)], [Depends(admin)]

    @app.exception_handler(NeedLogin)
    async def to_login(_, __):
        return RedirectResponse("/login", 303)

    @app.exception_handler(HTTPException)
    async def not_found(request, e):
        return page(request, "message.html", status=e.status_code, title=str(e.detail))

    def page(request, template, status=200, **values):
        me = None
        if request.session.get("user"):
            with store.db() as db:
                me = db.execute("SELECT * FROM users WHERE id=? AND session_epoch=?",
                                (request.session["user"], request.session.get("epoch"))).fetchone()
        note = request.session.pop("note", None)
        return templates.TemplateResponse(request, template, {"me": me, "note": note, "side": side(me) if me else None, **values}, status_code=status)

    def side(me) -> dict:
        """What the navigation shows on every page: the domains with their open issues, and whether a mailbox needs attention."""
        with store.db() as db:
            mine = claims.allowed(db, me)
            rows = [dict(r) for r in db.execute(
                "SELECT d.name, count(f.key) AS open, min(CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 END) AS worst, "
                "s.checked_at FROM domains d LEFT JOIN findings f ON f.domain=d.name "
                "AND NOT EXISTS (SELECT 1 FROM acknowledged a WHERE a.domain=f.domain AND a.key=f.key) LEFT JOIN domain_state s ON s.domain=d.name GROUP BY d.name")
                    if mine is None or r["name"] in mine]
        for r in rows:
            r["worst"] = checks.SEVERITIES[r["worst"]] if r["open"] else ""
        boxes = sum(bool(i.get("mailbox")) for i in alerts.system_items(store)) if me["role"] == "admin" else 0
        return {"rows": families(rows), "count": len(rows), "open": sum(r["open"] for r in rows), "boxes": boxes}

    def tell(request, text, place=""):
        """The next page says once what happened, at the top or in one of its sections."""
        request.session["note"] = [text[:400], place]

    def go(path):
        return RedirectResponse(path, 303)

    def log_in(request, row):
        request.session.clear()
        request.session.update(user=row["id"], epoch=row["session_epoch"])

    # --- sign-in -------------------------------------------------------------------------
    # Wrong passwords for a name slow down everybody who types this name, so a stranger could keep its owner out. A browser that has signed
    # in before is therefore counted on its own. Its cookie proves nothing else and does not replace the password.
    devices = URLSafeTimedSerializer(store.session_key, salt="device")

    def device(request, row) -> str:
        """The counter of a browser that this user has signed in with before, or nothing."""
        try:
            user_id, number = devices.loads(request.cookies.get(DEVICE, ""), max_age=YEAR)
        except (BadSignature, ValueError, TypeError):
            return ""
        return f"device {number}" if row and user_id == row["id"] else ""

    def remember(response, row):
        response.set_cookie(DEVICE, devices.dumps([row["id"], secrets.token_hex(16)]), max_age=YEAR, httponly=True, secure=https, samesite="strict",
                            path="/login")
        return response

    @app.get("/healthz")
    def health():
        with store.db() as db:
            db.execute("SELECT 1")
        ok = syncer.alive and monitor.alive and alerter.alive
        return PlainTextResponse("ok" if ok else "a background task stopped", 200 if ok else 503)

    @app.get("/login")
    def login_page(request: Request):
        return page(request, "login.html", setup=not has_user())

    @app.post("/setup")
    def setup(request: Request, code: Annotated[str, Form()], name: Annotated[str, Form()],
              password: Annotated[str, Form()]):
        def again(error, status=400):
            return page(request, "login.html", status, setup=True, error=error)

        if has_user():
            return go("/login")
        if not throttle.allowed():
            return again("Too many attempts. Wait 30 seconds.", 429)
        if not secrets.compare_digest(code.strip().encode(), setup_code.encode()):
            throttle.failed()
            return again("The setup code is wrong. The container log shows it.")
        if len(password) < MIN_PASSWORD or not name.strip():
            return again(f"Enter a name and a password of at least {MIN_PASSWORD} characters.")
        hashed = hasher.hash(password)
        with setup_lock:
            if has_user():
                return go("/login")
            with store.db() as db:
                db.execute("INSERT INTO users (name, password_hash, session_epoch) VALUES (?,?,?)",
                           (name.strip(), hashed, new_epoch()))
                row = db.execute("SELECT * FROM users").fetchone()
        throttle.reset()
        log_in(request, row)
        return remember(go("/"), row)

    @app.post("/login")
    def login(request: Request, name: Annotated[str, Form()], password: Annotated[str, Form()]):
        with store.db() as db:
            row = db.execute("SELECT * FROM users WHERE name=?", (name.strip(),)).fetchone()
        key = device(request, row) or name.strip()
        if not throttle.allowed(key):
            return page(request, "login.html", 429, error="Too many attempts. Wait 30 seconds.")
        try:
            hasher.verify(row["password_hash"] if row else UNKNOWN, password)
            good = row is not None
        except (Argon2Error, InvalidHashError):
            good = False
        if not good:
            throttle.failed(key)
            return page(request, "login.html", 401, error="Name or password is wrong.")
        throttle.reset(key)
        return second_step(request, row)

    def second_step(request, row):
        """After the password: sign in, or ask for the one-time code first."""
        if not row["totp"]:
            log_in(request, row)
            return remember(go("/"), row)
        request.session.clear()
        request.session.update(waiting=row["id"], epoch=row["session_epoch"], at=now())
        return go("/login/code")

    def waiting(request):
        with store.db() as db:
            row = db.execute("SELECT * FROM users WHERE id=? AND session_epoch=? AND totp IS NOT NULL",
                             (request.session.get("waiting"), request.session.get("epoch"))).fetchone()
        if row is None or request.session.get("at", 0) < now() - 300:
            raise NeedLogin
        return row

    @app.get("/login/code")
    def code_page(request: Request):
        waiting(request)
        return page(request, "code.html")

    @app.post("/login/code")
    def login_code(request: Request, code: Annotated[str, Form()]):
        row = waiting(request)
        key = f"code {row['id']}"
        if not throttle.allowed(key):
            return page(request, "code.html", 429, error="Too many attempts. Wait 30 seconds.")
        if not codes.accept(store, row, code):
            throttle.failed(key)
            return page(request, "code.html", 401, error="This code is wrong or was already used. Wait for the next one.")
        throttle.reset(key)
        log_in(request, row)
        return remember(go("/"), row)

    def invitation(token):
        """The open invitation or None. The database holds only a hash of the token."""
        with store.db() as db:
            return db.execute("SELECT i.*, u.name AS name FROM invitations i LEFT JOIN users u ON u.id=i.user_id "
                              "WHERE i.token=? AND i.expires>?", (token_hash(token), now())).fetchone()

    @app.get("/join/{token}")
    def join_page(request: Request, token: str):
        found = invitation(token)
        if found is None:
            raise HTTPException(404, "This link is no longer valid. Ask your administrator for a new one.")
        return page(request, "join.html", name=found["name"])

    @app.post("/join/{token}")
    def join(request: Request, token: str, password: Annotated[str, Form()], name: Annotated[str, Form()] = ""):
        found = invitation(token)
        if found is None:
            raise HTTPException(404, "This link is no longer valid. Ask your administrator for a new one.")
        name = found["name"] or name.strip()[:100]
        if len(password) < MIN_PASSWORD or not name:
            return page(request, "join.html", 400, name=found["name"],
                        error=f"Enter a name and a password of at least {MIN_PASSWORD} characters.")
        hashed = hasher.hash(password)
        with store.db() as db:
            if not found["user_id"] and db.execute("SELECT 1 FROM users WHERE name=?", (name,)).fetchone():
                return page(request, "join.html", 400, name=None, error="This name is taken. Choose another one.")
            if not db.execute("DELETE FROM invitations WHERE token=?", (token_hash(token),)).rowcount:
                raise HTTPException(404, "This link has already been used.")
            if found["user_id"]:
                db.execute("UPDATE users SET password_hash=?, session_epoch=? WHERE id=?", (hashed, new_epoch(), found["user_id"]))
            else:
                db.execute("INSERT INTO users (name, password_hash, session_epoch, role, email) VALUES (?,?,?,?,?)",
                           (name, hashed, new_epoch(), found["role"], found["email"]))
            row = db.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
        throttle.reset(name)
        return second_step(request, row)

    def account_page(request, status=200, **values):
        return page(request, "account.html", status, smtp_on=bool(alerts.settings(store)), day=weekly.DAYS[weekly.settings(store)["day"]], **values)

    @app.get("/account", dependencies=signed_in)
    def account(request: Request):
        return account_page(request)

    def password_error(me, password) -> str:
        key = f"account {me['id']}"  # apart from the sign-in, where strangers can use up the attempts
        if not throttle.allowed(key):
            return "Too many attempts. Wait 30 seconds."
        try:
            hasher.verify(me["password_hash"], password)
        except (Argon2Error, InvalidHashError):
            throttle.failed(key)
            return "The current password is wrong."
        throttle.reset(key)
        return ""

    def code_setup(request, secret, name, status=200, error=""):
        return page(request, "code.html", status, qr=codes.qr(secret, name), secret=secret, error=error)

    @app.post("/account/code")
    def start_code(request: Request, password: Annotated[str, Form()], me=Depends(user)):
        if error := password_error(me, password):
            return account_page(request, 400, error=error, failed="codes")
        if me["totp"]:
            return go("/account")
        secret = codes.new_secret()
        with store.db() as db:
            db.execute("UPDATE users SET totp_new=? WHERE id=?", (store.encrypt({"secret": secret}), me["id"]))
        return code_setup(request, secret, me["name"])

    @app.post("/account/code/confirm")
    def confirm_code(request: Request, code: Annotated[str, Form()], me=Depends(user)):
        if not me["totp_new"] or me["totp"]:
            return go("/account")
        secret = store.decrypt(me["totp_new"])["secret"]
        step = codes.match(secret, code, 0)
        if not step:
            return code_setup(request, secret, me["name"], 400, "This code does not fit. Check that the clocks of the phone and the server are right.")
        recovery = codes.new_recovery()
        with store.db() as db:
            db.execute("UPDATE users SET totp=totp_new, totp_new=NULL, totp_used=?, recovery=?, session_epoch=? WHERE id=?",
                       (step, json.dumps([codes.digest(c) for c in recovery]), new_epoch(), me["id"]))
            row = db.execute("SELECT * FROM users WHERE id=?", (me["id"],)).fetchone()
        log_in(request, row)  # every other session of this person ends
        return page(request, "code.html", recovery=recovery)

    @app.post("/account/code/off")
    def stop_code(request: Request, password: Annotated[str, Form()], me=Depends(user)):
        if error := password_error(me, password):
            return account_page(request, 400, error=error, failed="codes")
        no_codes(me["id"])
        tell(request, "One-time codes are off.")
        return go("/account")

    def no_codes(user_id):
        with store.db() as db:
            db.execute("UPDATE users SET totp=NULL, totp_new=NULL, recovery=NULL WHERE id=?", (user_id,))

    @app.post("/account/password")
    def change_password(request: Request, old: Annotated[str, Form()], new: Annotated[str, Form()], me=Depends(user)):
        error = password_error(me, old)
        if not error and len(new) < MIN_PASSWORD:
            error = f"The new password needs at least {MIN_PASSWORD} characters."
        if error:
            return account_page(request, 400, error=error, failed="password")
        with store.db() as db:
            db.execute("UPDATE users SET password_hash=?, session_epoch=? WHERE id=?", (hasher.hash(new), new_epoch(), me["id"]))
            row = db.execute("SELECT * FROM users WHERE id=?", (me["id"],)).fetchone()
        log_in(request, row)  # every other session of this person ends
        return account_page(request, done="The password was changed.")

    @app.post("/account/alerts")
    def my_alerts(request: Request, on: Annotated[str, Form()] = "", me=Depends(user)):
        with store.db() as db:
            db.execute("UPDATE users SET alerts=? WHERE id=?", (int(on == "yes" and bool(me["email"])), me["id"]))
        tell(request, "Email alerts for you are on." if on == "yes" and me["email"] else "Email alerts for you are off.")
        return go("/account")

    @app.post("/account/weekly")
    def my_weekly(request: Request, on: Annotated[str, Form()] = "", me=Depends(user)):
        wanted = on == "yes" and bool(me["email"])
        with store.db() as db:
            db.execute("UPDATE users SET weekly=? WHERE id=?", (int(wanted), me["id"]))
        tell(request, f"The weekly status mail for you is {'on' if wanted else 'off'}.")
        return go("/account")

    @app.post("/logout", dependencies=signed_in)
    def logout(request: Request):
        with store.db() as db:
            db.execute("UPDATE users SET session_epoch=? WHERE id=?", (new_epoch(), request.session["user"]))
        request.session.clear()
        return go("/login")

    # --- overview ------------------------------------------------------------------------

    @app.get("/")
    def overview(request: Request, severity: str = "", me=Depends(user)):
        return overview_page(request, me, severity=severity if severity in checks.SEVERITIES else "")

    def overview_page(request, me, code=200, error="", typed="", severity=""):
        since = now() - 30 * 86400
        with store.db() as db:
            mailboxes = db.execute("SELECT * FROM mailboxes ORDER BY name").fetchall()
            domains = [dict(r) for r in db.execute(
                "SELECT d.*, count(DISTINCT r.id) AS reports, coalesce(sum(x.count),0) AS mails, "
                "coalesce(sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count END),0) AS passed, "
                "coalesce(sum(CASE WHEN x.spf_aligned THEN x.count END),0) AS spf, coalesce(sum(CASE WHEN x.dkim_aligned THEN x.count END),0) AS dkim, "
                "(SELECT max(end) FROM reports WHERE domain=d.name) AS latest "
                "FROM domains d LEFT JOIN reports r ON r.domain=d.name AND r.end>=? "
                "LEFT JOIN records x ON x.report=r.id GROUP BY d.name ORDER BY d.name", (since,))]
            unclaimed = db.execute(
                "SELECT domain, count(*) AS n, min(received) AS first, max(received) AS last "
                "FROM messages WHERE status='unclaimed' GROUP BY domain ORDER BY n DESC LIMIT 200").fetchall()
            states = {r["domain"]: state(r) for r in db.execute("SELECT * FROM domain_state")}
            # With max(), SQLite takes the other columns from the same row.
            changed = {r["domain"]: dict(r) for r in db.execute("SELECT domain, max(at) AS at, outcome FROM dns_changes GROUP BY domain")}
            findings, known = status.findings(db)
            back = senders.returned(db)
            mine = claims.allowed(db, me)
            waiting = db.execute("SELECT c.*, u.name AS person FROM claims c JOIN users u ON u.id=c.user_id "
                                 "WHERE c.proven_at IS NULL AND (? OR c.user_id=?) ORDER BY c.created_at",
                                 (mine is None, me["id"])).fetchall()
            if mine is not None:
                domains = [d for d in domains if d["name"] in mine]
            graph = chart.daily(db, [d["name"] for d in domains], now(), 30) if len(domains) > 1 else None
        total = dict.fromkeys(("mails", "passed", "spf", "dkim", "again"), 0)
        for d in domains:
            again = back.get(d["name"], (0, 0, 0, 0))
            for field, less in zip(("mails", "passed", "spf", "dkim"), again):
                d[field] -= less
                total[field] += d[field]
            total["again"] += again[0]
            facts = states[d["name"]]["facts"] if d["name"] in states else {}
            d["goal"] = senders.goal(d["name"], d["use"], facts.get("dmarc"))
        total["both"] = total["spf"] + total["dkim"] - total["passed"]
        system = alerts.system_items(store)
        lost = any(i["key"].startswith("mailbox-lost") for i in system)
        if mine is not None:
            findings, known = ([f for f in some if f["domain"] in mine] for some in (findings, known))
            mailboxes, unclaimed, system = [], [], []
        for name, current in states.items():
            current["areas"] = status.shown_areas(current["areas"], *([f for f in some if f["domain"] == name] for some in (findings, known)))
        return page(request, "overview.html", code, known=known, error=error, typed=typed, mailboxes=mailboxes, domains=domains, rows=families(domains), unclaimed=unclaimed, states=states,
                    changed=changed, total=total,
                    first=findings[0] if findings else None, counts={s: sum(f["severity"] == s for f in findings) for s in checks.SEVERITIES}, severity=severity,
                    findings=(shown := [f for f in findings if severity in ("", f["severity"])])[:LISTED], more=len(shown[LISTED:]), listed=len(findings),
                    troubled=len({f["domain"] for f in findings}), chart=graph, system=system, lost=lost, waiting=waiting,
                    alert_error=json.loads(store.setting("alert_error") or "null"),
                    # A reload would lose the entry.
                    refresh=not error and (any(m["progress"] for m in mailboxes) or any(
                        d["name"] not in states or not states[d["name"]]["checked_at"] for d in domains)))

    @app.get("/summary")
    def summary(request: Request, me=Depends(user)):
        with store.db() as db:
            return summary_page(request, db, claims.allowed(db, me))

    @app.get("/domains/{name}/summary")
    def domain_summary(request: Request, name: str, me=Depends(user)):
        domain(name, me)
        with store.db() as db:
            return summary_page(request, db, {name}, name)

    def summary_page(request, db, wanted, one=""):
        """For people who decide but do not run the mail system. Made to be printed."""
        found, since = status.collect(db, wanted), now() - 30 * 86400
        seen = [s["name"] for s in found]
        problems = sorted((f for s in found for f in (s["findings"] if one else s["serious"])),
                          key=lambda f: (checks.SEVERITIES.index(f["severity"]), f["domain"], f["title"]))
        changes = sorted((c for s in found for c in status.changes(db, s["name"], since)), key=lambda c: -c["at"])
        return page(request, "summary.html", one=one, found=found, problems=problems, changes=changes, uses=senders.USES,
                    mails=sum(s["mails"] for s in found), passed=sum(s["passed"] for s in found), safe=sum(s["protection"][0] == "good" for s in found),
                    serious=sum(len(s["serious"]) for s in found), act=[s for s in found if s["needs"]],
                    chart=chart.daily(db, one or seen, now(), 30), at=now(), since=since)

    # --- mailboxes -----------------------------------------------------------------------

    @app.get("/mailboxes", dependencies=admin_only)
    def list_mailboxes(request: Request):
        with store.db() as db:
            rows = db.execute("SELECT * FROM mailboxes ORDER BY name").fetchall()
        return page(request, "mailboxes.html", mailboxes=rows, system=[i for i in alerts.system_items(store) if i.get("mailbox")],
                    refresh=any(m["progress"] for m in rows))

    def mailbox(mailbox_id):
        with store.db() as db:
            row = db.execute("SELECT * FROM mailboxes WHERE id=?", (mailbox_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "This mailbox connection does not exist.")
        return row

    def certificate():
        """One key pair waits for the next Exchange Online connection, so the app can be prepared first."""
        blob = store.setting("next_certificate")
        if blob is None:
            store.set_setting("next_certificate", store.encrypt(new_certificate()).decode())
            blob = store.setting("next_certificate")
        return store.decrypt(blob.encode())

    def public(cert):
        return {k: cert[k] for k in ("certificate", "expires", "thumbprint")}

    def form_page(request, kind, values, row=None, error=None):
        cert = None
        if kind == "graph":
            cert = public(store.decrypt(row["secret"]) if row else certificate())
        return page(request, "mailbox_form.html", 400 if error else 200, kind=kind, v=values, row=row,
                    error=error, cert=cert)

    @app.get("/mailboxes/new", dependencies=admin_only)
    def new_mailbox(request: Request, kind: str = ""):
        if kind not in KINDS:
            return page(request, "mailbox_kind.html")
        return form_page(request, kind, {})

    @app.get("/mailboxes/certificate.cer", dependencies=admin_only)
    def next_certificate():
        return cert_file(certificate())

    @app.get("/mailboxes/{mailbox_id}/certificate.cer", dependencies=admin_only)
    def mailbox_certificate(mailbox_id: int):
        row = mailbox(mailbox_id)
        if row["kind"] != "graph":
            raise HTTPException(404, "This connection has no certificate.")
        return cert_file(store.decrypt(row["secret"]))

    @app.post("/mailboxes/{mailbox_id}/certificate", dependencies=admin_only)
    def renew_certificate(mailbox_id: int):
        """Prepare a second certificate. The present one stays in use until the new one has passed the test."""
        row = mailbox(mailbox_id)
        if row["kind"] != "graph":
            raise HTTPException(404, "This connection has no certificate.")
        secret = {**store.decrypt(row["secret"]), "next": new_certificate()}
        with store.db() as db:
            db.execute("UPDATE mailboxes SET secret=? WHERE id=? AND secret=?", (store.encrypt(secret), mailbox_id, row["secret"]))
        return go(f"/mailboxes/{mailbox_id}#certificate")

    def prepared(row):
        following = store.decrypt(row["secret"]).get("next") if row["kind"] == "graph" else None
        if not following:
            raise HTTPException(404, "No new certificate is prepared for this connection.")
        return following

    @app.get("/mailboxes/{mailbox_id}/next-certificate.cer", dependencies=admin_only)
    def prepared_certificate(mailbox_id: int):
        return cert_file(prepared(mailbox(mailbox_id)))

    @app.post("/mailboxes/{mailbox_id}/certificate/use", dependencies=admin_only)
    def use_certificate(request: Request, mailbox_id: int):
        row = mailbox(mailbox_id)
        following = prepared(row)
        try:
            with connect("graph", json.loads(row["config"]), following) as c:
                list(c.checks())
        except StepError as e:
            return mailbox_page(request, row, 400, renewal={"text": e.advice, "detail": e.detail})
        with store.db() as db:
            changed = db.execute("UPDATE mailboxes SET secret=? WHERE id=? AND secret=?",
                                 (store.encrypt(following), mailbox_id, row["secret"])).rowcount
        if not changed:
            raise HTTPException(409, "The connection was changed meanwhile. Please try again.")
        if row["enabled"]:
            syncer.request(mailbox_id)
        return go(f"/mailboxes/{mailbox_id}?renewed=1#certificate")

    def cert_file(cert):
        return Response(cert["certificate"], media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="aegis.cer"'})

    async def read_form(request: Request):
        return dict(await request.form())

    @app.post("/mailboxes", dependencies=admin_only)
    def create_mailbox(request: Request, form: Annotated[dict, Depends(read_form)]):
        kind = form.get("kind")
        if kind not in KINDS:
            raise HTTPException(400, "Unknown kind of mailbox.")
        try:
            config = clean_config(kind, form)
            if kind != "graph" and not form.get("password"):
                raise ValueError("Please enter the password.")
        except ValueError as e:
            return form_page(request, kind, form, error=str(e))
        secret = certificate() if kind == "graph" else {"password": form["password"]}
        name = str(form.get("name", "")).strip()[:100] or config.get("mailbox") or config["username"]
        with store.db() as db:
            new_id = db.execute("INSERT INTO mailboxes (name, kind, config, secret) VALUES (?,?,?,?)",
                                (name, kind, json.dumps(config), store.encrypt(secret))).lastrowid
            if kind == "graph":
                db.execute("DELETE FROM settings WHERE key='next_certificate'")
        tell(request, "The connection is saved. Test it now.")
        return go(f"/mailboxes/{new_id}")

    @app.get("/mailboxes/{mailbox_id}/edit", dependencies=admin_only)
    def edit_mailbox(request: Request, mailbox_id: int):
        row = mailbox(mailbox_id)
        return form_page(request, row["kind"], {**json.loads(row["config"]), "name": row["name"]}, row)

    @app.post("/mailboxes/{mailbox_id}/edit", dependencies=admin_only)
    def save_mailbox(request: Request, mailbox_id: int, form: Annotated[dict, Depends(read_form)]):
        row = mailbox(mailbox_id)
        old = json.loads(row["config"])
        try:
            config = clean_config(row["kind"], form)
            secret = store.decrypt(row["secret"])
            if row["kind"] != "graph":
                if form.get("password"):
                    secret = {"password": form["password"]}
                elif config["server"] != old["server"]:
                    raise ValueError("The server changed. Please enter the password again.")
        except ValueError as e:
            return form_page(request, row["kind"], form, row, str(e))
        name = str(form.get("name", "")).strip()[:100] or row["name"]
        with store.db() as db:
            db.execute("UPDATE mailboxes SET name=?, config=?, secret=?, enabled=0, trusted=0, test_result=NULL, last_error=NULL, "
                       "full_scan_at=NULL, scan_request=scan_request+1 WHERE id=?",
                       (name, json.dumps(config), store.encrypt(secret), mailbox_id))
            db.execute("DELETE FROM reporters WHERE mailbox_id=?", (mailbox_id,))  # it may be another mailbox now
        tell(request, "The connection is saved. Test it again, because AEGIS reads the mailbox only after a passed test.")
        return go(f"/mailboxes/{mailbox_id}")

    @app.get("/mailboxes/{mailbox_id}", dependencies=admin_only)
    def show_mailbox(request: Request, mailbox_id: int, renewed: str = ""):
        return mailbox_page(request, mailbox(mailbox_id), renewed=bool(renewed))

    def mailbox_page(request, row, status=200, **values):
        mailbox_id = row["id"]
        config = json.loads(row["config"])
        secret = store.decrypt(row["secret"])
        with store.db() as db:
            found = db.execute(
                f"SELECT r.org, r.sent_by, count(*) AS n, sum(coalesce(r.auth='pass', 0)) AS proven, {CHOSEN} AS trusted, "
                "sum((SELECT coalesce(sum(count), 0) FROM records WHERE report=r.id)) AS mails, "
                f"sum(CASE WHEN {senders.TRUSTED} THEN (SELECT coalesce(sum(count), 0) FROM records WHERE report=r.id) ELSE 0 END) AS counted, "
                f"sum({CHOSEN} AND NOT {senders.TRUSTED}) AS refused "
                "FROM reports r WHERE r.mailbox_id=? AND r.end>=? GROUP BY r.org, r.sent_by ORDER BY mails DESC, r.org LIMIT 500",
                (mailbox_id, now() - 30 * 86400)).fetchall()
            tls = db.execute(f"SELECT r.org, r.sent_by, count(*) AS n, sum(coalesce(r.auth='pass', 0)) AS proven, {CHOSEN} AS trusted, 0 AS mails, 0 AS counted, "
                             f"sum({CHOSEN} AND NOT {incoming.TLS_TRUSTED}) AS refused FROM tls_reports r WHERE r.mailbox_id=? AND r.end>=? "
                             "GROUP BY r.org, r.sent_by ORDER BY n DESC, r.org LIMIT 200", (mailbox_id, now() - 30 * 86400)).fetchall()
        known = {(r["org"], r["sent_by"]): {**dict(r), "tls": 0} for r in found}
        for r in tls:  # one line for each reporter, because the choice covers both kinds of reports
            entry = known.setdefault((r["org"], r["sent_by"]), {**dict(r), "n": 0, "proven": 0, "refused": 0, "tls": 0})
            entry |= {"tls": r["n"], **{k: entry[k] + r[k] for k in ("n", "proven", "refused")}}
        reporters = [{**r, "value": json.dumps([r["org"], r["sent_by"] or ""])} for r in known.values()]
        mails = sum(r["mails"] for r in reporters)
        covered = sum(r["counted"] for r in reporters) / mails if mails else 0
        return page(request, "mailbox.html", status, m=row, reporters=reporters, covered=covered, c=config, script=script(row["kind"], config),
                    cert=public(secret) if row["kind"] == "graph" else None, stats=stats(mailbox_id),
                    following=public(secret["next"]) if secret.get("next") else None, refresh=bool(row["progress"]), **values)

    def stats(mailbox_id):
        with store.db() as db:
            return {
                "status": {r[0]: r[1] for r in db.execute(
                    "SELECT status, count(*) FROM messages WHERE mailbox_id=? GROUP BY status", (mailbox_id,))},
                "waiting": db.execute("SELECT count(*) FROM retries WHERE mailbox_id=?", (mailbox_id,)).fetchone()[0],
                "auth": {r[0]: r[1] for r in db.execute(
                    "SELECT auth, count(*) FROM messages WHERE mailbox_id=? AND auth IS NOT NULL AND status!='ignored' "
                    "GROUP BY auth", (mailbox_id,))},
                "errors": [dict(r) for r in db.execute(
                    "SELECT detail, count(*) AS n, max(received) AS last FROM (SELECT detail, received FROM messages WHERE mailbox_id=? "
                    "AND detail IS NOT NULL UNION ALL SELECT detail, received FROM retries WHERE mailbox_id=?) "
                    "GROUP BY detail ORDER BY n DESC LIMIT 20", (mailbox_id, mailbox_id))],
                "oldest": db.execute("SELECT min(received) FROM messages WHERE mailbox_id=? AND status!='ignored'",
                                     (mailbox_id,)).fetchone()[0],
            }

    @app.post("/mailboxes/{mailbox_id}/test", dependencies=admin_only)
    def test_mailbox(request: Request, mailbox_id: int):
        mailbox(mailbox_id)
        passed = sync.run_test(store, mailbox_id)
        if passed:
            syncer.request(mailbox_id)
        tell(request, "The test passed. AEGIS reads the mailbox now." if passed else "The test is finished, but a step failed. See below.")
        return go(f"/mailboxes/{mailbox_id}")

    @app.post("/mailboxes/{mailbox_id}/trust", dependencies=admin_only)
    def trust_mailbox(request: Request, mailbox_id: int, trusted: Annotated[str, Form()] = ""):
        with store.db() as db:
            db.execute("UPDATE mailboxes SET trusted=? WHERE id=?", (int(trusted == "yes"), mailbox_id))
        tell(request, "AEGIS trusts all reporters of this mailbox." if trusted == "yes" else "Now tick the reporters you trust and save.", "trust")
        return go(f"/mailboxes/{mailbox_id}#trust")

    @app.post("/mailboxes/{mailbox_id}/reporters", dependencies=admin_only)
    def trust_reporters(request: Request, mailbox_id: int, shown: Annotated[list[str], Form()], reporter: Annotated[list[str] | None, Form()] = None):
        """Changes only the reporters that the page showed. Others may have appeared meanwhile."""
        mailbox(mailbox_id)
        try:
            pairs = {value: tuple(map(str, json.loads(value))) for value in shown}
            if any(len(pair) != 2 for pair in pairs.values()):
                raise ValueError
        except (ValueError, TypeError) as e:
            raise HTTPException(400, "This choice is not valid.") from e
        chosen = [pairs[value] for value in reporter or [] if value in pairs]
        with store.db() as db:
            db.executemany("DELETE FROM reporters WHERE mailbox_id=? AND org=? AND sent_by=?", [(mailbox_id, *pair) for pair in pairs.values()])
            db.executemany("INSERT OR IGNORE INTO reporters SELECT ?,?,? WHERE EXISTS (SELECT 1 FROM reports WHERE mailbox_id=? AND org=?) "
                           "OR EXISTS (SELECT 1 FROM tls_reports WHERE mailbox_id=? AND org=?)",
                           [(mailbox_id, *pair, mailbox_id, pair[0], mailbox_id, pair[0]) for pair in chosen])
        tell(request, "Your choice of reporters is saved.", "trust")
        return go(f"/mailboxes/{mailbox_id}#trust")

    @app.post("/mailboxes/{mailbox_id}/read", dependencies=admin_only)
    def read_mailbox(request: Request, mailbox_id: int):
        if mailbox(mailbox_id)["enabled"]:
            syncer.request(mailbox_id)
            tell(request, "AEGIS starts to read the mailbox.")
        return go(f"/mailboxes/{mailbox_id}")

    @app.post("/mailboxes/{mailbox_id}/delete", dependencies=admin_only)
    def delete_mailbox(request: Request, mailbox_id: int, confirm: Annotated[str, Form()] = ""):
        row = mailbox(mailbox_id)
        if confirm != "yes":
            raise HTTPException(400, "Tick the box to confirm the removal.")
        with store.db() as db:
            # Its reports stay, and forged ones must not become trusted by losing their mailbox.
            db.execute(f"UPDATE reports AS r SET vouched={senders.TRUSTED} WHERE mailbox_id=?", (mailbox_id,))
            db.execute(f"UPDATE tls_reports AS r SET vouched={incoming.TLS_TRUSTED} WHERE mailbox_id=?", (mailbox_id,))
            db.execute("DELETE FROM mailboxes WHERE id=?", (mailbox_id,))
        tell(request, f"The connection {row['name']} was removed. Its reports stay.")
        return go("/mailboxes")

    @app.get("/mailboxes/{mailbox_id}/result.txt", dependencies=admin_only)
    def result(mailbox_id: int):
        """A test result that can be passed on: no names, addresses, servers or credentials."""
        row = mailbox(mailbox_id)
        config = json.loads(row["config"])
        s = stats(mailbox_id)
        lines = [f"AEGIS {__version__} test result", f"Kind: {row['kind']}", f"Tested: {_time(row['tested_at'])}",
                 f"Folder: {'inbox' if not config['folder'] else 'other than the inbox'}"]
        if row["kind"] == "ews":
            lines.append(f"Sign-in method: {config['auth']}, own certificate supplied: {'yes' if config['ca'] else 'no'}")
        lines.append("")
        for step in json.loads(row["test_result"] or "[]"):
            state = {True: "OK", False: "FAILED", None: "NOTE"}[step["ok"]]
            lines.append(f"{state:7}{step['step']}: {step['text']}" + (f" [{step['detail']}]" if step["detail"] else ""))
        lines += ["", f"Last complete read: {_time(row['last_ok'])}", f"Whole window read: {_time(row['full_scan_at'])}",
                  f"Oldest report mail: {_time(s['oldest'])}",
                  "Messages: " + (", ".join(f"{k} {v}" for k, v in s["status"].items()) or "none")
                  + (f", refused by the server {s['waiting']}" if s["waiting"] else ""),
                  "DMARC result in the mail header: " + (", ".join(f"{k} {v}" for k, v in s["auth"].items()) or "none read")]
        if row["last_error"]:
            e = json.loads(row["last_error"])
            lines.append(f"Last error: {e['step']}: {e['text']} [{e['detail']}]")
        lines += [f"Unreadable: {e['n']} x {e['detail']}" for e in s["errors"]]
        with store.db() as db:
            private = [r[0] for r in db.execute("SELECT name FROM domains UNION SELECT domain FROM messages WHERE domain IS NOT NULL")]
        private += [config.get(k, "") for k in ("server", "mailbox", "control_mailbox", "username", "folder",
                                                "tenant_id", "app_id", "object_id")]
        private += config.get("username", "").split("\\") + [p for p in config["folder"].split("/")]
        text = "\n".join(lines) + "\n"
        text = ADDRESS.sub("<address>", text)
        for word in sorted({p for p in private if len(p) > 2}, key=len, reverse=True):
            text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", "<hidden>", text, flags=re.I)
        return PlainTextResponse(text)

    # --- domains -------------------------------------------------------------------------

    @app.post("/domains")
    def add_domain(request: Request, name: Annotated[str, Form()], me=Depends(user)):
        typed = name[:300]
        try:
            name = clean_domain(name)
            if me["role"] != "admin":
                with store.db() as db:
                    if name in claims.allowed(db, me):
                        return go(f"/domains/{name}")
                claims.start(store, me["id"], name)
                monitor.wake()
                return go(f"/claims/{name}")
        except ValueError as e:
            return overview_page(request, me, 400, str(e), typed)
        sync.add_domain(store, name)
        tell(request, f"AEGIS now watches {name}.")
        monitor.request(name)
        read_all()
        return go(f"/domains/{name}")

    @app.get("/claims/{name}")
    def show_claim(request: Request, name: str, looked: str = "", me=Depends(user)):
        with store.db() as db:
            row = db.execute("SELECT * FROM claims WHERE user_id=? AND domain=?", (me["id"], name)).fetchone()
        if row is None:
            raise HTTPException(404, "This domain is not waiting for proof.")
        if row["proven_at"]:
            return go(f"/domains/{name}")
        preview = json.loads(row["preview"] or "null")
        if preview and preview.get("findings"):
            preview["findings"].sort(key=lambda f: ("critical", "high", "medium", "info").index(f["severity"]))
        return page(request, "claim.html", c=row, record=f'{claims.label(name)}. TXT "{claims.value(row["code"])}"',
                    preview=preview, looked=looked if looked in ("missing", "unknown") else "",
                    refresh=row["preview"] is None)

    @app.post("/claims/{name}/check")
    def check_claim(request: Request, name: str, me=Depends(user)):
        outcome = claims.look(store, monitor.make_dns(), me["id"], name)
        if outcome != "proven":
            return go(f"/claims/{name}?looked={outcome}")
        tell(request, f"You have proven that you control {name}.")
        monitor.request(name)
        read_all()
        return go(f"/domains/{name}")

    @app.post("/claims/{name}/remove")
    def remove_claim(request: Request, name: str, me=Depends(user)):
        """Give up a domain that waits for proof, or leave one. Its data stays for the others."""
        with store.db() as db:
            if db.execute("DELETE FROM claims WHERE user_id=? AND domain=?", (me["id"], name)).rowcount:
                tell(request, f"{name} was removed from your domains.")
        return go("/")

    @app.post("/claims/{name}/decide", dependencies=admin_only)
    def decide_claim(request: Request, name: str, person: Annotated[int, Form()], decision: Annotated[str, Form()]):
        if decision == "approve" and claims.grant(store, person, name, "administrator"):
            monitor.request(name)
            read_all()
            tell(request, f"The access to {name} was approved.")
        elif decision == "refuse":
            with store.db() as db:
                db.execute("DELETE FROM claims WHERE user_id=? AND domain=? AND proven_at IS NULL", (person, name))
            tell(request, f"The access to {name} was refused.")
        elif decision == "revoke":
            with store.db() as db:
                db.execute("DELETE FROM claims WHERE user_id=? AND domain=?", (person, name))
            tell(request, "The access was ended.")
            return go(f"/domains/{name}/manage")
        return go("/")

    def domain(name, me):
        """The domain, if this person may see it. Others get the same answer as for an unknown name."""
        with store.db() as db:
            row = db.execute("SELECT * FROM domains WHERE name=?", (name,)).fetchone()
            mine = claims.allowed(db, me)
        if row is None or mine is not None and name not in mine:
            raise HTTPException(404, "This domain has not been added.")
        return row

    def domain_state(name):
        with store.db() as db:
            row = db.execute("SELECT * FROM domain_state WHERE domain=?", (name,)).fetchone()
        return state(row) if row else None

    def domain_page(request, row, view, current, status=200, **values):
        waiting = not values.get("error") and view in ("overview", "dns", "incoming") and (not current or not current["checked_at"])
        return page(request, "domain.html" if view == "overview" else f"domain_{view}.html", status, d=row, state=current, view=view,
                    views=VIEWS, refresh=waiting, **values)

    def known_senders(db, name, current):
        return senders.groups(db, name, current["facts"].get("in_spf", ()) if current else ())

    @app.get("/domains/{name}")
    def show_domain(request: Request, name: str, policy: str = "", me=Depends(user)):
        row, current = domain(name, me), domain_state(name)
        with store.db() as db:
            findings, known = status.findings(db, name)
            found = known_senders(db, name, current)
            step = senders.advice(db, name, current, found, row["use"]) if current and current["checked_at"] else None
            again = senders.returned(db, name).get(name, (0, 0))
            servers = db.execute("SELECT value FROM dns_records WHERE domain=? AND kind='MX'", (name,)).fetchone()
        dmarc = current["facts"].get("dmarc") if current else None
        no_spf = any(f["key"] == "spf-missing" for f in findings + known)
        # The use changes nothing for a subdomain that follows the policy of another domain.
        ask_use = bool(current and current["checked_at"] and not current["internal"] and (no_spf or not step or step["state"] != "inherited"))
        unused = ask_use and no_spf and not row["use"] and senders.looks_unused(current, found)
        receives = bool(servers) and any(v.split()[-1] != "." for v in json.loads(servers["value"] or "[]"))
        about = {"facts": current["facts"] if current else {}, "areas": current["areas"] if current else {}, "internal": bool(current and current["internal"]),
                 "checked": bool(current and current["checked_at"]), "findings": findings, "acknowledged": known, "step": step}
        if current:
            current["areas"] = status.shown_areas(current["areas"], findings, known)
        return domain_page(request, row, "overview", current, findings=findings, known=known, protection=status.protection(about), next_step=status.next_step(about),
                           counts={s: sum(f["severity"] == s for f in findings) for s in checks.SEVERITIES},
                           map=mailmap.picture(found, dmarc, policy), choices=senders.DECISIONS, handed=again[0], ask_use=ask_use, unused=unused, receives=receives, step=step,
                           np_record=senders.record_with_np(dmarc["record"]) if dmarc else "", ask=sum(g["ask"] for g in found),
                           mails=sum(g["mails"] for g in found) - again[0], passed=sum(g["passed"] for g in found) - again[1],
                           again=again[0], uses=senders.USES, untrusted=sum(g["untrusted"] for g in found))

    @app.post("/domains/{name}/use")
    def save_use(request: Request, name: str, use: Annotated[str, Form()], me=Depends(user)):
        domain(name, me)
        if use not in senders.USES:
            raise HTTPException(400, "This choice does not exist.")
        with store.db() as db:
            db.execute("UPDATE domains SET use=? WHERE name=?", (use, name))
        monitor.request(name)  # the advice for a missing SPF record depends on it
        tell(request, "The use of the domain is saved.", "use")
        return go(f"/domains/{name}#use")

    @app.post("/domains/{name}/changes")
    def note_change(request: Request, name: str, change: Annotated[int, Form()], note: Annotated[str, Form()] = "", me=Depends(user)):
        domain(name, me)
        note = " ".join(note.split())[:500]
        with store.db() as db:
            db.execute("UPDATE dns_changes SET note=?, note_by=? WHERE id=? AND domain=?", (note, me["name"] if note else "", change, name))
        tell(request, "The comment is saved." if note else "The comment was removed.", "changes")
        return go(f"/domains/{name}/dns#changes")

    @app.post("/domains/{name}/changes/confirm")
    def confirm_change(request: Request, name: str, change: Annotated[int, Form()], me=Depends(user)):
        """Somebody meant this change. Earlier steps of the same record belong to it, later ones do not."""
        domain(name, me)
        with store.db() as db:
            row = db.execute("SELECT kind, name FROM dns_changes WHERE id=? AND domain=?", (change, name)).fetchone()
            if row is None or row["kind"] not in watch.CRUCIAL:
                raise HTTPException(404, "This change does not exist.")
            db.execute("UPDATE dns_changes SET confirmed_by=? WHERE domain=? AND kind=? AND name=? AND id<=? AND confirmed_by IS NULL",
                       (me["name"], name, row["kind"], row["name"], change))
            db.execute("DELETE FROM findings WHERE domain=? AND key=?", (name, f"{watch.CRUCIAL[row['kind']][0]}:{change}"))
        tell(request, f"You confirmed the change of {row['kind']} at {row['name']}.")
        monitor.request(name)
        return go(f"/domains/{name}")

    @app.post("/domains/{name}/acknowledge")
    def acknowledge(request: Request, name: str, key: Annotated[str, Form()], severity: Annotated[str, Form()] = "", note: Annotated[str, Form()] = "",
                    undo: Annotated[str, Form()] = "", back: Annotated[str, Form()] = "", me=Depends(user)):
        """Somebody knows a finding and accepts it, for everybody who sees the domain. It stays on the page of the domain."""
        domain(name, me)
        with store.db() as db:
            found = db.execute("SELECT * FROM findings WHERE domain=? AND key=?", (name, key)).fetchone()
            if found is None:
                tell(request, "This issue is no longer present.")
            elif undo:
                db.execute("DELETE FROM acknowledged WHERE domain=? AND key=?", (name, key))
                tell(request, f"This issue is open again: {found['title']}.")
            elif key.startswith("change-"):
                raise HTTPException(400, "Confirm this change instead of acknowledging it.")
            elif found["severity"] != severity:  # a check in between changed what this person has read
                tell(request, "This issue has changed in the meantime. Read it again before you acknowledge it.")
            else:
                db.execute("INSERT OR REPLACE INTO acknowledged (domain, key, area, severity, about, person, note, at) VALUES (?,?,?,?,?,?,?,?)",
                           (name, key, found["area"], severity, found["about"], me["name"], " ".join(note.split())[:500], now()))
                tell(request, f"Acknowledged: {found['title']}. It stays on the page of {name}.")
        return go(f"/domains/{name}" if not back else f"/?severity={back}" if back in checks.SEVERITIES else "/")

    @app.get("/domains/{name}/senders")
    def show_senders(request: Request, name: str, me=Depends(user)):
        row, current = domain(name, me), domain_state(name)
        with store.db() as db:
            found, networks = known_senders(db, name, current), flow.networks(db, name, now())
        large, small = flow.split(networks)
        return domain_page(request, row, "senders", current, senders=found, known={g["sender"]: g for g in found}, choices=senders.DECISIONS,
                           large=large, small=small, ask=sum(g["ask"] for g in found), flow=flow.picture(name, networks), networks_date=origin.as_of())

    @app.get("/domains/{name}/senders.csv")
    def download_senders(name: str, me=Depends(user)):
        domain(name, me)
        with store.db() as db:
            found = known_senders(db, name, domain_state(name))

        text = io.StringIO()
        table = csv.writer(text)
        table.writerow(["Sender", "Networks", "Role", "Mails", "Pass DMARC", "Fail DMARC", "SPF aligned", "DKIM aligned", "Addresses", "Largest addresses"])
        for g in sorted(found, key=lambda g: -g["mails"]):
            role = senders.DECISIONS["gateway"] if g["gateway"] else senders.DECISIONS.get(g["decision"], "Not decided" if g["ask"] else "")
            table.writerow(map(cell, [g["sender"], "; ".join(g["networks"]), role, g["mails"], g["passed"], g["failed"], g["spf"], g["dkim"],
                                      g["count"], " ".join(g["ips"])]))
        return Response("\ufeff" + text.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="aegis-senders-{name}.csv"'})

    @app.get("/domains/{name}/dns")
    def show_dns(request: Request, name: str, me=Depends(user)):
        return dns_page(request, name, me)

    def dns_page(request, name, me, status=200, error="", typed=None):
        row, current = domain(name, me), domain_state(name)
        with store.db() as db:
            findings = db.execute(f"SELECT * FROM findings f WHERE domain=? ORDER BY {ORDER}", (name,)).fetchall()
            records = db.execute("SELECT * FROM dns_records WHERE domain=? AND kind!='CNAME'", (name,)).fetchall()
            changes = db.execute("SELECT * FROM dns_changes WHERE domain=? ORDER BY at DESC, id DESC LIMIT 50", (name,)).fetchall()
            extra = [r[0] for r in db.execute("SELECT name FROM extra_names WHERE domain=? ORDER BY name", (name,))]
            logs = db.execute("SELECT * FROM log_looks WHERE domain=?", (name,)).fetchone() if names.on(store) else None
        kinds = ("DMARC", "SPF", "DKIM", "MX", "NS", "DS", "CAA", "MTA-STS", "TLS-RPT")
        records = sorted(records, key=lambda r: (kinds.index(r["kind"]), r["name"]))
        return domain_page(request, row, "dns", current, records=records, changes=changes, extra=extra if typed is None else typed.split(), error=error, status=status,
                           points=explain.points(current, findings, records), logs=logs)

    @app.get("/domains/{name}/incoming")
    def show_incoming(request: Request, name: str, me=Depends(user)):
        row, current = domain(name, me), domain_state(name)
        with store.db() as db:
            basis = gather(db, name)
            plan = incoming.plan(db, name, current["facts"], basis.address, basis.addresses) if current and current["checked_at"] else None
            tls = incoming.summary(db, name)
            boxes = [r[0] for r in db.execute(f"SELECT DISTINCT mailbox_id FROM tls_reports r WHERE domain=? AND mailbox_id IS NOT NULL AND NOT {incoming.TLS_TRUSTED}",
                                              (name,))]
        return domain_page(request, row, "incoming", current, plan=plan, tls=tls, boxes=boxes)

    @app.get("/domains/{name}/reports")
    def show_reports(request: Request, name: str, reporter: str = "", ip: str = "", failing: str = "", me=Depends(user)):
        row, ip, error = domain(name, me), ip.strip(), ""
        try:
            address = str(ipaddress.ip_address(ip)) if ip else None
        except ValueError:
            address, error = None, "Enter one complete IP address, for example 192.0.2.10."
        with store.db() as db:
            reports = db.execute(
                "SELECT r.*, sum(x.count) AS mails, count(*) OVER () AS found, "
                "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed "
                "FROM reports r LEFT JOIN records x ON x.report=r.id AND (:ip IS NULL OR x.ip=:ip) WHERE r.domain=:name "
                "AND (:org='' OR r.org=:org) GROUP BY r.id HAVING (:ip IS NULL OR mails) AND (NOT :failing OR mails>passed) "
                "ORDER BY r.end DESC LIMIT 50", {"name": name, "org": reporter, "ip": address, "failing": bool(failing)}).fetchall()
            orgs = [r[0] for r in db.execute("SELECT DISTINCT org FROM reports WHERE domain=? ORDER BY lower(org)", (name,))]
            total = db.execute("SELECT count(*) AS n, min(begin) AS first FROM reports WHERE domain=?", (name,)).fetchone()
            graph = chart.daily(db, name, now())
        return domain_page(request, row, "reports", domain_state(name), reports=reports, total=total, chart=graph, orgs=orgs, error=error,
                           chosen={"reporter": reporter, "ip": ip, "failing": failing})

    @app.get("/domains/{name}/manage")
    def manage_domain(request: Request, name: str, me=Depends(user)):
        row = domain(name, me)
        with store.db() as db:
            members = db.execute("SELECT u.id, u.name, c.how FROM claims c JOIN users u ON u.id=c.user_id WHERE c.domain=? "
                                 "AND c.proven_at IS NOT NULL ORDER BY u.name", (name,)).fetchall()
        return domain_page(request, row, "manage", domain_state(name), members=members)

    @app.post("/domains/{name}/check")
    def recheck(request: Request, name: str, view: Annotated[str, Form()] = "", me=Depends(user)):
        domain(name, me)
        monitor.request(name)
        tell(request, "The DNS check has started. Reload this page in about a minute to see the result.")
        return go(f"/domains/{name}/{view}" if view in ("dns", "incoming") else f"/domains/{name}")

    trying = threading.BoundedSemaphore(2)

    def try_page(request, row, kind, name, value, status=200, **values):
        with store.db() as db:
            records = trial.choices(db.execute("SELECT * FROM dns_records WHERE domain=?", (row["name"],)).fetchall(), row["name"])
        records.sort(key=lambda r: (trial.KINDS.index(r["kind"]), r["name"]))
        chosen = next((r for r in records if r["kind"] == kind and r["name"] == name), None)
        if chosen is None:
            raise HTTPException(404, "AEGIS does not know this record yet. Check DNS first.")
        if value is None:
            value = "\n".join(json.loads(chosen["value"] or "[]"))
        return page(request, "try.html", status, d=row, records=records, kind=kind, name=name, value=value,
                    effects=trial.EFFECT, names=senders.DECISIONS, **values)

    @app.get("/domains/{domain_name}/try")
    def try_form(request: Request, domain_name: str, kind: str = "DMARC", name: str = "", value: str | None = None, me=Depends(user)):
        row = domain(domain_name, me)
        return try_page(request, row, kind, name or f"_dmarc.{domain_name}", value)

    @app.post("/domains/{domain_name}/try")
    def try_change(request: Request, domain_name: str, kind: Annotated[str, Form()] = "", name: Annotated[str, Form()] = "",
                   value: Annotated[str, Form()] = "", me=Depends(user)):
        row = domain(domain_name, me)
        with store.db() as db:
            if kind not in trial.KINDS or not db.execute("SELECT 1 FROM dns_records WHERE domain=? AND kind=? AND name=?",
                                                         (domain_name, kind, name)).fetchone():
                raise HTTPException(404, "AEGIS does not know this record yet. Check DNS first.")
        if not trying.acquire(blocking=False):
            return try_page(request, row, kind, name, value, 429, error="Two other changes are being tried. Wait a moment.")
        try:
            values, dns = trial.clean(kind, value), monitor.make_dns()
            result = trial.run(store, dns, lambda d: monitor.rdap.ask(dns, d), domain_name, kind, name, values)
        except ValueError as e:
            return try_page(request, row, kind, name, value, 400, error=str(e))
        finally:
            trying.release()
        return try_page(request, row, kind, name, value, result=result, values=values)

    @app.post("/domains/{name}/senders")
    def decide_sender(request: Request, name: str, decision: Annotated[str, Form()], sender: Annotated[list[str], Form()] = [], me=Depends(user)):
        domain(name, me)
        if not sender:
            raise HTTPException(400, "Select at least one sender first.")
        with store.db() as db:
            known = {key: label for g in senders.groups(db, name) for key, label in
                     ((g["sender"], g["sender"]), *((p["key"], p["label"]) for p in g["parts"]))}
            if decision in senders.DECISIONS and all(one in known for one in sender):
                db.executemany("INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?)", [(name, one, decision, me["name"], now()) for one in sender])
            elif decision == "undo":
                db.executemany("DELETE FROM decisions WHERE domain=? AND sender=?", [(name, one) for one in sender])
            else:
                raise HTTPException(400, "This sender or choice does not exist.")
        labels = list(dict.fromkeys(known.get(one, "this sender") for one in sender))
        what = labels[0] if len(labels) == 1 else f"{len(labels)} senders"
        about = "The decision" if len(labels) == 1 else "The decisions"
        tell(request, f"{about} about {what} {'was' if len(labels) == 1 else 'were'} undone." if decision == "undo" else
             f"{what} {'is' if len(labels) == 1 else 'are'} now marked: {senders.DECISIONS[decision]}.")
        monitor.request(name)  # some findings depend on the decision
        return go(f"/domains/{name}/senders")

    @app.post("/domains/{name}/names")
    def save_names(request: Request, name: str, typed: Annotated[str, Form(alias="names")] = "", me=Depends(user)):
        domain(name, me)
        wanted, error = set(), ""
        for n in typed.split():
            try:
                wanted.add(clean_domain(n))
            except ValueError:
                error = error or f"{n[:100]} is not a valid name."
        if len(wanted) > names.MAX_EXTRA:
            error = f"Enter at most {names.MAX_EXTRA} names."
        if not error and (outside := sorted(n for n in wanted if not valid_extra(n, name))):
            error = f"{outside[0]} is not below {name}."
        if error:
            return dns_page(request, name, me, 400, error, typed)
        with store.db() as db:
            db.execute("DELETE FROM extra_names WHERE domain=?", (name,))
            db.executemany("INSERT INTO extra_names VALUES (?,?)", [(name, n) for n in wanted])
        monitor.request(name)
        tell(request, "The names are saved. AEGIS checks them now.", "names")
        return go(f"/domains/{name}/dns#domain-names")

    @app.post("/domains/{name}/zone")
    def add_zone(request: Request, name: str, zone: Annotated[str, Form()] = "", me=Depends(user)):
        """Take the names out of a zone export. The export itself is not stored."""
        domain(name, me)
        try:
            found = names.from_zone(zone, name)
        except ValueError as e:
            return dns_page(request, name, me, 400, str(e))
        with store.db() as db:
            known = {r[0] for r in db.execute("SELECT name FROM extra_names WHERE domain=?", (name,))}
            new = [n for n in found if n not in known]
            kept = new[:max(0, names.MAX_EXTRA - len(known))]
            db.executemany("INSERT OR IGNORE INTO extra_names VALUES (?,?)", [(name, n) for n in kept])
        monitor.request(name)
        tell(request, f"{len(kept)} new names were added, {len(found) - len(new)} were known. AEGIS checks them now." + (
            f" {len(new) - len(kept)} names are left out, because {names.MAX_EXTRA} is the limit. Aliases came first." if len(new) > len(kept) else ""), "names")
        return go(f"/domains/{name}/dns#domain-names")

    @app.post("/domains/{name}/delete")
    def delete_domain(request: Request, name: str, confirm: Annotated[str, Form()] = "", me=Depends(admin)):
        domain(name, me)
        if confirm != "yes":
            raise HTTPException(400, "Tick the box to confirm the removal.")
        sync.remove_domain(store, name)
        tell(request, f"{name} and its reports were removed.")
        return go("/")

    # --- users ---------------------------------------------------------------------------

    def users_page(request, status=200, **values):
        with store.db() as db:
            users = db.execute("SELECT u.*, (SELECT count(*) FROM claims c WHERE c.user_id=u.id AND c.proven_at IS NOT NULL) AS domains "
                               "FROM users u ORDER BY u.name").fetchall()
            invited = db.execute("SELECT rowid AS id, * FROM invitations WHERE expires>? AND user_id IS NULL ORDER BY expires",
                                 (now(),)).fetchall()
        return page(request, "users.html", status, users=users, invited=invited, **values)

    def new_link(request, email, role, user_id=None):
        token = secrets.token_urlsafe(32)
        with store.db() as db:
            db.execute("DELETE FROM invitations WHERE expires<=? OR (user_id IS NOT NULL AND user_id=?)", (now(), user_id))
            db.execute("INSERT INTO invitations VALUES (?,?,?,?,?)", (token_hash(token), email, role, now() + 7 * 86400, user_id))
        scheme = "https" if https else request.url.scheme
        return f"{scheme}://{request.headers['host']}/join/{token}"

    @app.get("/users", dependencies=admin_only)
    def list_users(request: Request):
        return users_page(request)

    @app.post("/users/invite", dependencies=admin_only)
    def invite(request: Request, email: Annotated[str, Form()], role: Annotated[str, Form()] = "user"):
        email = email.strip()
        if not ADDRESS.fullmatch(email) or role not in ("user", "admin"):
            return users_page(request, 400, error="Enter a valid email address.", typed=email, role=role)
        return users_page(request, link=new_link(request, email, role), link_for=email)

    @app.post("/users/invitations/{invitation_id}/remove", dependencies=admin_only)
    def withdraw(request: Request, invitation_id: int):
        with store.db() as db:
            db.execute("DELETE FROM invitations WHERE rowid=? AND user_id IS NULL", (invitation_id,))
        tell(request, "The invitation was withdrawn.")
        return go("/users")

    def person(user_id):
        with store.db() as db:
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "This user does not exist.")
        return row

    @app.post("/users/{user_id}/password", dependencies=admin_only)
    def password_link(request: Request, user_id: int):
        row = person(user_id)
        return users_page(request, link=new_link(request, row["email"], row["role"], user_id), link_for=row["name"], renew=True)

    @app.post("/users/{user_id}/code", dependencies=admin_only)
    def remove_code(request: Request, user_id: int):
        """For somebody who lost the phone and the recovery codes."""
        row = person(user_id)
        no_codes(row["id"])
        tell(request, f"One-time codes of {row['name']} are off.")
        return go("/users")

    @app.post("/users/{user_id}/delete")
    def delete_user(request: Request, user_id: int, confirm: Annotated[str, Form()] = "", me=Depends(admin)):
        row = person(user_id)
        if user_id == me["id"]:
            raise HTTPException(400, "You cannot remove your own account.")
        if confirm != "yes":
            raise HTTPException(400, "Tick the box to confirm the removal.")
        with store.db() as db:
            db.execute("DELETE FROM users WHERE id=?", (user_id,))
            db.execute("DELETE FROM alerts_sent WHERE recipient=? AND NOT EXISTS (SELECT 1 FROM users WHERE email=?)",
                       (row["email"], row["email"]))
        tell(request, f"The account {row['name']} was removed.")
        return go("/users")

    # --- settings ------------------------------------------------------------------------

    def settings_page(request, status=200, **values):
        smtp = alerts.settings(store) or {"port": "587", "security": "starttls"}
        values = {"servers": " ".join(json.loads(store.setting("dns_servers", "[]"))), "smtp": smtp,
                  "alerts_on": bool(alerts.settings(store)), "alert_error": json.loads(store.setting("alert_error") or "null"),
                  "logs_on": names.on(store), "look": store.setting("version_check") != "off", "version_seen": json.loads(store.setting("version_seen", "{}")),
                  "weekly": weekly.settings(store), "days": weekly.DAYS, "folder": backups.folder(), "copy": backups.state(store), **values}
        values["smtp"] = {k: v for k, v in values["smtp"].items() if k != "password"}
        return page(request, "settings.html", status, **values)

    @app.get("/settings", dependencies=admin_only)
    def settings(request: Request):
        return settings_page(request)

    @app.post("/settings", dependencies=admin_only)
    def save_settings(request: Request, servers: Annotated[str, Form()] = ""):
        try:
            found = [str(ipaddress.ip_address(s)) for s in servers.replace(",", " ").split()]
            if len(found) > 4:
                raise ValueError
        except ValueError:
            return settings_page(request, 400, servers=servers, failed="dns", error="Enter up to four IP addresses.")
        store.set_setting("dns_servers", json.dumps(found))
        monitor.request()
        tell(request, "The DNS servers are saved. AEGIS checks your domains again now.", "dns")
        return go("/settings#dns")

    @app.post("/settings/alerts", dependencies=admin_only)
    def save_alerts(request: Request, form: Annotated[dict, Depends(read_form)]):
        """The settings are kept only if a test mail was accepted."""
        config = {f: str(form.get(f, "")).strip() for f in
                  ("server", "port", "security", "username", "sender", "recipient", "url", "ca", "any_name")}
        old = alerts.settings(store) or {}
        try:
            clean_smtp(config)
            config["password"] = str(form.get("password", ""))
            if config["username"] and not config["password"]:
                if any(config[k] != old.get(k) for k in ("server", "username")):
                    raise ValueError("Please enter the password.")
                config["password"] = old["password"]
            alerts.send(config, config["recipient"], "AEGIS: test message",
                        "Alerts work. AEGIS now sends one message with all open critical and high problems, "
                        "and then only when something changes.\n")
        except ValueError as e:
            return settings_page(request, 400, smtp=config, failed="alerts", error=str(e))
        except StepError as e:
            return settings_page(request, 400, smtp=config, failed="alerts", error=e.advice, detail=e.detail)
        alerts.save(store, config)
        tell(request, "The mail server accepted the test message, and the settings are saved.", "alerts")
        return go("/settings#alerts")

    @app.post("/settings/versions", dependencies=admin_only)
    def save_versions(request: Request, look: Annotated[str, Form()] = ""):
        store.set_setting("version_check", "on" if look == "yes" else "off")
        tell(request, "The setting is saved.", "versions")
        return go("/settings#versions")

    @app.post("/settings/alerts/off", dependencies=admin_only)
    def alerts_off(request: Request):
        alerts.save(store, None)
        with store.db() as db:
            db.execute("DELETE FROM alerts_sent")
        tell(request, "Email alerts are off.", "alerts")
        return go("/settings#alerts")

    @app.post("/settings/certificate-logs", dependencies=admin_only)
    def save_logs(request: Request, on: Annotated[str, Form()] = ""):
        store.set_setting("certificate_logs", "on" if on == "yes" else "off")
        monitor.wake()
        tell(request, "The setting is saved.", "logs")
        return go("/settings#logs")

    @app.post("/settings/weekly", dependencies=admin_only)
    def save_weekly(request: Request, day: Annotated[int, Form()], on: Annotated[str, Form()] = ""):
        if day not in range(7):
            raise HTTPException(400, "This choice does not exist.")
        store.set_setting("weekly", json.dumps({"on": on == "yes", "day": day}))
        tell(request, "The setting is saved.", "weekly")
        return go("/settings#weekly")

    @app.post("/settings/weekly/send", dependencies=admin_only)
    def send_weekly(request: Request):
        config = alerts.settings(store)
        if not config:
            return settings_page(request, 400, failed="weekly", error="Enter the mail server under Email alerts first.")
        with store.db() as db:
            message = weekly.compose(db, None, config.get("url", ""), news.newer(store))
        if message is None:
            return settings_page(request, 400, failed="weekly", error="Add a domain first.")
        try:
            alerts.send(config, config["recipient"], *message)
        except StepError as e:
            return settings_page(request, 400, failed="weekly", error=e.advice, detail=e.detail)
        tell(request, f"The mail went to {config['recipient']}.", "weekly")
        return go("/settings#weekly")

    copying = threading.Lock()

    @app.post("/settings/backup")
    def download_backup(request: Request, password: Annotated[str, Form()], me=Depends(admin)):
        """Everything, with the keys. A session that somebody left open is not enough to take it."""
        if error := password_error(me, password):
            return settings_page(request, 400, failed="backup", error=error)
        if not copying.acquire(blocking=False):
            return settings_page(request, 429, failed="backup", error="Another backup is being made. Wait a moment.")
        out = tempfile.TemporaryFile(dir=store.data_dir)  # it has no name, so nothing stays behind
        try:
            backups.write(store.data_dir, store.secrets_dir, out)
        except OSError as e:
            out.close()
            return settings_page(request, 500, failed="backup", error="The backup could not be written.", detail=e.strerror or "")
        finally:
            copying.release()
        size = out.tell()
        out.seek(0)

        def parts():
            with out:
                while part := out.read(1 << 20):
                    yield part

        return StreamingResponse(parts(), media_type="application/x-tar", headers={
            "Content-Length": str(size), "Content-Disposition": f'attachment; filename="aegis-{_time(now(), "%Y-%m-%d")}.tar"'})

    @app.get("/settings/reports.csv", dependencies=admin_only)
    def download_reports():
        head = ("Domain", "Policy domain", "Reporter", "Report ID", "Begin (UTC)", "End (UTC)", "Policy", "Trusted", "Address", "Mails", "From domain",
                "SPF aligned", "DKIM aligned", "Handling")

        def lines():
            text = io.StringIO()
            table = csv.writer(text)
            text.write("\ufeff")
            table.writerow(head)
            with store.db() as db:
                for n, r in enumerate(db.execute(
                        f"SELECT r.*, {TRUSTED} AS trusted, x.ip, x.count, x.header_from, x.spf_aligned, x.dkim_aligned, x.disposition "
                        "FROM reports r JOIN records x ON x.report=r.id ORDER BY r.domain, r.end, r.id"), 1):
                    table.writerow(map(cell, (
                        r["domain"], r["policy_domain"], r["org"], r["report_id"], _time(r["begin"], "%Y-%m-%d %H:%M"), _time(r["end"], "%Y-%m-%d %H:%M"),
                        json.loads(r["policy"]).get("p"), "yes" if r["trusted"] else "no", r["ip"], r["count"], r["header_from"],
                        "yes" if r["spf_aligned"] else "no", "yes" if r["dkim_aligned"] else "no", r["disposition"])))
                    if n % 1000 == 0:
                        yield text.getvalue()
                        text.seek(0)
                        text.truncate()
            yield text.getvalue()

        return StreamingResponse(lines(), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="aegis-reports-{_time(now(), "%Y-%m-%d")}.csv"'})

    return app


def script(kind, c) -> str:
    """The PowerShell the administrator runs once. Every value is quoted."""
    if kind == "graph":
        return "\n".join((
            "# Exchange Online PowerShell, as Exchange administrator",
            "Connect-ExchangeOnline",
            f"$mailbox = {ps(c['mailbox'])}",
            f"$appId = {ps(c['app_id'])}",
            "$filter = \"PrimarySmtpAddress -eq '$mailbox'\"",
            "",
            "# This must list exactly one mailbox. If not, stop here.",
            "Get-Recipient -RecipientPreviewFilter $filter",
            "",
            f"New-ServicePrincipal -AppId $appId -ObjectId {ps(c['object_id'])} -DisplayName 'AEGIS'",
            "New-ManagementScope -Name 'AEGIS mailbox' -RecipientRestrictionFilter $filter",
            "New-ManagementRoleAssignment -Name 'AEGIS Mail.Read' -App $appId -Role 'Application Mail.Read' "
            "-CustomResourceScope 'AEGIS mailbox'",
            "",
            "# InScope must be True for the first and False for the second mailbox.",
            "Test-ServicePrincipalAuthorization -Identity $appId -Resource $mailbox",
            f"Test-ServicePrincipalAuthorization -Identity $appId -Resource {ps(c['control_mailbox'])}",
        ))
    if kind == "ews":
        from .connectors.base import split_folder

        from_top, parts = split_folder(c["folder"])
        lines = ["# Exchange Management Shell on the local server", f"$mailbox = {ps(c['mailbox'])}",
                 f"$account = {ps(c['username'])}", ""]
        if from_top:
            lines.append(f"$folder = {ps(chr(92) + chr(92).join(parts))}")
        else:
            lines += ["# The inbox has a different name in other languages, for example Posteingang.",
                      "$inbox = (Get-MailboxFolderStatistics $mailbox -FolderScope Inbox | "
                      "Where-Object FolderType -eq 'Inbox').Name",
                      "$folder = '\\' + $inbox" + (f" + {ps(chr(92) + chr(92).join(parts))}" if parts else "")]
        lines += ["", 'Add-MailboxFolderPermission -Identity "${mailbox}:$folder" -User $account -AccessRights Reviewer']
        if len(parts) > (1 if from_top else 0):
            lines += ["", "# Folders above the report folder only need to be visible.",
                      "$parent = $folder",
                      "while (($parent = $parent.Substring(0, $parent.LastIndexOf('\\'))) -ne '') {",
                      '  Add-MailboxFolderPermission -Identity "${mailbox}:$parent" -User $account -AccessRights FolderVisible',
                      "}"]
        if from_top:
            lines.append('Add-MailboxFolderPermission -Identity "${mailbox}:\\" -User $account -AccessRights FolderVisible')
        lines += ["", "# Check the result", 'Get-MailboxFolderPermission -Identity "${mailbox}:$folder" -User $account']
        return "\n".join(lines)
    return ""
