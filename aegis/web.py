"""Web interface. Pages are rendered on the server and work without JavaScript."""

import ipaddress
import json
import logging
import os
import re
import secrets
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
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import __version__, alerts, checks, sync
from .connectors.base import StepError
from .connectors.graph import new_certificate
from .dnsclient import clean_domain
from .monitor import Monitor, valid_extra
from .store import Store, now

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
CSP = "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"

hasher = PasswordHasher()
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


templates.env.filters.update(time=_time, day=lambda v: _time(v, "%Y-%m-%d"), ago=_ago, loads=lambda v: json.loads(v or "null"))
templates.env.globals.update(kinds=KINDS, version=__version__)


ORDER = "CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, since DESC, domain, key"
STALE = 3 * 3600


def state(row) -> dict:
    """The stored result of the last check. Old results count as unknown, never as good."""
    result = json.loads(row["result"] or "null") or {"areas": {}, "facts": {}, "internal": False}
    if row["checked_at"] and row["checked_at"] < now() - STALE:
        for area in result["areas"].values():
            if area["state"] == "ok":
                area.update(state="unknown", text="Not checked recently")
    return {**result, "checked_at": row["checked_at"]}


class NeedLogin(Exception):
    pass


class Throttle:
    """After five wrong passwords, only one attempt per 30 seconds is looked at."""

    def __init__(self):
        self.failures, self.last, self.lock = 0, 0.0, threading.Lock()

    def allowed(self):
        with self.lock:
            return self.failures < 5 or time.monotonic() - self.last > 30

    def failed(self):
        with self.lock:
            self.failures, self.last = self.failures + 1, time.monotonic()

    def reset(self):
        with self.lock:
            self.failures = 0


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


