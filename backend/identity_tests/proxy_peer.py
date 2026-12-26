# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 isolated proxy verification (COORD-20261222-PO-021, ADR-034 D7, DEC-029 D7).

Not product code and not shipped. A disposable Docker Compose fixture per proxy mode: the
pinned official PostgreSQL and Caddy images and the AEGIS application image running the
internal identity profile (``apidev.identity_settings``, this checkout's ``backend/`` mounted
read-only; uid 10001, read-only root). The edge network between Caddy and the app is planned
by ``identity.edge.plan`` (Caddy fixed at the second host address, dynamic allocation confined
to the upper half) and the app is told that exact peer per enabled family. Nothing touches
``aegisctl``, the product bundle or any live target.

Cases (each PASS/FAIL with the observed value):

- G: the effective Caddyfile adapted by the pinned Caddy (``caddy adapt``) passes the guard
  (``identity.edge.check_adapted``) in integrated and relay mode; the controls without the
  ``X-Aegis-Client-Ip`` overwrite, with an extra or a deleting directive, with another
  upstream, relay without ``trusted_proxies_strict`` or with a wider range are refused.
- P: allocation: the plan is deterministic, refuses a subnet that collides with a network in
  use (a decoy Docker network) and Docker refuses a second container on the peer address.
- N: normal request through Caddy (IPv4, and IPv6 with ``--ipv6``): the event records the
  client's real address; a forged ``X-Aegis-Client-Ip`` is overwritten.
- W: wrong peer: a container on the edge network calling the app directly (with a forged
  header), and a correctly configured second Caddy at another address: 503
  ``identity-unavailable``, no event; readiness counts them. Direct access from the client
  network is impossible (the app is not on it).
- M: missing peer configuration: identity unavailable (readiness says why, the service stays
  healthy); a peer outside the subnet: start-up refused.
- H: health: the container health check (readiness from loopback, as in the product bundle)
  stays healthy; readiness through Caddy reports the peer.
- R: restart and upgrade: after ``restart`` and after recreating both services with a new
  application image tag, Caddy has the same address and requests still verify.
- X: control (hazard): a genuine Caddy at the peer address *without* the overwrite lets a
  forged value through; the guard refuses that configuration (G) and the live forged-header
  probe detects it.

Usage (repository root): ``python3 -I -B backend/identity_tests/proxy_peer.py --app-image IMG
--caddy IMG --db IMG --client IMG [--ipv6] [--keep]``. Standard library only (Python 3.10+).
Exit 0 only if every case passes.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import ipaddress
import json
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
HOST = "aegis.example.test"
UID = "10001:10001"
WRONG = "not-the-password-" + "x" * 8
# Stand-ins for the installer's records, so the product readiness the health check uses can
# turn ready (the product bundle's db-init and migration job write these; not reproduced here).
SEED_SQL = (
    "CREATE SCHEMA aegis_ops",
    "CREATE TABLE aegis_ops.installation"
    " (installation_id uuid PRIMARY KEY DEFAULT gen_random_uuid())",
    "INSERT INTO aegis_ops.installation DEFAULT VALUES",
    "CREATE TABLE aegis_ops.update_marker"
    " (update_id uuid, created_at timestamptz, record_sha256 text, outcome text)",
    "CREATE TABLE aegis_ops.recovery"
    " (update_id uuid, dump_sha256 text, record_sha256 text, restored_at timestamptz)",
    "CREATE TABLE aegis_migration_integrity (app varchar(255), name varchar(255), sha256 char(64))",
)
SEED = """
import json, sys
import django
django.setup()
from django.db import connection
from aegis.ops import state
files = state.artifact_migrations()
with connection.cursor() as cur:
    for statement in json.loads(sys.argv[1]):
        cur.execute(statement)
    for key in state.applied_migrations():
        if key in files:
            cur.execute(
                "INSERT INTO aegis_migration_integrity VALUES (%s, %s, %s)",
                [*key.split(".", 1), files[key]],
            )
print("seeded")
"""


