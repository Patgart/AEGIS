# SPDX-License-Identifier: AGPL-3.0-only
"""WP-008 synthetic failure probes against the product web service (COORD-20261222-PO-010).

Starts the product's gunicorn command (the flags of ``deploy/image/aegis-serve``, settings
``aegis.settings``) on 127.0.0.1 with synthetic configuration only: a generated secret key, a
database that is unreachable or silent, and a canary database password. It records what
/livez, /readyz and the logs show. Lines start with PASS (control present), GAP (a missing
control confirmed by the probe) or FAIL (unexpected). Nothing outside the host is contacted.

    cd backend
    uv run --no-sync python -I -B ../docs/architecture/wp-008-evidence/failure_probe.py
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "backend"
CANARY = "wp008-canary-" + secrets.token_hex(6)  # synthetic request values
PASSWORD = "wp008-pw-" + secrets.token_hex(
    6
)  # synthetic database password; must not appear anywhere
results: list[str] = []


def record(kind: str, text: str) -> None:
    results.append(f"{kind} {text}")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
    return sock.getsockname()[1]


def get(port: int, path: str, headers: dict[str, str] | None = None) -> tuple[int, str, float]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers={"Host": "aegis.test", **(headers or {})}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t = time.monotonic()
    try:
        with opener.open(req, timeout=40) as resp:
            return resp.status, resp.read().decode(), time.monotonic() - t
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(), time.monotonic() - t


def serve(db_port: int, work: Path) -> tuple[subprocess.Popen[bytes], int, Path, Path]:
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
    }
    proc = subprocess.Popen(  # noqa: S603 - fixed arguments: the aegis-serve gunicorn flags
        [
            sys.executable,
            "-m",
            "gunicorn",
            "aegis.wsgi",
            "--bind",
            f"127.0.0.1:{port}",
            "--workers",
            "2",
            "--graceful-timeout",
            "25",
            "--access-logfile",
            "-",
            "--no-control-socket",
        ],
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


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="wp008-"))
    closed = free_port()
    proc, port, out, err = serve(closed, work)
    try:
        status, body, _ = get(port, "/livez")
        record(
            "PASS" if (status, body) == (200, '{"status": "alive"}') else "FAIL",
            f"F1 /livez with the database down: {status} {body} (no database dependency)",
        )
        status, body, took = get(port, "/readyz")
        ok = (
            status == 503
            and body
            == '{"status": "not-ready", "reasons": ["database unavailable (OperationalError)"]}'
        )
        record(
            "PASS" if ok else "FAIL",
            f"F2 /readyz with the database refused: {status} {body} in {took:.2f}s",
        )
        get(port, f"/livez?token={CANARY}-query")
        get(port, "/livez", {"Referer": f"https://elsewhere.invalid/?code={CANARY}-referer"})
        get(port, "/livez", {"User-Agent": f"probe {CANARY}-agent"})
        time.sleep(0.5)
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    logs = out.read_text("utf-8", "replace") + err.read_text("utf-8", "replace")
    record(
        "PASS"
        if PASSWORD not in logs and PASSWORD not in body and "password" not in logs.lower()
        else "FAIL",
        "F3 database password: not in stdout/stderr after the refused readiness check",
    )
    record(
        "PASS" if f"127.0.0.1:{closed}" not in body and str(closed) not in body else "FAIL",
        "F4 /readyz names the failure class only (no host, port or DSN)",
    )
    for part, what in (("query", "query string"), ("referer", "Referer"), ("agent", "User-Agent")):
        record(
            "GAP" if f"{CANARY}-{part}" in logs else "PASS",
            f"F5 access log ({what}): "
            f"{'written verbatim' if f'{CANARY}-{part}' in logs else 'not written'} "
            "(gunicorn default format with --access-logfile -)",
        )
    record(
        "GAP" if "Traceback" not in logs and "database unavailable" not in logs else "PASS",
        "F6 readiness failure is not logged by the app (only the access-log line shows 503)",
    )

    silent = silent_port()
    proc, port, out, err = serve(silent, work)
    try:
        status, body, took = get(port, "/readyz")
        ok = status == 503 and 4.0 <= took <= 7.0
        record(
            "PASS" if ok else "FAIL",
            f"F7 /readyz with a silent database: {status} after {took:.1f}s "
            "(libpq connect_timeout 5 s; "
            "compose health check timeout is 5 s)",
        )
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    for line in results:
        print(line)
    bad = [r for r in results if r.startswith("FAIL")]
    print(
        f"probes: {len(results)}; GAP: {sum(r.startswith('GAP') for r in results)}; "
        f"WP-008 failure probe: {'PASS' if not bad else 'FAIL'}"
    )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
