# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I3b fixture run (COORD-20261221-PO-010): the identity boundary behind real Caddy.

Not product code and not shipped. It starts the internal identity profile with gunicorn
(``apidev.identity_wsgi``) three times on this host, with the configurations of ADR-034 D7/D8:

- ``A``: integrated mode, ``AEGIS_CLIENT_ADDRESS=peer``, admin source policy 172.31.250.32/28;
- ``B``: relay mode, ``relay-trusted``, ``AEGIS_RELAY_TRUSTED_CIDRS=172.31.250.10/32``, the
  same source policy;
- ``C``: relay mode without the attestation (identity unavailable);
- ``D``: integrated mode, ``peer``, no source policy (PO-011 F-057: a missing address must be
  refused without a policy too).

In front of them run disposable containers on a private probe network: the pinned official
Caddy image in integrated mode (to ``A``), in relay mode with mTLS client authentication and
the ``servers`` block rendered by ``identity.boundary.render_relay_servers_block`` from
validated CIDRs (to ``B``, and to ``C``), a control Caddy without the ``X-Aegis-Client-Ip``
``header_up`` (to ``A``), and an nginx operator-proxy fixture holding the operator client
certificate. Clients are short-lived curl containers with fixed addresses. Throwaway PKI;
everything is removed at the end. A fresh database ``i3b_boundary`` is created on the
PostgreSQL server of ``AEGIS_TEST_PG_DSN`` and dropped afterwards.

Each case checks the HTTP status and problem code the client gets, and in the database the
security event's client address and, for refused requests, the value-level state of
``identity_tests.denial`` (admission attempts per key and budget usage on seeded existing rows,
context attempts, events, streaks, devices, recovery codes and the session registry including
last activity): a refused request must change none of it (PO-011). The session cases sign a
synthetic administrator in through the integrated Caddy and then use that session through the
Caddy without ``header_up`` (apps ``A`` and ``D``) and from outside the policy, with its last
activity set five minutes back first, so that an activity refresh would show. Synthetic data
only; the administrator is enrolled by a subprocess on the fixture database with a throwaway
key ring.

Usage (from ``backend/``, K1 environment): ``python -m identity_tests.caddy_boundary
--caddy <image> --nginx <image>``. Exit status 0 only if every case passes.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from identity_tests.denial import differences, seed, snapshot

BACKEND = Path(__file__).resolve().parents[1]
P = "i3b"
SUBNET = "172.31.250.0/24"
NGINX_IP = "172.31.250.10"
POLICY = "172.31.250.32/28"
INSIDE = "172.31.250.40"
INSIDE_2 = "172.31.250.41"
OUTSIDE = "172.31.250.60"
HOST = "aegis.example.test"
DB = "i3b_boundary"
# Paths inside the short-lived client container (never on this host).
JAR, CSRF_FILE, OUT_FILE = "/tmp/j", "/tmp/csrf", "/tmp/out"  # noqa: S108
SESSION_JAR = "/jar/session"  # a host temp directory mounted read-write: one jar for S cases
SEEDED_USER = "nobody-seeded"

UPSTREAM = """(upstream) {{
\treverse_proxy host.docker.internal:{port} {{
\t\theader_up X-Forwarded-Proto https
\t\theader_up -Forwarded
\t\theader_up -X-Real-IP
\t\theader_up -X-Forwarded-Port
{client_ip}\t}}
}}
"""
CLIENT_IP_LINE = "\t\theader_up X-Aegis-Client-Ip {client_ip}\n"


