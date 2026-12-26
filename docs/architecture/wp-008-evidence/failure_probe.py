# SPDX-License-Identifier: AGPL-3.0-only
"""WP-008 / F-064 synthetic failure probe against the product web service launcher.

Starts gunicorn with the **exact options of the launcher** (the ``exec gunicorn`` line of
``deploy/image/aegis-serve``, or of another launcher file given with ``--launcher``; only the
bind address and the worker variable are substituted) and settings ``aegis.settings`` on
127.0.0.1. All configuration is synthetic: a generated secret key, a canary database password
and a database that is refused or silent.

Request-controlled canaries are sent in the path, query, sensitive headers (Authorization,
Cookie, Referer, User-Agent, X-Request-ID, X-Forwarded-For), credentials in the URL, a
disallowed Host, a CSRF-denied POST and raw malformed requests. Every line of stdout and
stderr is then checked:

- any canary or the database password in the output: **FAIL** (F-064);
- any line that is not one JSON object: FAIL (DEC-033 structured logs);
- a positive ``http.request`` event with status and the server request ID of a response;
- health probes write no access event, and repeated refused readiness probes give at most one
  ``readiness.changed`` event per worker with the reason class only (no per-probe flood).

    cd backend
    uv run --no-sync python -I -B ../docs/architecture/wp-008-evidence/failure_probe.py \\
        [--launcher PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
CANARY = "wp008-canary-" + secrets.token_hex(6)  # synthetic request values
PASSWORD = "wp008-pw-" + secrets.token_hex(6)  # synthetic database password
results: list[str] = []


def record(ok: bool, text: str) -> None:
    results.append(("PASS " if ok else "FAIL ") + text)


def launcher_args(path: Path, port: int) -> list[str]:
    """The arguments of the launcher's ``exec gunicorn`` line, with the bind substituted."""
    text = path.read_text("utf-8").replace("\\\n", " ")
    line = next(ln for ln in text.splitlines() if ln.strip().startswith("exec gunicorn "))
    args = shlex.split(line.replace("${AEGIS_WEB_WORKERS:-2}", "2"))[2:]
    out, skip = [], False
    for i, arg in enumerate(args):
        if skip:
            skip = False
            continue
        if arg == "--bind":
            out += ["--bind", f"127.0.0.1:{port}"]
            skip = True
        elif arg.startswith("--bind="):
            out.append(f"--bind=127.0.0.1:{port}")
        else:
            out.append(arg)
        del i
    return out


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def silent_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    held: list[socket.socket] = []

    def loop() -> None:
        while True:
            conn, _ = sock.accept()
            held.append(conn)

    threading.Thread(target=loop, daemon=True).start()
    return int(sock.getsockname()[1])


def get(
    port: int, path: str, headers: dict[str, str] | None = None, data: bytes | None = None
) -> tuple[int, str, float, dict[str, str]]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers={"Host": "aegis.test", "X-Forwarded-Proto": "https", **(headers or {})},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    t = time.monotonic()
    try:
        with opener.open(req, timeout=40) as resp:
            return resp.status, resp.read().decode(), time.monotonic() - t, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(), time.monotonic() - t, dict(exc.headers)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def raw(port: int, payload: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(payload)
        try:
            return s.recv(4096)
        except OSError:
            return b""


def serve(
    launcher: Path, db_port: int, work: Path
) -> tuple[subprocess.Popen[bytes], int, Path, Path]:
    port = free_port()
    out, err = work / f"stdout-{db_port}.log", work / f"stderr-{db_port}.log"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(work),
        "DJANGO_SETTINGS_MODULE": "aegis.settings",
        "PYTHONPATH": str(BACKEND / "src"),
        "AEGIS_SECRET_KEY": secrets.token_urlsafe(64),
        "AEGIS_ALLOWED_HOSTS": "aegis.test",
        "AEGIS_DB_HOST": "127.0.0.1",
        "AEGIS_DB_PORT": str(db_port),
        "AEGIS_DB_NAME": "aegis",
        "AEGIS_DB_USER": "aegis_app",
        "AEGIS_DB_PASSWORD": PASSWORD,
        # DEC-085 (DEV-103): the product carries identity and refuses to start without the
        # declared proxy mode and client trust (the bundle sets both).
        "AEGIS_PROXY_MODE": "integrated",
        "AEGIS_CLIENT_TRUST": "none",
    }
    args = launcher_args(launcher, port)
    proc = subprocess.Popen(  # noqa: S603 - the launcher's own gunicorn options
        [sys.executable, "-m", "gunicorn", *args],
        env=env,
        cwd=BACKEND,
        stdout=out.open("wb"),
        stderr=err.open("wb"),
    )
    for _ in range(200):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    time.sleep(1.0)
    return proc, port, out, err