def create_app(data_dir=None, secrets_dir=None) -> FastAPI:
    store = Store(data_dir or os.environ.get("AEGIS_DATA", "/data"),
                  secrets_dir or os.environ.get("AEGIS_SECRETS", "/secrets"))
    monitor = Monitor(store)
    syncer = sync.Syncer(store, on_new_reports=monitor.request)
    alerter = alerts.Alerter(store)
    throttle = Throttle()
    setup_code = secrets.token_urlsafe(18)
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
            if int(request.headers.get("content-length") or 10**9) > 200_000:
                return PlainTextResponse("Too large.", 413)
        response = await call_next(request)
        response.headers.update({
            "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"})
        if not request.url.path.startswith("/static"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(SessionMiddleware, secret_key=store.session_key.decode(), session_cookie="aegis",
                       same_site="strict", https_only=os.environ.get("AEGIS_HTTPS") == "1", max_age=12 * 3600)

    def user(request: Request):
        with store.db() as db:
            row = db.execute("SELECT * FROM users WHERE id=? AND session_epoch=?",
                             (request.session.get("user"), request.session.get("epoch"))).fetchone()
        if row is None:
            raise NeedLogin
        return row

    signed_in = [Depends(user)]

    @app.exception_handler(NeedLogin)
    async def to_login(_, __):
        return RedirectResponse("/login", 303)

    @app.exception_handler(HTTPException)
    async def not_found(request, e):
        return page(request, "message.html", status=e.status_code, title=str(e.detail))

    def page(request, name, status=200, **values):
        return templates.TemplateResponse(request, name, values, status_code=status)

    def go(path):
        return RedirectResponse(path, 303)

    def log_in(request, row):
        request.session.clear()
        request.session.update(user=row["id"], epoch=row["session_epoch"])

    # --- sign-in -------------------------------------------------------------------------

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
                db.execute("INSERT INTO users (name, password_hash) VALUES (?,?)", (name.strip(), hashed))
                row = db.execute("SELECT * FROM users").fetchone()
        throttle.reset()
        log_in(request, row)
        return go("/")

    @app.post("/login")
    def login(request: Request, name: Annotated[str, Form()], password: Annotated[str, Form()]):
        if not throttle.allowed():
            return page(request, "login.html", 429, error="Too many attempts. Wait 30 seconds.")
        with store.db() as db:
            row = db.execute("SELECT * FROM users WHERE name=?", (name.strip(),)).fetchone()
        try:
            hasher.verify(row["password_hash"] if row else hasher.hash("-"), password)
            good = row is not None
        except (Argon2Error, InvalidHashError):
            good = False
        if not good:
            throttle.failed()
            return page(request, "login.html", 401, error="Name or password is wrong.")
        throttle.reset()
        log_in(request, row)
        return go("/")

    @app.post("/logout", dependencies=signed_in)
    def logout(request: Request):
        with store.db() as db:
            db.execute("UPDATE users SET session_epoch=session_epoch+1 WHERE id=?", (request.session["user"],))
        request.session.clear()
        return go("/login")

    # --- overview ------------------------------------------------------------------------

    @app.get("/", dependencies=signed_in)
    def overview(request: Request):
        since = now() - 30 * 86400
        with store.db() as db:
            mailboxes = db.execute("SELECT * FROM mailboxes ORDER BY name").fetchall()
            domains = db.execute(
                "SELECT d.*, count(DISTINCT r.id) AS reports, coalesce(sum(x.count),0) AS mails, "
                "coalesce(sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count END),0) AS passed, "
                "(SELECT max(end) FROM reports WHERE domain=d.name) AS latest "
                "FROM domains d LEFT JOIN reports r ON r.domain=d.name AND r.end>=? "
                "LEFT JOIN records x ON x.report=r.id GROUP BY d.name ORDER BY d.name", (since,)).fetchall()
            unclaimed = db.execute(
                "SELECT domain, count(*) AS n, min(received) AS first, max(received) AS last "
                "FROM messages WHERE status='unclaimed' GROUP BY domain ORDER BY n DESC LIMIT 200").fetchall()
            states = {r["domain"]: state(r) for r in db.execute("SELECT * FROM domain_state")}
            # With max(), SQLite takes the other columns from the same row.
            changed = {r["domain"]: dict(r) for r in db.execute("SELECT domain, max(at) AS at, outcome FROM dns_changes GROUP BY domain")}
            findings = db.execute(f"SELECT * FROM findings WHERE severity IN ('critical','high') ORDER BY {ORDER} LIMIT 10").fetchall()
            counts = dict(db.execute("SELECT severity, count(*) FROM findings GROUP BY severity").fetchall())
        return page(request, "overview.html", mailboxes=mailboxes, domains=domains, unclaimed=unclaimed, states=states,
                    changed=changed, findings=findings, counts=counts, system=alerts.system_items(store),
                    alert_error=json.loads(store.setting("alert_error") or "null"),
                    refresh=any(m["progress"] for m in mailboxes) or any(d["name"] not in states or not
                                                                         states[d["name"]]["checked_at"] for d in domains))

    # --- mailboxes -----------------------------------------------------------------------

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

    @app.get("/mailboxes/new", dependencies=signed_in)
    def new_mailbox(request: Request, kind: str = ""):
        if kind not in KINDS:
            return page(request, "mailbox_kind.html")
        return form_page(request, kind, {})

    @app.get("/mailboxes/certificate.cer", dependencies=signed_in)
    def next_certificate():
        return cert_file(certificate())

    @app.get("/mailboxes/{mailbox_id}/certificate.cer", dependencies=signed_in)
    def mailbox_certificate(mailbox_id: int):
        row = mailbox(mailbox_id)
        if row["kind"] != "graph":
            raise HTTPException(404, "This connection has no certificate.")
        return cert_file(store.decrypt(row["secret"]))

    def cert_file(cert):
        return Response(cert["certificate"], media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="aegis.cer"'})

    async def read_form(request: Request):
        return dict(await request.form())

    @app.post("/mailboxes", dependencies=signed_in)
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
        return go(f"/mailboxes/{new_id}")

    @app.get("/mailboxes/{mailbox_id}/edit", dependencies=signed_in)
    def edit_mailbox(request: Request, mailbox_id: int):
        row = mailbox(mailbox_id)
        return form_page(request, row["kind"], {**json.loads(row["config"]), "name": row["name"]}, row)

    @app.post("/mailboxes/{mailbox_id}/edit", dependencies=signed_in)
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
            db.execute("UPDATE mailboxes SET name=?, config=?, secret=?, enabled=0, test_result=NULL, last_error=NULL, "
                       "full_scan_at=NULL, scan_request=scan_request+1 WHERE id=?",
                       (name, json.dumps(config), store.encrypt(secret), mailbox_id))
        return go(f"/mailboxes/{mailbox_id}")

    @app.get("/mailboxes/{mailbox_id}", dependencies=signed_in)
    def show_mailbox(request: Request, mailbox_id: int):
        row = mailbox(mailbox_id)
        config = json.loads(row["config"])
        secret = store.decrypt(row["secret"])
        return page(request, "mailbox.html", m=row, c=config, script=script(row["kind"], config),
                    cert=public(secret) if row["kind"] == "graph" else None, stats=stats(mailbox_id),
                    refresh=bool(row["progress"]))

    def stats(mailbox_id):
        with store.db() as db:
            return {
                "status": {r[0]: r[1] for r in db.execute(
                    "SELECT status, count(*) FROM messages WHERE mailbox_id=? GROUP BY status", (mailbox_id,))},
                "auth": {r[0]: r[1] for r in db.execute(
                    "SELECT auth, count(*) FROM messages WHERE mailbox_id=? AND auth IS NOT NULL AND status!='ignored' "
                    "GROUP BY auth", (mailbox_id,))},
                "errors": [dict(r) for r in db.execute(
                    "SELECT detail, count(*) AS n, max(received) AS last FROM messages WHERE mailbox_id=? AND detail IS NOT NULL "
                    "GROUP BY detail ORDER BY n DESC LIMIT 20", (mailbox_id,))],
                "oldest": db.execute("SELECT min(received) FROM messages WHERE mailbox_id=? AND status!='ignored'",
                                     (mailbox_id,)).fetchone()[0],
            }

    @app.post("/mailboxes/{mailbox_id}/test", dependencies=signed_in)
    def test_mailbox(mailbox_id: int):
        mailbox(mailbox_id)
        if sync.run_test(store, mailbox_id):
            syncer.request(mailbox_id)
        return go(f"/mailboxes/{mailbox_id}")

    @app.post("/mailboxes/{mailbox_id}/read", dependencies=signed_in)
    def read_mailbox(mailbox_id: int):
        if mailbox(mailbox_id)["enabled"]:
            syncer.request(mailbox_id)
        return go(f"/mailboxes/{mailbox_id}")

    @app.post("/mailboxes/{mailbox_id}/delete", dependencies=signed_in)
    def delete_mailbox(mailbox_id: int, confirm: Annotated[str, Form()] = ""):
        mailbox(mailbox_id)
        if confirm != "yes":
            raise HTTPException(400, "Tick the box to confirm the removal.")
        with store.db() as db:
            db.execute("DELETE FROM mailboxes WHERE id=?", (mailbox_id,))
        return go("/")

    @app.get("/mailboxes/{mailbox_id}/result.txt", dependencies=signed_in)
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
                  "Messages: " + (", ".join(f"{k} {v}" for k, v in s["status"].items()) or "none"),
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

    @app.post("/domains", dependencies=signed_in)
    def add_domain(name: Annotated[str, Form()]):
        try:
            name = clean_domain(name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        sync.add_domain(store, name)
        monitor.request(name)
        with store.db() as db:
            for row in db.execute("SELECT id FROM mailboxes WHERE enabled=1").fetchall():
                syncer.request(row["id"])
        return go(f"/domains/{name}")

    def domain(name):
        with store.db() as db:
            row = db.execute("SELECT * FROM domains WHERE name=?", (name,)).fetchone()
        if row is None:
            raise HTTPException(404, "This domain has not been added.")
        return row

    @app.get("/domains/{name}", dependencies=signed_in)
    def show_domain(request: Request, name: str):
        row = domain(name)
        since = now() - 30 * 86400
        with store.db() as db:
            senders = db.execute(
                "SELECT x.ip, sum(x.count) AS mails, "
                "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed, "
                "sum(CASE WHEN x.dkim_aligned THEN x.count ELSE 0 END) AS dkim, "
                "sum(CASE WHEN x.spf_aligned THEN x.count ELSE 0 END) AS spf "
                "FROM records x JOIN reports r ON r.id=x.report WHERE r.domain=? AND r.end>=? "
                "GROUP BY x.ip ORDER BY mails DESC LIMIT 100", (name, since)).fetchall()
            reports = db.execute(
                "SELECT r.*, sum(x.count) AS mails, "
                "sum(CASE WHEN x.dkim_aligned OR x.spf_aligned THEN x.count ELSE 0 END) AS passed "
                "FROM reports r LEFT JOIN records x ON x.report=r.id WHERE r.domain=? "
                "GROUP BY r.id ORDER BY r.end DESC LIMIT 50", (name,)).fetchall()
            total = db.execute("SELECT count(*) AS n, min(begin) AS first FROM reports WHERE domain=?", (name,)).fetchone()
            current = db.execute("SELECT * FROM domain_state WHERE domain=?", (name,)).fetchone()
            findings = db.execute(f"SELECT * FROM findings WHERE domain=? ORDER BY {ORDER}", (name,)).fetchall()
            records = db.execute("SELECT * FROM dns_records WHERE domain=? AND kind!='CNAME'", (name,)).fetchall()
            changes = db.execute("SELECT * FROM dns_changes WHERE domain=? ORDER BY at DESC, id DESC LIMIT 50", (name,)).fetchall()
            extra = [r[0] for r in db.execute("SELECT name FROM extra_names WHERE domain=? ORDER BY name", (name,))]
        kinds = ("DMARC", "SPF", "DKIM", "MX", "NS", "DS", "CAA", "MTA-STS", "TLS-RPT")
        records = sorted(records, key=lambda r: (kinds.index(r["kind"]), r["name"]))
        current = state(current) if current else None
        return page(request, "domain.html", d=row, state=current, findings=findings, records=records, changes=changes,
                    extra=extra, senders=senders, reports=reports, total=total,
                    refresh=not current or not current["checked_at"])

    @app.post("/domains/{name}/check", dependencies=signed_in)
    def recheck(name: str):
        domain(name)
        monitor.request(name)
        return go(f"/domains/{name}")

    @app.post("/domains/{name}/names", dependencies=signed_in)
    def save_names(name: str, names: Annotated[str, Form()] = ""):
        domain(name)
        try:
            wanted = {clean_domain(n) for n in names.split()}
        except ValueError as e:
            raise HTTPException(400, "One of the names is not valid.") from e
        if len(wanted) > checks.MAX_NAMES // 2:
            raise HTTPException(400, f"Enter at most {checks.MAX_NAMES // 2} names.")
        if outside := [n for n in wanted if not valid_extra(n, name)]:
            raise HTTPException(400, f"{outside[0]} is not below {name}.")
        with store.db() as db:
            db.execute("DELETE FROM extra_names WHERE domain=?", (name,))
            db.executemany("INSERT INTO extra_names VALUES (?,?)", [(name, n) for n in wanted])
        monitor.request(name)
        return go(f"/domains/{name}")

    @app.post("/domains/{name}/delete", dependencies=signed_in)
    def delete_domain(name: str, confirm: Annotated[str, Form()] = ""):
        domain(name)
        if confirm != "yes":
            raise HTTPException(400, "Tick the box to confirm the removal.")
        sync.remove_domain(store, name)
        return go("/")

    # --- settings ------------------------------------------------------------------------

    def settings_page(request, status=200, **values):
        smtp = alerts.settings(store) or {"port": "587", "security": "starttls"}
        values = {"servers": " ".join(json.loads(store.setting("dns_servers", "[]"))), "smtp": smtp,
                  "alerts_on": bool(alerts.settings(store)), "alert_error": json.loads(store.setting("alert_error") or "null"), **values}
        values["smtp"] = {k: v for k, v in values["smtp"].items() if k != "password"}
        return page(request, "settings.html", status, **values)

    @app.get("/settings", dependencies=signed_in)
    def settings(request: Request):
        return settings_page(request)

    @app.post("/settings", dependencies=signed_in)
    def save_settings(request: Request, servers: Annotated[str, Form()] = ""):
        try:
            found = [str(ipaddress.ip_address(s)) for s in servers.replace(",", " ").split()]
            if len(found) > 4:
                raise ValueError
        except ValueError:
            return settings_page(request, 400, servers=servers, error="Enter up to four IP addresses.")
        store.set_setting("dns_servers", json.dumps(found))
        monitor.request()
        return go("/")

    @app.post("/settings/alerts", dependencies=signed_in)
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
            return settings_page(request, 400, smtp=config, error=str(e))
        except StepError as e:
            return settings_page(request, 400, smtp=config, error=e.advice, detail=e.detail)
        alerts.save(store, config)
        return go("/settings")

    @app.post("/settings/alerts/off", dependencies=signed_in)
    def alerts_off():
        alerts.save(store, None)
        with store.db() as db:
            db.execute("DELETE FROM alerts_sent")
        return go("/settings")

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