def run(*args: str, check: bool = True, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    # Fixed programs (docker, openssl) with arguments built here; no external input.
    return subprocess.run(list(args), check=check, capture_output=True, text=True, **kwargs)


def caddyfile(port: int, *, relay: str | None, header: bool = True) -> str:
    from identity import boundary

    globals_ = "{\n\tadmin off\n\tauto_https disable_redirects\n\tskip_install_trust\n"
    tls = "\ttls /certs/server.pem /certs/server.key\n"
    if relay is not None:
        globals_ += boundary.render_relay_servers_block(boundary.validate_relay_cidrs(relay))
        tls = (
            "\ttls /certs/server.pem /certs/server.key {\n\t\tclient_auth {\n"
            "\t\t\tmode require_and_verify\n"
            "\t\t\ttrust_pool file /certs/operator-client-ca.pem\n\t\t}\n\t}\n"
        )
    globals_ += "}\n"
    upstream = UPSTREAM.format(port=port, client_ip=CLIENT_IP_LINE if header else "")
    return f"{globals_}{upstream}{HOST}:443 {{\n{tls}\timport upstream\n}}\n"


NGINX_CONF = """events {}
http {
\tserver {
\t\tlisten 443 ssl;
\t\tserver_name HOST;
\t\tssl_certificate /certs/server.pem;
\t\tssl_certificate_key /certs/server.key;
LOCATIONS\t}
}
""".replace("HOST", HOST)
LOCATION = """\t\tlocation /NAME/ {
\t\t\tproxy_pass https://TARGET/;
\t\t\tproxy_set_header Host HOST;
\t\t\tproxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
\t\t\tproxy_ssl_server_name on;
\t\t\tproxy_ssl_name HOST;
\t\t\tproxy_ssl_verify on;
\t\t\tproxy_ssl_trusted_certificate /certs/ca.pem;
\t\t\tproxy_ssl_certificate /certs/client.pem;
\t\t\tproxy_ssl_certificate_key /certs/client.key;
\t\t}
""".replace("HOST", HOST)


def pki(work: Path) -> None:
    def ossl(*args: str) -> None:
        run("openssl", *args, cwd=work)

    ec = ("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes")
    ossl(
        "req",
        "-x509",
        *ec,
        "-days",
        "1",
        "-subj",
        "/CN=i3b-ca",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
    )
    ossl("req", *ec, "-subj", f"/CN={HOST}", "-keyout", "server.key", "-out", "server.csr")
    (work / "san.ext").write_text(f"subjectAltName=DNS:{HOST}\n")
    ossl(
        "x509",
        "-req",
        "-in",
        "server.csr",
        "-CA",
        "ca.pem",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-days",
        "1",
        "-extfile",
        "san.ext",
        "-out",
        "server.pem",
    )
    ossl(
        "req",
        "-x509",
        *ec,
        "-days",
        "1",
        "-subj",
        "/CN=operator-client-ca",
        "-keyout",
        "opca.key",
        "-out",
        "operator-client-ca.pem",
    )
    ossl("req", *ec, "-subj", "/CN=operator-proxy", "-keyout", "client.key", "-out", "client.csr")
    ossl(
        "x509",
        "-req",
        "-in",
        "client.csr",
        "-CA",
        "operator-client-ca.pem",
        "-CAkey",
        "opca.key",
        "-CAcreateserial",
        "-days",
        "1",
        "-out",
        "client.pem",
    )
    ossl(
        "req",
        "-x509",
        *ec,
        "-days",
        "1",
        "-subj",
        "/CN=rogue",
        "-keyout",
        "rogue.key",
        "-out",
        "rogue.pem",
    )
    for item in work.iterdir():
        item.chmod(0o644)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("0.0.0.0", 0))  # noqa: S104 - reachable from the probe containers only
        return int(probe.getsockname()[1])


@dataclass
class App:
    name: str
    port: int
    proc: subprocess.Popen[bytes]
    log: Path


def start_app(name: str, env: dict[str, str], work: Path) -> App:
    port = free_port()
    log = work / f"app-{name}.log"
    handle = log.open("wb")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "apidev.identity_wsgi:application",
            "--bind",
            f"0.0.0.0:{port}",
            "--workers",
            "1",
            "--no-control-socket",
        ],
        env=env,
        cwd=BACKEND,
        stdout=handle,
        stderr=subprocess.STDOUT,
    )
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    if proc.poll() is not None:
        raise SystemExit(f"app {name} did not start:\n{log.read_text()}")
    return App(name, port, proc, log)