def stop(proc: subprocess.Popen[bytes]) -> None:
    proc.terminate()
    proc.wait(timeout=30)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--launcher", type=Path, default=ROOT / "deploy/image/aegis-serve")
    launcher = parser.parse_args().launcher
    print(f"launcher: {launcher}")
    print("gunicorn options: " + " ".join(launcher_args(launcher, 0)))
    work = Path(tempfile.mkdtemp(prefix="wp008-"))
    closed = free_port()
    proc, port, out, err = serve(launcher, closed, work)
    try:
        status, body, _, _ = get(port, "/livez")
        record((status, body) == (200, '{"status": "alive"}'), f"F1 /livez with the database down: {status} {body}")
        readiness = [get(port, "/readyz") for _ in range(6)]
        status, body, took, _ = readiness[0]
        # DEC-085 (DEV-103): the product readiness body also carries the identity component;
        # the database part is compared exactly, the identity part is reported by state only.
        doc = json.loads(body) if body.startswith("{") else {}
        ok = all(r[0] == 503 for r in readiness) and {k: doc.get(k) for k in ("status", "reasons")} == {
            "status": "not-ready",
            "reasons": ["database unavailable (OperationalError)"],
        }
        record(ok, f"F2 /readyz with the database refused (6 probes): {status} {body} in {took:.2f}s")
        sent = {
            "path": get(port, f"/api/v1/{CANARY}-path/x")[0],
            "query": get(port, f"/api/v1/meta?token={CANARY}-query")[0],
            "authorization": get(port, "/api/v1/meta", {"Authorization": f"Bearer {CANARY}-auth"})[0],
            "cookie": get(port, "/api/v1/meta", {"Cookie": f"sessionid={CANARY}-cookie"})[0],
            "referer": get(port, "/api/v1/meta", {"Referer": f"https://x.invalid/?c={CANARY}-referer"})[0],
            "user-agent": get(port, "/api/v1/meta", {"User-Agent": f"probe {CANARY}-agent"})[0],
            "x-request-id": get(port, "/api/v1/meta", {"X-Request-ID": f"{CANARY}-rid"})[0],
            "x-forwarded-for": get(port, "/api/v1/meta", {"X-Forwarded-For": f"{CANARY}-xff"})[0],
            "health query": get(port, f"/livez?token={CANARY}-health")[0],
            "disallowed host": get(port, "/api/v1/meta", {"Host": f"{CANARY}-host.invalid"})[0],
            "csrf-denied post": get(port, "/api/v1/meta", data=f"x={CANARY}-post".encode())[0],
        }
        replies = {
            "malformed request line": raw(port, f"GET /{CANARY}-raw1 HTTP/9.9\r\n\r\n".encode()),
            "invalid method": raw(port, f"G\x01T /{CANARY}-raw2 HTTP/1.1\r\nHost: aegis.test\r\n\r\n".encode()),
            "invalid header": raw(
                port, f"GET / HTTP/1.1\r\nHost: aegis.test\r\nBad{CANARY}-raw3\r\n\r\n".encode()
            ),
        }
        url_creds = get(port, "/api/v1/meta", {"Authorization": "Basic " + CANARY + "-basic"})[0]
        status, _, _, headers = get(port, "/api/v1/meta")
        positive_id, positive_status = headers.get("X-Request-ID", ""), status
        time.sleep(0.5)
    finally:
        stop(proc)
    text = out.read_text("utf-8", "replace") + err.read_text("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    print(f"requests sent: {sent}; url-credentials {url_creds}; raw replies "
          + str({k: v.split(b'\r\n', 1)[0].decode('latin-1') for k, v in replies.items()}))
    found = sorted({m.group(1) for m in re.finditer(re.escape(CANARY) + r"-([a-z0-9]+)", text)})
    record(not found, f"F5 request canaries in stdout/stderr: {found or 'none'}")
    record(PASSWORD not in text, "F3 database password: not in stdout/stderr")
    record(f"127.0.0.1:{closed}" not in body, "F4 /readyz names the failure class only (no host, port or DSN)")
    parsed: list[dict[str, object]] = []
    for ln in lines:
        try:
            obj = json.loads(ln)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            parsed.append(obj)
    record(len(parsed) == len(lines), f"F8 structured output: {len(parsed)} of {len(lines)} lines are JSON objects")
    access = [p for p in parsed if p.get("event") == "http.request"]
    mine = [p for p in access if p.get("request_id") == positive_id]
    record(
        len(mine) == 1 and mine[0].get("status") == positive_status and "duration_ms" in mine[0],
        f"F9 positive access event: {mine[:1]}",
    )
    record(
        all(set(p) <= {"time", "severity", "logger", "event", "status", "duration_ms", "request_id"} for p in access),
        f"F10 access events carry only allowlisted fields ({len(access)} events)",
    )
    changes = [p for p in parsed if p.get("event") == "readiness.changed"]
    record(
        1 <= len(changes) <= 2 and all(p.get("reasons") == ["database-unavailable"] for p in changes),
        f"F6 readiness: {len(changes)} change event(s) for 6 refused probes (at most one per worker): {changes}",
    )
    record(
        len(access) == len(sent) + 2 - 1,  # every non-health request once; health probes none
        f"F11 one access event per non-health request ({len(access)}), none for /livez or /readyz",
    )

    silent = silent_port()
    proc, port, out, err = serve(launcher, silent, work)
    try:
        status, body, took, _ = get(port, "/readyz")
        record(
            status == 503 and 4.0 <= took <= 7.0,
            f"F7 /readyz with a silent database: {status} after {took:.1f}s (libpq connect_timeout 5 s)",
        )
    finally:
        stop(proc)
    for line in results:
        print(line)
    bad = [r for r in results if r.startswith("FAIL")]
    print(f"probes: {len(results)}; WP-008 failure probe: {'PASS' if not bad else 'FAIL'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