def _load_edge() -> Any:
    spec = importlib.util.spec_from_file_location(
        "aegis_identity_edge", BACKEND / "identity" / "edge.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError("identity/edge.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


edge = _load_edge()


def outside_peer(plan: Any) -> str:
    """An IPv4 address outside every subnet of ``plan`` (case M2, F-101).

    Derived from the actual plan instead of a fixed address: the second host of the adjacent
    block above the planned IPv4 subnet (plans are private ranges, so it always exists), the
    same shape as a planned peer but never one. Raises if it lies in a planned subnet.
    """
    net = plan.families[0].subnet
    candidate = ipaddress.ip_address(int(net.network_address) + net.num_addresses + 2)
    if any(candidate in f.subnet for f in plan.families if f.subnet.version == 4):
        raise AssertionError(f"derived outside peer {candidate} lies in the plan")
    return str(candidate)


def run(
    *args: str, check: bool = True, timeout: int = 180, **kw: Any
) -> subprocess.CompletedProcess[str]:
    # Fixed programs (docker) with arguments built here; no external input.
    return subprocess.run(
        list(args), check=check, capture_output=True, text=True, timeout=timeout, **kw
    )


HEALTH = (
    "import sys,urllib.request as u; sys.exit(0 if u.urlopen(u.Request("
    f"'http://127.0.0.1:8000/readyz', headers={{'Host': '{HOST}'}}), timeout=3).status == 200"
    " else 1)"
)
UPSTREAM_LINES = (
    "\t\theader_up X-Forwarded-Proto https\n\t\theader_up -Forwarded\n\t\theader_up -X-Real-IP\n"
)


def caddyfile(*, relay: str | None = None, header: str = "set", upstream: str = "app:8000") -> str:
    globals_ = "{\n\tadmin off\n\tauto_https disable_redirects\n\tskip_install_trust\n"
    if relay is not None:
        globals_ += (
            f"\tservers {{\n\t\ttrusted_proxies static {relay}\n\t\ttrusted_proxies_strict\n\t}}\n"
        )
    globals_ += "}\n"
    lines = UPSTREAM_LINES
    if header == "set":
        lines += "\t\theader_up X-Aegis-Client-Ip {client_ip}\n"
    elif header == "extra":
        lines += "\t\theader_up X-Aegis-Client-Ip {client_ip}\n"
        lines += "\t\theader_up +X-Aegis-Client-Ip 192.0.2.1\n"
    elif header == "delete":
        lines += "\t\theader_up -X-Aegis-Client-Ip\n"
    elif header in ("cased-forged-last", "cased-forged-first"):
        # F-073: a second, differently cased assignment carrying the client's own header
        good = "\t\theader_up X-Aegis-Client-Ip {client_ip}\n"
        forged = "\t\theader_up x-aegis-client-ip {http.request.header.X-Aegis-Client-Ip}\n"
        lines += good + forged if header == "cased-forged-last" else forged + good
    return (
        f"{globals_}{HOST}:443 {{\n\ttls internal\n\treverse_proxy {upstream} {{\n{lines}\t}}\n}}\n"
    )


class Fixture:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.run_id = secrets.token_hex(3)
        self.work = Path(tempfile.mkdtemp(prefix="aegis-peer-"))
        self.results: list[tuple[str, bool, str]] = []
        self.projects: list[str] = []
        self.extra: list[str] = []  # containers and networks outside compose
        self.secret = secrets.token_urlsafe(48)
        self.db_password = secrets.token_urlsafe(24)
        self.backend = Path(args.backend).resolve() if args.backend else BACKEND
        self.legacy = args.legacy

    def want(self, new: bool, old: bool) -> bool:
        """The expectation for this code: ``new`` (PO-021) or, with ``--legacy``, the outcome
        the code before PO-021 is expected to show (the "before" control)."""
        return old if self.legacy else new

    # --- helpers ----------------------------------------------------------------------------
    def case(self, name: str, ok: bool, detail: str) -> None:
        if self.legacy:
            name = f"before PO-021, {name}"
        self.results.append((name, ok, detail))
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}", flush=True)

    def docker(
        self, *args: str, check: bool = False, timeout: int = 180
    ) -> subprocess.CompletedProcess[str]:
        return run("docker", *args, check=check, timeout=timeout)

    def compose(
        self, project: str, *args: str, check: bool = False, timeout: int = 300
    ) -> subprocess.CompletedProcess[str]:
        return self.docker(
            "compose",
            "-p",
            project,
            "-f",
            str(self.work / f"{project}.json"),
            *args,
            check=check,
            timeout=timeout,
        )

    def taken_networks(self) -> list[str]:
        ids = self.docker("network", "ls", "-q").stdout.split()
        subnets: list[str] = []
        if ids:
            out = self.docker(
                "network", "inspect", *ids, "--format", "{{range .IPAM.Config}}{{.Subnet}} {{end}}"
            )
            subnets = out.stdout.split()
        return subnets

    def free_subnets(self, n: int) -> tuple[list[str], list[str]]:
        """``n`` free IPv4 /24 (and IPv6 /64) subnets in 172.29.0.0/16 / fd00:ae9e::/32."""
        taken = self.taken_networks()
        v4: list[str] = []
        v6: list[str] = []
        for i in range(int(self.run_id[:2], 16), int(self.run_id[:2], 16) + 256):
            third = i % 256
            candidate = f"172.29.{third}.0/24"
            try:
                edge.plan([candidate], taken)
            except edge.EdgeError:
                continue
            v4.append(candidate)
            # canonical text (F-073 follow-up): a run id such as "..071b.." must not leave a
            # zero-padded hextet, or the expected address differs from the recorded one
            v6.append(str(ipaddress.ip_network(f"fd00:ae9e:{self.run_id[2:6]}:{third:x}::/64")))
            taken.append(candidate)
            if len(v4) == n:
                return v4, v6
        raise SystemExit("no free 172.29.x.0/24 subnet")

    # --- compose model --------------------------------------------------------------------
    def model(
        self,
        project: str,
        mode: str,
        plan: Any,
        front: dict[str, str],
        app_image: str,
        *,
        peers: bool = True,
        header: str = "set",
    ) -> dict[str, Any]:
        ipv6 = self.args.ipv6
        relay = None
        if mode == "relay":
            relay = f"{front['nginx4']}/32"
        (self.work / f"{project}.Caddyfile").write_text(caddyfile(relay=relay, header=header))
        (self.work / f"{project}.Caddyfile").chmod(0o644)
        env = {
            "DJANGO_SETTINGS_MODULE": "apidev.identity_settings",
            "PYTHONPATH": "/src/src:/src",
            "PYTHONDONTWRITEBYTECODE": "1",
            "AEGIS_TEST_PG_DSN": f"host=db dbname=aegis user=postgres password={self.db_password}",
            "AEGIS_SECRET_KEY": self.secret,
            "AEGIS_ALLOWED_HOSTS": HOST,
            "AEGIS_PROXY_MODE": mode,
            "AEGIS_CLIENT_ADDRESS": "peer" if mode == "integrated" else "relay-trusted",
        }
        if relay is not None:
            env["AEGIS_RELAY_TRUSTED_CIDRS"] = relay
        if peers:
            env.update(plan.env())
        bind = "[::]:8000" if ipv6 else "0.0.0.0:8000"
        edge_net: dict[str, Any] = {"internal": True, "ipam": {"config": plan.ipam()}}
        front_net: dict[str, Any] = {
            "internal": True,
            "ipam": {"config": [{"subnet": front["subnet4"]}]},
        }
        if ipv6:
            edge_net["enable_ipv6"] = True
            front_net["enable_ipv6"] = True
            front_net["ipam"]["config"].append({"subnet": front["subnet6"]})
        caddy_front: dict[str, Any] = {"ipv4_address": front["caddy4"]}
        if ipv6:
            caddy_front["ipv6_address"] = front["caddy6"]
        services: dict[str, Any] = {
            "db": {
                "image": self.args.db,
                "environment": {"POSTGRES_PASSWORD": self.db_password, "POSTGRES_DB": "aegis"},
                "networks": ["data"],
                "healthcheck": {
                    "test": ["CMD", "pg_isready", "-U", "postgres", "-d", "aegis"],
                    "interval": "2s",
                    "retries": 30,
                },
            },
            "app": {
                "image": app_image,
                "user": UID,
                "read_only": True,
                "tmpfs": ["/tmp"],  # noqa: S108 - the container's own tmpfs
                "cap_drop": ["ALL"],
                "security_opt": ["no-new-privileges:true"],
                "volumes": [f"{self.backend}:/src:ro"],
                "working_dir": "/src",
                "environment": env,
                "command": [
                    "/opt/venv/bin/python",
                    "-m",
                    "gunicorn",
                    "apidev.identity_wsgi:application",
                    "--bind",
                    bind,
                    "--workers",
                    "1",
                    "--no-control-socket",
                ],
                "networks": ["edge", "data"],
                "depends_on": {"db": {"condition": "service_healthy"}},
                "healthcheck": {
                    # As the product bundle: readiness from loopback with the site name.
                    "test": [
                        "CMD",
                        "/opt/venv/bin/python",
                        "-c",
                        HEALTH,
                    ],
                    "interval": "3s",
                    "retries": 40,
                },
            },
            "caddy": {
                "image": self.args.caddy,
                "volumes": [
                    f"{self.work / (project + '.Caddyfile')}:/etc/caddy/Caddyfile:ro",
                    "caddydata:/data",
                ],
                "networks": {"edge": plan.addresses(), "front": caddy_front},
                "depends_on": {"app": {"condition": "service_started"}},
            },
        }
        if mode == "relay":
            listen6 = "\t\tlisten [::]:80;\n" if ipv6 else ""
            nginx_conf = (
                f"events {{}}\nhttp {{\n\tserver {{\n\t\tlisten 80;\n{listen6}"
                "\t\tlocation / {\n"
                f"\t\t\tproxy_pass https://{front['caddy4']}:443;\n"
                f"\t\t\tproxy_ssl_server_name on;\n\t\t\tproxy_ssl_name {HOST};\n"
                f"\t\t\tproxy_set_header Host {HOST};\n"
                "\t\t\tproxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
                "\t\t}\n\t}\n}\n"
            )
            (self.work / f"{project}.nginx.conf").write_text(nginx_conf)
            (self.work / f"{project}.nginx.conf").chmod(0o644)
            nginx_front: dict[str, Any] = {"ipv4_address": front["nginx4"]}
            if self.args.ipv6:
                nginx_front["ipv6_address"] = front["nginx6"]
            services["operator"] = {
                "image": self.args.client,
                "volumes": [f"{self.work / (project + '.nginx.conf')}:/etc/nginx/nginx.conf:ro"],
                "networks": {"front": nginx_front},
            }
        return {
            "name": project,
            "services": services,
            "networks": {"edge": edge_net, "front": front_net, "data": {"internal": True}},
            "volumes": {"caddydata": {}},
        }

    def write(self, project: str, model: dict[str, Any]) -> None:
        (self.work / f"{project}.json").write_text(json.dumps(model, indent=1))

    def up(self, project: str) -> subprocess.CompletedProcess[str]:
        if project not in self.projects:
            self.projects.append(project)
        return self.compose(project, "up", "-d", "--wait", "--wait-timeout", "180", timeout=400)

    def migrate(self, project: str) -> bool:
        self.compose(project, "up", "-d", "--wait", "db", timeout=200)
        out = self.compose(
            project,
            "run",
            "--rm",
            "--no-deps",
            "app",
            "/opt/venv/bin/python",
            "-m",
            "django",
            "migrate",
            "--no-input",
            "-v",
            "0",
            timeout=300,
        )
        if out.returncode == 0:
            out = self.compose(
                project,
                "run",
                "--rm",
                "--no-deps",
                "app",
                "/opt/venv/bin/python",
                "-c",
                SEED,
                json.dumps(SEED_SQL),
                timeout=300,
            )
        if out.returncode != 0:
            print(out.stdout[-2000:], out.stderr[-2000:])
        return out.returncode == 0

    def caddy_root(self, project: str) -> Path:
        dest = self.work / f"{project}.root.pem"
        for _ in range(60):
            out = self.compose(
                project, "exec", "-T", "caddy", "cat", "/data/caddy/pki/authorities/local/root.crt"
            )
            if out.returncode == 0 and "BEGIN CERTIFICATE" in out.stdout:
                dest.write_text(out.stdout)
                dest.chmod(0o644)
                return dest
            time.sleep(1)
        raise SystemExit("Caddy's local root certificate did not appear")

    def client(
        self,
        project: str,
        ip: str,
        url_host: str,
        *,
        scheme: str = "https",
        port: int = 443,
        forged: bool = True,
        ip6: bool = False,
        root_of: str | None = None,
        network: str = "front",
        extra: tuple[str, ...] = (),
    ) -> tuple[str, str]:
        """CSRF, then a failed ``createSession`` (no account exists): (status, body)."""
        root = f"/certs/{root_of or project}.root.pem"
        jar, out = "/tmp/j", "/tmp/o"  # noqa: S108 - inside the short-lived client container
        target = f"[{url_host}]" if ":" in url_host else url_host
        resolve = ["--connect-to", f"{HOST}:{port}:{target}:{port}"]
        forged_h = (
            ["-H", "X-Aegis-Client-Ip: 192.0.2.66", "-H", "X-Forwarded-For: 192.0.2.67"]
            if forged
            else []
        )
        base = f"{scheme}://{HOST}:{port}"
        common = [
            "curl",
            "-sS",
            "--max-time",
            "10",
            "--cacert",
            root,
            *resolve,
            *forged_h,
            *extra,
            "-c",
            jar,
            "-b",
            jar,
        ]
        first = shlex.join([*common, f"{base}/api/v1/auth/csrf", "-o", "/dev/null", "-D", "/tmp/h"])  # noqa: S108
        body = json.dumps({"username": "nobody", "password": WRONG})
        second = shlex.join(
            [
                *common,
                "-o",
                out,
                "-w",
                "%{http_code}",
                "-H",
                "Content-Type: application/json",
                "-H",
                f"Origin: https://{HOST}",
                "-H",
                f"Referer: https://{HOST}/",
                "-X",
                "POST",
                "--data",
                body,
                f"{base}/api/v1/session",
            ]
        )
        # The CSRF cookie is read from the response headers and sent explicitly: curl keeps no
        # Secure cookie on the relay's plain HTTP hop.
        token = "TOKEN="  # noqa: S105 - a shell variable assignment, no secret
        token += "$(sed -n 's/^[Ss]et-[Cc]ookie: csrftoken=\\([^;]*\\).*/\\1/p' /tmp/h)"
        csrf = '-H "X-CSRFToken: $TOKEN" -H "Cookie: csrftoken=$TOKEN" -X POST'
        script = f"{first} && {token} && {second.replace('-X POST', csrf, 1)}; echo; cat {out}"
        net = f"{project}_{network}"
        addr = ["--ip6", ip] if ip6 else ["--ip", ip] if ip else []
        done = self.docker(
            "run",
            "--rm",
            "--network",
            net,
            *addr,
            "-v",
            f"{self.work}:/certs:ro",
            "--entrypoint",
            "sh",
            self.args.client,
            "-c",
            script,
            timeout=60,
        )
        lines = (done.stdout or "").strip().splitlines()
        status = lines[0] if lines else f"curl-exit-{done.returncode}"
        return status, "\n".join(lines[1:])[:300] or (done.stderr or "")[:200]

    def direct(self, project: str) -> tuple[str, str]:
        """A container on the edge network calling the app directly (plain HTTP, as Caddy does)
        with a forged header and Caddy's other request headers."""
        return self.client(
            project,
            "",
            "app",
            scheme="http",
            port=8000,
            network="edge",
            extra=("-H", f"Host: {HOST}", "-H", "X-Forwarded-Proto: https"),
        )

    def events(self, project: str) -> list[str]:
        out = self.compose(
            project,
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "postgres",
            "-d",
            "aegis",
            "-Atc",
            "select coalesce(host(client_address), '-') from identity_securityevent order by id",
        )
        return out.stdout.split()

    def readiness(self, project: str, front: dict[str, str]) -> dict[str, Any]:
        script = shlex.join(
            [
                "curl",
                "-sS",
                "--max-time",
                "10",
                "--cacert",
                f"/certs/{project}.root.pem",
                "--resolve",
                f"{HOST}:443:{front['caddy4']}",
                f"https://{HOST}/readyz",
            ]
        )
        done = self.docker(
            "run",
            "--rm",
            "--network",
            f"{project}_front",
            "-v",
            f"{self.work}:/certs:ro",
            "--entrypoint",
            "sh",
            self.args.client,
            "-c",
            script,
            timeout=60,
        )
        try:
            body: dict[str, Any] = json.loads(done.stdout)
        except ValueError:
            return {"error": (done.stdout + done.stderr)[:200]}
        return body

    def internal_readiness(self, project: str) -> dict[str, Any]:
        """Readiness as the container health check sees it (loopback inside the app)."""
        script = (
            "import sys,urllib.request as u; sys.stdout.write(u.urlopen(u.Request("
            f"'http://127.0.0.1:8000/readyz', headers={{'Host': '{HOST}'}}), timeout=5)"
            ".read().decode())"
        )
        done = self.docker(
            "exec",
            f"{project}-app-1",
            "/opt/venv/bin/python",
            "-I",
            "-c",
            script,
            check=False,
            timeout=60,
        )
        try:
            body: dict[str, Any] = json.loads(done.stdout)
        except ValueError:
            return {"error": (done.stdout + done.stderr)[:200]}
        return body

    def caddy_ip(self, project: str) -> str:
        out = self.docker(
            "inspect",
            f"{project}-caddy-1",
            "--format",
            f'{{{{(index .NetworkSettings.Networks "{project}_edge").IPAddress}}}} '
            f'{{{{(index .NetworkSettings.Networks "{project}_edge").GlobalIPv6Address}}}}',
        )
        return " ".join(a for a in out.stdout.split() if self._is_ip(a))

    @staticmethod
    def _is_ip(text: str) -> bool:
        try:
            ipaddress.ip_address(text)
        except ValueError:
            return False
        return True

    def health(self, project: str) -> str:
        return self.docker(
            "inspect", f"{project}-app-1", "--format", "{{.State.Health.Status}}"
        ).stdout.strip()

    # --- guard ----------------------------------------------------------------------------
    def adapt(self, text: str, name: str) -> dict[str, Any]:
        path = self.work / f"guard-{name}.Caddyfile"
        path.write_text(text)
        path.chmod(0o644)
        out = self.docker(
            "run",
            "--rm",
            "--network",
            "none",
            "-v",
            f"{path}:/etc/caddy/Caddyfile:ro",
            self.args.caddy,
            "caddy",
            "adapt",
            "--config",
            "/etc/caddy/Caddyfile",
            "--adapter",
            "caddyfile",
        )
        if out.returncode != 0:
            raise SystemExit(f"caddy adapt failed for {name}: {out.stderr[-500:]}")
        config: dict[str, Any] = json.loads(out.stdout)
        return config

    def guard_cases(self) -> None:
        print("== G: effective configuration guard (caddy adapt in the pinned Caddy)")
        relay = "172.29.250.10/32"
        cases = [
            ("G1 integrated, rendered", caddyfile(), "integrated", [], True),
            (
                "G2 relay, rendered (strict, validated range)",
                caddyfile(relay=relay),
                "relay",
                [relay],
                True,
            ),
            (
                "G3 integrated without the overwrite (N2)",
                caddyfile(header="none"),
                "integrated",
                [],
                False,
            ),
            (
                "G4 extra +X-Aegis-Client-Ip directive",
                caddyfile(header="extra"),
                "integrated",
                [],
                False,
            ),
            ("G5 deleting the header instead", caddyfile(header="delete"), "integrated", [], False),
            ("G6 another upstream", caddyfile(upstream="other:8000"), "integrated", [], False),
            (
                "G7 relay without trusted_proxies_strict",
                caddyfile(relay=relay).replace("\t\ttrusted_proxies_strict\n", ""),
                "relay",
                [relay],
                False,
            ),
            (
                "G8 relay with a wider range than validated",
                caddyfile(relay="172.29.250.0/24"),
                "relay",
                [relay],
                False,
            ),
            (
                "G9 integrated configuration that trusts a proxy",
                caddyfile(relay=relay),
                "integrated",
                [],
                False,
            ),
            (
                "G10 relay without the overwrite",
                caddyfile(relay=relay, header="none"),
                "relay",
                [relay],
                False,
            ),
            (
                "G11 two differently cased assignments, forged value last (F-073)",
                caddyfile(header="cased-forged-last"),
                "integrated",
                [],
                False,
            ),
            (
                # The Caddyfile adapter merges header_up names case-insensitively (last wins),
                # so this adapts to one assignment of {client_ip}: accepted, and correct.
                "G12 two differently cased assignments, forged value first, adapted to one (F-073)",
                caddyfile(header="cased-forged-first"),
                "integrated",
                [],
                True,
            ),
        ]
        for i, (name, text, mode, ranges, want) in enumerate(cases):
            problems = edge.check_adapted(
                self.adapt(text, str(i)), mode=mode, upstreams=["app:8000"], relay_ranges=ranges
            )
            self.case(
                name, (not problems) is want, f"accepted={not problems} problems={problems[:2]}"
            )
        # F-073: a JSON configuration (no adapter) can carry two spellings of the header; Caddy
        # accepts it and applies them in Go map order. Refused in both orders.
        base = self.adapt(caddyfile(), "json-base")
        for label, forged_last in (("G13", True), ("G14", False)):
            config = copy.deepcopy(base)
            for _, node in edge._walk(config, ""):
                if node.get("handler") == "reverse_proxy":
                    request = node["headers"]["request"]
                    good = {"X-Aegis-Client-Ip": ["{http.vars.client_ip}"]}
                    forged = {"x-aegis-client-ip": ["{http.request.header.X-Aegis-Client-Ip}"]}
                    others = {
                        k: v for k, v in request["set"].items() if k.lower() != edge.CLIENT_HEADER
                    }
                    request["set"] = {
                        **others,
                        **(good | forged if forged_last else forged | good),
                    }
            valid = self.caddy_validate_json(config, label)
            problems = edge.check_adapted(config, mode="integrated", upstreams=["app:8000"])
            order = "forged value last" if forged_last else "forged value first"
            self.case(
                f"{label} JSON with two spellings of the header, {order}: Caddy accepts it, the "
                "guard refuses it (F-073)",
                valid and bool(problems),
                f"caddy validate ok={valid} problems={problems[:1]}",
            )

    def caddy_validate_json(self, config: dict[str, Any], name: str) -> bool:
        path = self.work / f"guard-{name}.json"
        path.write_text(json.dumps(config))
        path.chmod(0o644)
        out = self.docker(
            "run",
            "--rm",
            "--network",
            "none",
            "-v",
            f"{path}:/etc/caddy/config.json:ro",
            self.args.caddy,
            "caddy",
            "validate",
            "--config",
            "/etc/caddy/config.json",
        )
        return out.returncode == 0

    # --- scenarios ------------------------------------------------------------------------
    def fronts(self, v4: str, v6: str) -> dict[str, str]:
        net4, net6 = ipaddress.ip_network(v4), ipaddress.ip_network(v6)

        def host(net: Any, n: int) -> str:
            return str(net.network_address + n)  # canonical text for both families

        return {
            "subnet4": str(net4),
            "subnet6": str(net6),
            "caddy4": host(net4, 10),
            "caddy6": host(net6, 0x10),
            "nginx4": host(net4, 11),
            "nginx6": host(net6, 0x11),
            "client4": host(net4, 40),
            "client6": host(net6, 0x40),
        }

    def scenario(self, mode: str, edge_subnets: list[str], front: dict[str, str]) -> None:
        project = f"aegispeer{self.run_id}{mode[0]}"
        plan = edge.plan(edge_subnets, self.taken_networks())
        print(f"== {mode} mode: edge {plan.ipam()} peers {plan.env()['AEGIS_PROXY_PEERS']}")
        self.write(project, self.model(project, mode, plan, front, self.args.app_image))
        if not self.migrate(project):
            self.case(f"{mode}: migrate", False, "migration failed")
            return
        up = self.up(project)
        self.case(
            f"H1 {mode}: services up and the app healthy (loopback readiness)",
            up.returncode == 0 and self.health(project) == "healthy",
            f"rc={up.returncode} health={self.health(project)} "
            f"{up.stderr[-300:] if up.returncode else ''}",
        )
        self.caddy_root(project)
        addr = self.caddy_ip(project)
        want = (
            " ".join(plan.addresses().values())
            if self.args.ipv6
            else plan.addresses()["ipv4_address"]
        )
        self.case(
            f"P1 {mode}: Caddy holds the planned peer address",
            addr.split() == want.split(),
            f"edge address={addr!r} planned={want!r}",
        )
        target = front["nginx4"] if mode == "relay" else front["caddy4"]
        scheme, port = ("http", 80) if mode == "relay" else ("https", 443)
        status, body = self.client(project, front["client4"], target, scheme=scheme, port=port)
        events = self.events(project)
        self.case(
            f"N1 {mode}: IPv4 request through Caddy, forged header overwritten",
            status == "401" and events[-1:] == [front["client4"]],
            f"status={status} event address={events[-1:]} want={front['client4']}",
        )
        if self.args.ipv6:
            status, body = self.client(
                project,
                front["client6"],
                front["caddy6"] if mode == "integrated" else front["nginx6"],
                scheme=scheme,
                port=port,
                ip6=True,
            )
            events = self.events(project)
            want6 = front["client6"]
            self.case(
                f"N2 {mode}: IPv6 client through Caddy",
                status == "401" and events[-1:] == [want6],
                f"status={status} event address={events[-1:]} want={want6}",
            )
        before = len(self.events(project))
        status, body = self.direct(project)
        after = self.events(project)
        self.case(
            f"W1 {mode}: direct call from the edge network with a forged header",
            self.want(
                status == "503" and "identity-unavailable" in body and len(after) == before,
                status in ("400", "401") and after[-1:] == ["192.0.2.66"],
            ),
            f"status={status} body={body[:80]!r} events {before}->{len(after)}",
        )
        # A correctly configured second Caddy at another edge address
        rogue = f"{project}-rogue"
        self.extra.append(rogue)
        self.docker(
            "run",
            "-d",
            "--name",
            rogue,
            "--network",
            f"{project}_edge",
            "-v",
            f"{self.work / (project + '.Caddyfile')}:/etc/caddy/Caddyfile:ro",
            self.args.caddy,
        )
        self.docker("network", "connect", f"{project}_front", rogue)
        for _ in range(60):
            if (
                self.docker(
                    "exec", rogue, "test", "-s", "/data/caddy/pki/authorities/local/root.crt"
                ).returncode
                == 0
            ):
                break
            time.sleep(1)
        rogue_ip = self.docker(
            "inspect",
            rogue,
            "--format",
            f'{{{{(index .NetworkSettings.Networks "{project}_front").IPAddress}}}}',
        ).stdout.strip()
        rogue_root = self.docker(
            "exec", rogue, "cat", "/data/caddy/pki/authorities/local/root.crt"
        ).stdout
        (self.work / f"{rogue}.root.pem").write_text(rogue_root)
        (self.work / f"{rogue}.root.pem").chmod(0o644)
        if mode == "integrated":
            status, body = self.client(project, front["client4"], rogue_ip, root_of=rogue)
            after2 = self.events(project)
            self.case(
                f"W2 {mode}: genuine Caddy configuration at another edge address",
                self.want(
                    status == "503" and len(after2) == len(after),
                    status == "401" and len(after2) == len(after) + 1,
                ),
                f"status={status} events {len(after)}->{len(after2)}",
            )
        ready = self.readiness(project, front).get("identity", {})
        self.case(
            f"H2 {mode}: readiness through Caddy says a peer is configured, without addresses "
            "or counter",
            self.want(
                ready.get("state") == "available"
                and ready.get("proxy_peer") == "configured"
                and "proxy_peers" not in ready
                and "unexpected_peer_requests" not in ready,
                ready.get("state") == "available" and "proxy_peers" not in ready,
            ),
            f"identity={ready}",
        )
        inner = self.internal_readiness(project).get("identity", {})
        self.case(
            f"H3 {mode}: loopback readiness in the app container reports the peers and counts "
            "unexpected peers",
            self.want(
                inner.get("state") == "available"
                and inner.get("proxy_peers") == plan.env()["AEGIS_PROXY_PEERS"].split()
                and inner.get("unexpected_peer_requests", 0) >= 1,
                inner.get("state") == "available" and "proxy_peers" not in inner,
            ),
            f"identity={inner}",
        )
        # Docker refuses a second container on the peer address
        taken = self.docker(
            "run",
            "--rm",
            "--network",
            f"{project}_edge",
            "--ip",
            plan.addresses()["ipv4_address"],
            "--entrypoint",
            "true",
            self.args.client,
        )
        self.case(
            f"P2 {mode}: Docker refuses another container on the peer address",
            taken.returncode != 0,
            f"rc={taken.returncode} {taken.stderr.strip()[-120:]}",
        )
        dyn = self.docker(
            "run",
            "--rm",
            "--network",
            f"{project}_edge",
            "--entrypoint",
            "sh",
            self.args.client,
            "-c",
            "ip -4 -o addr show eth0 | awk '{print $4}'",
        )
        dyn_ip = dyn.stdout.strip().split("/")[0]
        in_range = bool(dyn_ip) and ipaddress.ip_address(dyn_ip) in plan.families[0].ip_range
        self.case(
            f"P3 {mode}: dynamic edge addresses come from the upper half only",
            in_range,
            f"dynamic={dyn_ip} ip_range={plan.families[0].ip_range}",
        )
        if mode == "integrated" and not self.legacy:
            self.restart_and_upgrade(project, plan, front)
        self.docker("rm", "-f", rogue)

    def restart_and_upgrade(self, project: str, plan: Any, front: dict[str, str]) -> None:
        print("== restart and upgrade (integrated)")
        self.compose(project, "restart", "caddy", "app", timeout=200)
        self.compose(project, "up", "-d", "--wait", "--wait-timeout", "180", timeout=300)
        addr = self.caddy_ip(project)
        status, _ = self.client(project, front["client4"], front["caddy4"])
        events = self.events(project)
        self.case(
            "R1 after restart: same peer address, request verified",
            addr.split()[0] == plan.addresses()["ipv4_address"]
            and status == "401"
            and events[-1:] == [front["client4"]],
            f"edge address={addr!r} status={status} event={events[-1:]}",
        )
        next_tag = f"aegis-peer-next:{self.run_id}"
        self.docker("tag", self.args.app_image, next_tag)
        self.extra.append(f"image:{next_tag}")
        again = edge.plan([str(f.subnet) for f in plan.families], [])
        self.case(
            "R2 re-planning the same subnets gives the same allocation",
            again == plan,
            f"env={again.env()}",
        )
        self.write(project, self.model(project, "integrated", again, front, next_tag))
        up = self.compose(
            project,
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "180",
            "--force-recreate",
            "app",
            "caddy",
            timeout=300,
        )
        addr = self.caddy_ip(project)
        image = self.docker(
            "inspect", f"{project}-app-1", "--format", "{{.Config.Image}}"
        ).stdout.strip()
        status, _ = self.client(project, front["client4"], front["caddy4"])
        events = self.events(project)
        self.case(
            "R3 after recreating app (new image tag) and Caddy: same peer, healthy, verified",
            up.returncode == 0
            and image == next_tag
            and addr.split()[0] == plan.addresses()["ipv4_address"]
            and self.health(project) == "healthy"
            and status == "401"
            and events[-1:] == [front["client4"]],
            f"image={image} edge address={addr!r} health={self.health(project)} "
            f"status={status} event={events[-1:]}",
        )

    def m_subnet(self, v4: list[str]) -> str:
        """The M cases' edge subnet: 172.29.250.0/24 when free (F-101 regression: the former
        fixed "outside" address 172.29.250.2 is the planned peer there), else ``v4[4]``."""
        forced = "172.29.250.0/24"
        try:
            edge.plan([forced], [*self.taken_networks(), *(n for n in v4 if n != v4[4])])
        except edge.EdgeError:
            print(f"M subnet: {forced} in use here, using {v4[4]}")
            return v4[4]
        print(f"M subnet: {forced} (forces the F-101 collision case)")
        return forced

    def missing_and_wrong_config(self, edge_subnets: list[str], front: dict[str, str]) -> None:
        print("== M: missing peer configuration and peers other than the planned address")
        project = f"aegispeer{self.run_id}m"
        plan = edge.plan(edge_subnets, self.taken_networks())
        self.write(
            project,
            self.model(project, "integrated", plan, front, self.args.app_image, peers=False),
        )
        if not self.migrate(project):
            self.case("M migrate", False, "migration failed")
            return
        up = self.up(project)
        self.caddy_root(project)
        status, _ = self.client(project, front["client4"], front["caddy4"])
        ready = self.readiness(project, front).get("identity", {})
        self.case(
            "M1 peers unset: identity unavailable (503), readiness says why, app healthy",
            self.want(
                status == "503"
                and ready.get("reason") == "proxy peer not configured"
                and ready.get("proxy_peer") == "not configured",
                status == "401" and ready.get("state") == "available",
            )
            and self.health(project) == "healthy",
            f"rc={up.returncode} status={status} identity={ready} health={self.health(project)}",
        )
        v4 = plan.families[0]
        others = [str(f.peer) for f in plan.families[1:]]
        wrong = [
            ("M2 peer outside the edge subnet", outside_peer(plan)),
            # F-073: inside the subnet but not the planned Caddy address
            ("M3 peer is the edge gateway", str(v4.gateway)),
            ("M4 peer from Docker's dynamic pool", str(v4.ip_range.network_address + 2)),
        ]
        for label, peer in wrong:
            bad = self.model(project, "integrated", plan, front, self.args.app_image)
            bad["services"]["app"]["environment"]["AEGIS_PROXY_PEERS"] = " ".join([peer, *others])
            self.write(project, bad)
            self.compose(project, "up", "-d", "--force-recreate", "--no-deps", "app", timeout=200)
            # Wait for the refusal (poll, 90 s limit) rather than a fixed pause. The DEV-099
            # failure in job 160370000919 was not timing: the fixed "outside" address was the
            # planned peer of that run's subnet (F-101); M2 now derives it from the plan.
            deadline = time.monotonic() + 90
            while True:
                time.sleep(2)
                state = self.docker(
                    "inspect",
                    f"{project}-app-1",
                    "--format",
                    "{{.State.Status}} {{.State.ExitCode}} {{.RestartCount}}",
                ).stdout.strip()
                if not state.startswith("running") or time.monotonic() > deadline:
                    break
            logs = (
                self.compose(project, "logs", "app").stdout
                + self.compose(project, "logs", "app").stderr
            )
            mentioned = "AEGIS_PROXY_PEERS" in logs
            refused = mentioned and not state.startswith("running")
            self.case(
                f"{label}: start-up refused",
                self.want(refused, state.startswith("running")),
                f"peer={peer} state={state} log names AEGIS_PROXY_PEERS={mentioned}",
            )

    def hazard(self, edge_subnets: list[str], front: dict[str, str]) -> None:
        print("== X: control (hazard): genuine Caddy at the peer address without the overwrite")
        project = f"aegispeer{self.run_id}x"
        plan = edge.plan(edge_subnets, self.taken_networks())
        self.write(
            project,
            self.model(project, "integrated", plan, front, self.args.app_image, header="none"),
        )
        if not self.migrate(project):
            self.case("X migrate", False, "migration failed")
            return
        self.up(project)
        self.caddy_root(project)
        status, _ = self.client(project, front["client4"], front["caddy4"])
        events = self.events(project)
        forged_through = status == "401" and events[-1:] == ["192.0.2.66"]
        self.case(
            "X1 control: without the overwrite the forged value reaches the app "
            "(the peer check cannot see it)",
            forged_through,
            f"status={status} event address={events[-1:]}",
        )
        self.case(
            "X2 the live forged-header probe detects it (recorded != the probe's address)",
            events[-1:] != [front["client4"]],
            f"recorded={events[-1:]} probe={front['client4']}",
        )

    def collision(self) -> None:
        print("== P: allocation collision refusal")
        decoy = f"aegispeer{self.run_id}-decoy"
        v4, _ = self.free_subnets(1)
        made = self.docker("network", "create", "--internal", "--subnet", v4[0], decoy)
        self.extra.append(f"net:{decoy}")
        try:
            edge.plan([v4[0]], self.taken_networks())
            refused, why = False, "accepted"
        except edge.EdgeError as exc:
            refused, why = True, str(exc)
        self.case(
            "P4 a subnet in use by another Docker network is refused",
            made.returncode == 0 and refused,
            why,
        )
        overlap = v4[0].replace(".0/24", ".128/25")
        try:
            edge.plan([v4[0].rsplit(".", 2)[0] + ".0.0/16"], [overlap])
            refused = False
        except edge.EdgeError:
            refused = True
        self.case(
            "P5 an enclosing subnet that overlaps a network in use is refused",
            refused,
            f"in use={overlap}",
        )

    def cleanup(self) -> None:
        if self.args.keep:
            print(f"kept: {self.work} projects={self.projects}")
            return
        for item in self.extra:
            if item.startswith("net:"):
                continue
            if item.startswith("image:"):
                self.docker("image", "rm", item[6:])
            else:
                self.docker("rm", "-f", item)
        for project in self.projects:
            self.compose(project, "down", "-v", "--remove-orphans", timeout=200)
        for item in self.extra:
            if item.startswith("net:"):
                self.docker("network", "rm", item[4:])
        run("rm", "-rf", str(self.work), check=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-image", required=True)
    parser.add_argument("--caddy", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument(
        "--client", required=True, help="image with curl and nginx (operator proxy)"
    )
    parser.add_argument("--ipv6", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--backend", help="backend/ tree to mount (default: this checkout)")
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="expect the outcomes of the code before PO-021 (--backend of that revision); "
        "live probes only",
    )
    args = parser.parse_args()
    fixture = Fixture(args)
    try:
        if not args.legacy:
            fixture.guard_cases()
            fixture.collision()  # its decoy network stays until the end
        v4, v6 = fixture.free_subnets(8)
        fixture.scenario(
            "integrated", [v4[0], v6[0]] if args.ipv6 else [v4[0]], fixture.fronts(v4[1], v6[1])
        )
        if not args.legacy:
            fixture.scenario(
                "relay", [v4[2], v6[2]] if args.ipv6 else [v4[2]], fixture.fronts(v4[3], v6[3])
            )
        fixture.missing_and_wrong_config([fixture.m_subnet(v4)], fixture.fronts(v4[5], v6[5]))
        if not args.legacy:
            fixture.hazard([v4[6]], fixture.fronts(v4[7], v6[7]))
        caddy = fixture.docker(
            "run", "--rm", "--network", "none", args.caddy, "caddy", "version"
        ).stdout.strip()
        inspect = ("image", "inspect", args.app_image, "--format", "{{.Id}}")
        app_id = fixture.docker(*inspect).stdout.strip()
        print(f"caddy: {caddy}  app image: {app_id}  ipv6={args.ipv6}")
    finally:
        fixture.cleanup()
    failed = [name for name, ok, _ in fixture.results if not ok]
    total = len(fixture.results)
    label = (
        "legacy (before PO-021) outcomes as expected"
        if args.legacy
        else "PO-021 proxy peer fixture"
    )
    print(f"{label}: {'PASS' if not failed else 'FAIL'} ({total - len(failed)}/{total})")
    return 0 if not failed and total else 1


if __name__ == "__main__":
    sys.exit(main())