class Fixture:
    def __init__(self, caddy: str, nginx: str, dsn: str) -> None:
        self.caddy = caddy
        self.nginx = nginx
        self.admin = conninfo_to_dict(dsn)
        self.work = Path(tempfile.mkdtemp(prefix="i3b-"))
        self.apps: list[App] = []
        self.containers: list[str] = []
        self.results: list[tuple[str, bool, str]] = []
        self.ring_root = Path(tempfile.mkdtemp(prefix="i3b-ring-"))
        self.jars = Path(tempfile.mkdtemp(prefix="i3b-jar-"))
        self.account: dict[str, str] = {}

    # --- database ------------------------------------------------------------------------
    def admin_conn(self, dbname: str) -> psycopg.Connection[Any]:
        params = {k: str(v) for k, v in {**self.admin, "dbname": dbname}.items() if v}
        return psycopg.connect(make_conninfo(**params), autocommit=True)

    def create_db(self) -> str:
        with self.admin_conn(str(self.admin.get("dbname", "postgres"))) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(DB)))
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB)))
        return make_conninfo(**{k: str(v) for k, v in {**self.admin, "dbname": DB}.items() if v})

    def drop_db(self) -> None:
        with self.admin_conn(str(self.admin.get("dbname", "postgres"))) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(DB))
            )

    def execute(self, query: str, params: Any = ()) -> list[tuple[Any, ...]]:
        with self.admin_conn(DB) as conn:
            cursor = conn.execute(query, params)
            return list(cursor.fetchall()) if cursor.description else []

    def state(self) -> dict[str, Any]:
        return snapshot(self.execute)

    def events(self) -> int:
        return len(self.state()["events"])

    def seed_for(self, ip: str) -> None:
        """Existing admission rows for the client address and ``SEEDED_USER`` (PO-011)."""
        from datetime import UTC, datetime

        from identity import admission, signin

        seed(
            self.execute,
            window=admission.window_start(datetime.now(UTC)),
            address_keys=[admission.address_key(ip)],
            account_keys=[admission.account_key(signin.fold(SEEDED_USER))],
        )

    def last_event_address(self) -> str | None:
        with self.admin_conn(DB) as conn:
            row = conn.execute(
                "SELECT host(client_address) FROM identity_securityevent ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return None if row is None else row[0]

    # --- containers ------------------------------------------------------------------------
    def docker(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return run("docker", *args, check=check, timeout=120)

    def container(
        self, name: str, ip: str, image: str, *mounts: str, args: tuple[str, ...] = ()
    ) -> None:
        full = f"{P}-{name}"
        volumes = [x for m in mounts for x in ("-v", m)]
        self.docker(
            "run",
            "-d",
            "--name",
            full,
            "--network",
            f"{P}-front",
            "--ip",
            ip,
            "--add-host",
            "host.docker.internal:host-gateway",
            *volumes,
            *args,
            image,
        )
        self.containers.append(full)

    def cleanup(self) -> None:
        for name in self.containers:
            self.docker("rm", "-f", name, check=False)
        self.docker("network", "rm", f"{P}-front", check=False)
        shutil.rmtree(self.ring_root, ignore_errors=True)
        shutil.rmtree(self.jars, ignore_errors=True)
        for app in self.apps:
            app.proc.terminate()
            try:
                app.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                app.proc.kill()
        self.drop_db()
        shutil.rmtree(self.work, ignore_errors=True)

    def setup(self) -> None:
        from identity_tests.support import make_ring

        pki(self.work)
        dsn = self.create_db()
        ring = self.ring_root / "ring"
        make_ring(ring)
        base = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("AEGIS_") and k != "DJANGO_SETTINGS_MODULE"
        }
        base |= {
            "DJANGO_SETTINGS_MODULE": "apidev.identity_settings",
            "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND)]),
            "AEGIS_TEST_PG_DSN": dsn,
            # The same key as this process, so that seeded admission keys match the apps'.
            "AEGIS_SECRET_KEY": os.environ["AEGIS_SECRET_KEY"],
            "AEGIS_ALLOWED_HOSTS": HOST,
            "AEGIS_IDENTITY_KEYRING_DIR": str(ring),
        }
        migrate = subprocess.run(
            [sys.executable, "-m", "django", "migrate", "--no-input", "-v", "0"],
            env={**base, "AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "peer"},
            cwd=BACKEND,
            capture_output=True,
            text=True,
            check=False,
        )
        if migrate.returncode != 0:
            raise SystemExit(f"migrate failed:\n{migrate.stderr}")
        enrol = subprocess.run(
            [sys.executable, "-m", "identity_tests.caddy_boundary", "--enrol-only"],
            env={
                **base,
                "AEGIS_PROXY_MODE": "integrated",
                "AEGIS_CLIENT_ADDRESS": "peer",
                # the in-process test client's REMOTE_ADDR (identity_tests.support.CADDY)
                "AEGIS_PROXY_PEERS": "172.31.0.2",
                "AEGIS_PROXY_EDGE_SUBNETS": "172.31.0.0/24",
            },
            cwd=BACKEND,
            capture_output=True,
            text=True,
            check=False,
        )
        if enrol.returncode != 0:
            raise SystemExit("enrolment of the synthetic administrator failed")
        self.account = json.loads(enrol.stdout.strip().splitlines()[-1])
        configs = {
            "A": {
                "AEGIS_PROXY_MODE": "integrated",
                "AEGIS_CLIENT_ADDRESS": "peer",
                "AEGIS_ADMIN_SOURCE_CIDRS": POLICY,
            },
            "B": {
                "AEGIS_PROXY_MODE": "relay",
                "AEGIS_CLIENT_ADDRESS": "relay-trusted",
                "AEGIS_RELAY_TRUSTED_CIDRS": f"{NGINX_IP}/32",
                "AEGIS_ADMIN_SOURCE_CIDRS": POLICY,
            },
            "C": {"AEGIS_PROXY_MODE": "relay"},
            "D": {"AEGIS_PROXY_MODE": "integrated", "AEGIS_CLIENT_ADDRESS": "peer"},
        }
        # PO-021 (D7 peer verification): each app trusts exactly one Caddy, so the two control
        # Caddies without the overwrite get their own instances (A2, D2) of the same
        # configuration as A and D; all share the fixture database.
        configs["A2"] = dict(configs["A"])
        configs["D2"] = dict(configs["D"])
        # F-073: each Caddy is the planned peer (network + 2) of its own /29 edge subnet.
        peers = {"A": 66, "B": 74, "C": 82, "A2": 90, "D2": 98, "D": 106}
        ports = {}
        for name, values in configs.items():
            values = {
                **values,
                "AEGIS_PROXY_PEERS": f"172.31.250.{peers[name]}",
                "AEGIS_PROXY_EDGE_SUBNETS": f"172.31.250.{peers[name] - 2}/29",
            }
            app = start_app(name, {**base, **values}, self.work)
            self.apps.append(app)
            ports[name] = app.port
        files = {
            "Caddyfile.int": caddyfile(ports["A"], relay=None),
            "Caddyfile.relay": caddyfile(ports["B"], relay=f"{NGINX_IP}/32"),
            "Caddyfile.unattested": caddyfile(ports["C"], relay=f"{NGINX_IP}/32"),
            "Caddyfile.noheader": caddyfile(ports["A2"], relay=None, header=False),
            "Caddyfile.noheader-d": caddyfile(ports["D2"], relay=None, header=False),
            "Caddyfile.int-d": caddyfile(ports["D"], relay=None),
        }
        for name, text in files.items():
            (self.work / name).write_text(text)
        locations = "".join(
            LOCATION.replace("NAME", name).replace("TARGET", target)
            for name, target in (("relay", "relay"), ("unattested", "unattested"))
        )
        (self.work / "nginx.conf").write_text(NGINX_CONF.replace("LOCATIONS", locations))
        for item in self.work.iterdir():
            item.chmod(0o644)
        self.docker("network", "create", "--subnet", SUBNET, f"{P}-front")
        certs = f"{self.work}:/certs:ro"
        for name, ip, conf in (
            ("int", "172.31.250.66", "Caddyfile.int"),
            ("relay", "172.31.250.74", "Caddyfile.relay"),
            ("unattested", "172.31.250.82", "Caddyfile.unattested"),
            ("noheader", "172.31.250.90", "Caddyfile.noheader"),
            ("noheader-d", "172.31.250.98", "Caddyfile.noheader-d"),
            ("int-d", "172.31.250.106", "Caddyfile.int-d"),
        ):
            self.container(
                name, ip, self.caddy, certs, f"{self.work / conf}:/etc/caddy/Caddyfile:ro"
            )
        self.container(
            "nginx",
            NGINX_IP,
            self.nginx,
            certs,
            f"{self.work / 'nginx.conf'}:/etc/nginx/nginx.conf:ro",
            args=("--add-host", "relay:172.31.250.74", "--add-host", "unattested:172.31.250.82"),
        )
        time.sleep(4)

    # --- clients ---------------------------------------------------------------------------
    def client(
        self,
        ip: str,
        target: str,
        prefix: str = "",
        tls: tuple[str, ...] = (),
        spoof: bool = False,
        body: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        """CSRF token, then ``createSession``: returns (HTTP status or -curl exit, body)."""
        payload = json.dumps(
            body or {"username": "nobody-" + secrets.token_hex(4), "password": "synthetic-wrong-pw"}
        )
        forged = (
            [
                "-H",
                "X-Forwarded-For: 203.0.113.7",
                "-H",
                "X-Aegis-Client-Ip: 198.51.100.9",
                "-H",
                "Forwarded: for=192.0.2.1",
                "-H",
                "X-Real-IP: 192.0.2.2",
            ]
            if spoof
            else []
        )
        base = f"https://{HOST}{prefix}"
        common = [
            "curl",
            "-sS",
            "--max-time",
            "10",
            "--cacert",
            "/certs/ca.pem",
            *tls,
            *forged,
            "--resolve",
            f"{HOST}:443:{target}",
            "-c",
            JAR,
            "-b",
            JAR,
        ]
        first = shlex.join([*common, f"{base}/api/v1/auth/csrf", "-o", CSRF_FILE])
        second = shlex.join(
            [
                *common,
                "-o",
                OUT_FILE,
                "-w",
                "%{http_code}",
                "-H",
                "Origin: https://" + HOST,
                "-H",
                "Content-Type: application/json",
                "--data",
                payload,
                f"{base}/api/v1/session",
            ]
        )
        script = (
            f"{first} || exit $?; "
            'tok=$(sed \'s/.*"csrf_token": *"\\([^"]*\\)".*/\\1/\' /tmp/csrf); '
            f'{second} -H "X-CSRFToken: $tok" || exit $?; echo; cat /tmp/out'
        )
        name = f"{P}-client-{secrets.token_hex(3)}"
        done = self.docker(
            "run",
            "--rm",
            "--name",
            name,
            "--network",
            f"{P}-front",
            "--ip",
            ip,
            "-v",
            f"{self.work}:/certs:ro",
            "--entrypoint",
            "sh",
            self.nginx,
            "-c",
            script,
            check=False,
        )
        if done.returncode != 0:
            return -done.returncode, done.stderr.strip()[:160]
        status, _, rest = done.stdout.partition("\n")
        try:
            return int(status), json.loads(rest) if rest.strip() else None
        except ValueError:
            return 0, done.stdout[:160]

    def request(
        self, ip: str, target: str, method: str, path: str, body: dict[str, str] | None = None
    ) -> tuple[int, Any]:
        """One request with the session cookie jar of the S cases (CSRF token from the jar's
        session first): (HTTP status or -curl exit, body)."""
        base = f"https://{HOST}"
        common = [
            "curl",
            "-sS",
            "--max-time",
            "10",
            "--cacert",
            "/certs/ca.pem",
            "--resolve",
            f"{HOST}:443:{target}",
            "-c",
            SESSION_JAR,
            "-b",
            SESSION_JAR,
        ]
        first = shlex.join([*common, f"{base}/api/v1/auth/csrf", "-o", CSRF_FILE])
        data = ["-H", "Content-Type: application/json", "--data", json.dumps(body)] if body else []
        second = shlex.join(
            [
                *common,
                "-X",
                method,
                "-o",
                OUT_FILE,
                "-w",
                "%{http_code}",
                "-H",
                "Origin: https://" + HOST,
                *data,
                f"{base}{path}",
            ]
        )
        script = (
            f"{first} || exit $?; "
            'tok=$(sed \'s/.*"csrf_token": *"\\([^"]*\\)".*/\\1/\' /tmp/csrf); '
            f'{second} -H "X-CSRFToken: $tok" || exit $?; echo; cat /tmp/out'
        )
        done = self.docker(
            "run",
            "--rm",
            "--name",
            f"{P}-client-{secrets.token_hex(3)}",
            "--network",
            f"{P}-front",
            "--ip",
            ip,
            "-v",
            f"{self.work}:/certs:ro",
            "-v",
            f"{self.jars}:/jar",
            "--entrypoint",
            "sh",
            self.nginx,
            "-c",
            script,
            check=False,
        )
        if done.returncode != 0:
            return -done.returncode, done.stderr.strip()[:160]
        status, _, rest = done.stdout.partition("\n")
        try:
            return int(status), json.loads(rest) if rest.strip() else None
        except ValueError:
            return 0, done.stdout[:160]

    def idle_back(self) -> None:
        """Set the session's last activity five minutes back, so that a refresh would show."""
        self.execute(
            "UPDATE identity_sessionrecord SET last_seen_at = now() - interval '5 minutes'"
        )

    def session_denied_case(
        self,
        name: str,
        ip: str,
        target: str,
        method: str,
        path: str,
        status_want: int,
        code: str | None,
    ) -> None:
        self.idle_back()
        self.seed_for(ip)
        before = self.state()
        status, body = self.request(ip, target, method, path)
        changed = differences(before, self.state())
        got_code = body.get("code") if isinstance(body, dict) else None
        leaks = isinstance(body, dict) and bool(
            {"principal", "csrf_token", "secret", "uri"} & set(body)
        )
        ok = status == status_want and got_code == code and not changed and not leaks
        self.case(
            name,
            ok,
            f"client={ip} status={status} code={got_code} changed={changed} "
            "(session idle 5 min, seeded rows; values must not change)",
        )

    def session_allowed_case(self, name: str, ip: str, target: str, method: str, path: str) -> None:
        self.idle_back()
        before = self.state()["sessions"]
        status, body = self.request(ip, target, method, path)
        after = self.state()["sessions"]
        refreshed = len(before) == len(after) == 1 and after[0][2] > before[0][2]
        ok = status == 200 and isinstance(body, dict) and refreshed
        self.case(name, ok, f"client={ip} status={status} activity recorded={refreshed}")

    def sign_in(self) -> None:
        """S0: the synthetic administrator signs in through the integrated Caddy (app A)."""
        from datetime import UTC, datetime

        from identity import totp
        from identity_tests.support import secret_bytes

        account = self.account
        first, _ = self.request(
            INSIDE,
            "172.31.250.66",
            "POST",
            "/api/v1/session",
            {"username": account["username"], "password": account["password"]},
        )
        # A new TOTP step: the enrolment used the current one (replay protection).
        time.sleep(31 - time.time() % 30)
        code = totp.totp(secret_bytes(account["secret"]), datetime.now(UTC))
        second, body = self.request(
            INSIDE, "172.31.250.66", "POST", "/api/v1/session/second_factor", {"totp_code": code}
        )
        done = isinstance(body, dict) and body.get("next") == "done"
        self.case(
            "S0 sign-in through the integrated Caddy (control)",
            first == 200 and second == 200 and done,
            f"client={INSIDE} statuses={first},{second}",
        )

    def case(self, name: str, ok: bool, detail: str) -> None:
        self.results.append((name, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}", flush=True)

    def address_case(self, name: str, ip: str, target: str, want: str, **kw: Any) -> None:
        before = self.events()
        status, _ = self.client(ip, target, **kw)
        seen = self.last_event_address()
        ok = status == 401 and seen == want and self.events() == before + 1
        self.case(name, ok, f"client={ip} status={status} event address={seen} want={want}")

    def refused_case(
        self, name: str, ip: str, target: str, status_want: int, code: str | None, **kw: Any
    ) -> None:
        self.seed_for(ip)
        before = self.state()
        status, body = self.client(
            ip, target, body={"username": SEEDED_USER, "password": "-".join(("x", "pw"))}, **kw
        )
        changed = differences(before, self.state())
        got_code = body.get("code") if isinstance(body, dict) else None
        leaks = isinstance(body, dict) and set(body) - {
            "type",
            "title",
            "status",
            "code",
            "request_id",
            "detail",
            "errors",
        }
        ok = status == status_want and got_code == code and not changed and not leaks
        self.case(
            name,
            ok,
            f"client={ip} status={status} code={got_code} changed={changed} "
            "(seeded admission rows; values must not change)",
        )

    def tls_case(self, name: str, ip: str, target: str, tls: tuple[str, ...]) -> None:
        self.seed_for(ip)
        before = self.state()
        status, _ = self.client(ip, target, tls=tls)
        ok = status in (-35, -56) and differences(before, self.state()) == []
        self.case(name, ok, f"client={ip} curl exit {-status if status < 0 else status}")

    def readiness_case(self, name: str, target: str, prefix: str, want: dict[str, Any]) -> None:
        name_ = f"{P}-client-{secrets.token_hex(3)}"
        done = self.docker(
            "run",
            "--rm",
            "--name",
            name_,
            "--network",
            f"{P}-front",
            "--ip",
            INSIDE,
            "-v",
            f"{self.work}:/certs:ro",
            "--entrypoint",
            "curl",
            self.nginx,
            "-sS",
            "--max-time",
            "10",
            "--cacert",
            "/certs/ca.pem",
            "--resolve",
            f"{HOST}:443:{target}",
            f"https://{HOST}{prefix}/readyz",
            check=False,
        )
        try:
            identity = json.loads(done.stdout).get("identity")
        except ValueError:
            identity = None
        self.case(name, identity == want, f"identity={identity}")

    def run_cases(self) -> None:
        relay_cert = ("--cert", "/certs/client.pem", "--key", "/certs/client.key")
        rogue = ("--cert", "/certs/rogue.pem", "--key", "/certs/rogue.key")
        print("== integrated mode (Caddy -> app A: peer, policy " + POLICY + ")")
        self.address_case("I1 plain request keyed on the TCP peer", INSIDE, "172.31.250.66", INSIDE)
        self.address_case(
            "I2 spoofed forwarding headers ignored", INSIDE, "172.31.250.66", INSIDE, spoof=True
        )
        self.refused_case(
            "I3 outside the source policy: 403 before admission",
            OUTSIDE,
            "172.31.250.66",
            403,
            "source-not-allowed",
        )
        self.refused_case(
            "I4 outside, spoofing an allowed address",
            OUTSIDE,
            "172.31.250.66",
            403,
            "source-not-allowed",
            spoof=True,
        )
        self.readiness_case(
            "I5 readiness",
            "172.31.250.66",
            "",
            {
                "state": "available",
                "reason": None,
                "proxy_mode": "integrated",
                "admin_source_policy": "enforced (1 networks)",
                "proxy_peer": "configured",  # through Caddy: no addresses, no counter
            },
        )
        print("== relay mode (operator proxy -> Caddy mTLS, trusted 172.31.250.10/32, strict)")
        self.address_case(
            "R1 via operator proxy: appended client", INSIDE, NGINX_IP, INSIDE, prefix="/relay"
        )
        self.address_case(
            "R2 via operator proxy, spoofed headers ignored",
            INSIDE,
            NGINX_IP,
            INSIDE,
            prefix="/relay",
            spoof=True,
        )
        self.address_case(
            "R3 operator certificate from an untrusted peer: own address",
            INSIDE_2,
            "172.31.250.74",
            INSIDE_2,
            tls=relay_cert,
            spoof=True,
        )
        self.tls_case(
            "R4 direct without client certificate: TLS refused", INSIDE, "172.31.250.74", ()
        )
        self.tls_case(
            "R5 direct with rogue client certificate: TLS refused", INSIDE, "172.31.250.74", rogue
        )
        self.refused_case(
            "R6 outside the source policy via proxy: 403",
            OUTSIDE,
            NGINX_IP,
            403,
            "source-not-allowed",
            prefix="/relay",
        )
        self.refused_case(
            "R7 outside, spoofing an allowed X-Forwarded-For",
            OUTSIDE,
            NGINX_IP,
            403,
            "source-not-allowed",
            prefix="/relay",
            spoof=True,
        )
        print("== relay mode without attestation (app C)")
        self.refused_case(
            "U1 identity unavailable: fixed 503",
            INSIDE,
            NGINX_IP,
            503,
            "identity-unavailable",
            prefix="/unattested",
        )
        self.readiness_case(
            "U2 readiness says why",
            NGINX_IP,
            "/unattested",
            {
                "state": "unavailable",
                "reason": "relay client address not configured",
                "proxy_mode": "relay",
                "admin_source_policy": "unset",
                "proxy_peer": "configured",
            },
        )
        print("== control: Caddy without the X-Aegis-Client-Ip header_up (app A)")
        self.refused_case(
            "N1 no Caddy value: 400, fail closed", INSIDE, "172.31.250.90", 400, "validation-error"
        )
        # Hazard control: the app cannot tell a Caddy-written value from a client value that a
        # misconfigured Caddy passes through; the forged 198.51.100.9 is used (outside the
        # policy here, so 403). The product Caddyfile must overwrite the header (D7, O1).
        self.refused_case(
            "N2 control (hazard): without header_up a forged value reaches the app",
            INSIDE,
            "172.31.250.90",
            403,
            "source-not-allowed",
            spoof=True,
        )
        print("== session with a missing address or from outside (PO-011 F-056/F-057)")
        self.sign_in()
        self.session_allowed_case(
            "S1 session read from inside through Caddy: 200, activity recorded (control)",
            INSIDE,
            "172.31.250.66",
            "GET",
            "/api/v1/session",
        )
        for label, target in (("A, policy", "172.31.250.90"), ("D, no policy", "172.31.250.98")):
            self.session_denied_case(
                f"S2 no Caddy value ({label}): session read 401",
                INSIDE,
                target,
                "GET",
                "/api/v1/session",
                401,
                "unauthenticated",
            )
            self.session_denied_case(
                f"S3 no Caddy value ({label}): TOTP start 403",
                INSIDE,
                target,
                "POST",
                "/api/v1/session/totp",
                403,
                "source-not-allowed",
            )
        self.session_denied_case(
            "S4 outside the policy (A): session read 401",
            OUTSIDE,
            "172.31.250.66",
            "GET",
            "/api/v1/session",
            401,
            "unauthenticated",
        )
        self.session_denied_case(
            "S5 outside the policy (A): TOTP start 403",
            OUTSIDE,
            "172.31.250.66",
            "POST",
            "/api/v1/session/totp",
            403,
            "source-not-allowed",
        )
        self.session_allowed_case(
            "S6 the same session with a Caddy value and no policy (D): 200 (control)",
            OUTSIDE,
            "172.31.250.106",
            "GET",
            "/api/v1/session",
        )


def enrol_only() -> None:
    """Subprocess helper: enrol the synthetic administrator on the fixture database and print
    what the parent needs to sign in (synthetic throwaway values, never logged)."""
    import django

    sys.path[:0] = [str(BACKEND / "src"), str(BACKEND)]
    django.setup()
    from datetime import UTC, datetime

    from identity_tests.support import Browser, enrol_admin

    browser = Browser("192.0.2.1")
    admin = enrol_admin(browser, datetime.now(UTC), username="fixture-admin")
    assert browser.send("DELETE", "/api/v1/session").status_code == 204  # one session: S0's
    import base64

    secret = base64.b32encode(admin.secret).decode().rstrip("=")
    print(json.dumps({"username": admin.username, "password": admin.password, "secret": secret}))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--caddy", required=True)
    parser.add_argument("--nginx", required=True)
    parser.add_argument("--enrol-only", action="store_true", help=argparse.SUPPRESS)
    if "--enrol-only" in sys.argv:
        enrol_only()
        return 0
    args = parser.parse_args()
    dsn = os.environ.get("AEGIS_TEST_PG_DSN")
    if not dsn:
        raise SystemExit("AEGIS_TEST_PG_DSN is required (a disposable PostgreSQL)")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "apidev.identity_settings")
    os.environ.setdefault("AEGIS_SECRET_KEY", secrets.token_urlsafe(48))  # this process only
    sys.path[:0] = [str(BACKEND / "src"), str(BACKEND)]
    import django

    django.setup()
    fixture = Fixture(args.caddy, args.nginx, dsn)
    try:
        fixture.setup()
        fixture.run_cases()
        caddy = fixture.docker("exec", f"{P}-int", "caddy", "version").stdout.strip()
        nginx = fixture.docker("exec", f"{P}-nginx", "nginx", "-v").stderr.strip()
        print(f"caddy: {caddy}  nginx: {nginx}")
    finally:
        fixture.cleanup()
    failed = [name for name, ok, _ in fixture.results if not ok]
    total = len(fixture.results)
    print(f"I3b Caddy boundary: {'PASS' if not failed else 'FAIL'} ({total - len(failed)}/{total})")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
