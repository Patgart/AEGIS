# SPDX-License-Identifier: AGPL-3.0-only
"""Local fixtures for the outbound tests: a private CA, HTTPS and CONNECT servers.

Everything listens on 127.0.0.2 with ephemeral ports. Synthetic data only; no public
destination is contacted. The CA and certificates are generated per test session.
"""

from __future__ import annotations

import base64
import datetime as dt
import ipaddress
import select
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

FIXTURE_IP = "127.0.0.2"
SERVER_NAME = "svc.test"
CANARY = "CANARY-7f3a-do-not-log"


_KEY_USAGE_CA = x509.KeyUsage(
    digital_signature=False,
    content_commitment=False,
    key_encipherment=False,
    data_encipherment=False,
    key_agreement=False,
    key_cert_sign=True,
    crl_sign=True,
    encipher_only=False,
    decipher_only=False,
)
_KEY_USAGE_LEAF = x509.KeyUsage(
    digital_signature=True,
    content_commitment=False,
    key_encipherment=False,
    data_encipherment=False,
    key_agreement=True,
    key_cert_sign=False,
    crl_sign=False,
    encipher_only=False,
    decipher_only=False,
)
_EKU_SERVER = x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH])


def _key_and_name(common: str) -> tuple[ec.EllipticCurvePrivateKey, x509.Name]:
    return ec.generate_private_key(ec.SECP256R1()), x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, common)]
    )


def _write(path: Path, cert: x509.Certificate, key: ec.EllipticCurvePrivateKey) -> None:
    path.with_suffix(".pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    path.with_suffix(".key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )


def make_pki(directory: Path) -> tuple[Path, Path, Path]:
    """Returns (ca bundle of the private CA, server cert, server key) for SERVER_NAME."""
    now = dt.datetime.now(dt.UTC)
    ca_key, ca_name = _key_and_name("AEGIS synthetic private CA")
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_KEY_USAGE_CA, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)
        .sign(ca_key, hashes.SHA256())
    )
    srv_key, srv_name = _key_and_name(SERVER_NAME)
    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(srv_name)
        .issuer_name(ca_name)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(_KEY_USAGE_LEAF, critical=True)
        .add_extension(_EKU_SERVER, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False
        )
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName(SERVER_NAME),
                    x509.IPAddress(ipaddress.ip_address(FIXTURE_IP)),
                    x509.IPAddress(ipaddress.ip_address("::1")),
                ]
            ),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    ca_path = directory / "ca.pem"
    ca_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    cert_path = directory / "server.pem"
    cert_path.write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))
    key_path = directory / "server.key"
    key_path.write_bytes(
        srv_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    # A rogue CA with the same name, for the wrong-trust case.
    rogue_key, rogue_name = _key_and_name("AEGIS rogue CA")
    rogue = (
        x509.CertificateBuilder()
        .subject_name(rogue_name)
        .issuer_name(rogue_name)
        .public_key(rogue_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_KEY_USAGE_CA, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(rogue_key.public_key()), False)
        .sign(rogue_key, hashes.SHA256())
    )
    (directory / "rogue.pem").write_bytes(rogue.public_bytes(serialization.Encoding.PEM))
    return ca_path, cert_path, key_path


class _Handler(BaseHTTPRequestHandler):
    server: _HTTPS

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # silence test output
        return

    def _send(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.server.hits.append(self.path)

    def do_GET(self) -> None:
        path, _, query = self.path.partition("?")
        if path == "/ok":
            self._send(200, b'{"ok": true}')
        elif path == "/redirect":
            self._send(302, b"", {"Location": query})
        elif path == "/loop":
            self._send(302, b"", {"Location": "/loop"})
        elif path == "/big":
            self._send(200, b"x" * (2 << 20))
        elif path == "/silent":
            time.sleep(3)  # never answers within the read timeout
        elif path == "/conflicting-length":
            # Two different Content-Length values (F-138); the body has five bytes.
            self.send_response(200)
            self.send_header("Content-Length", "3")
            self.send_header("Content-Length", "5")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"hello")
            self.wfile.flush()
        elif path == "/nolength":
            # No Content-Length and no chunking: the body ends at the close (F-131).
            self.send_response(200)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"abc")
            self.wfile.flush()
        elif path == "/truncated":
            # Declares 100 bytes, sends 5, then closes (F-115).
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"12345")
            self.wfile.flush()
        elif path == "/trickle":
            # Sends a byte every 0.2 s, inside the 0.5 s read timeout, for four seconds.
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.send_header("Connection", "close")
            self.end_headers()
            for _ in range(20):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(0.2)
            self.server.hits.append(self.path)
        else:
            self._send(404, b"not found")


class _HTTPS(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cert: Path, key: Path, host: str = FIXTURE_IP) -> None:
        super().__init__((host, 0), _Handler)
        self.hits: list[str] = []
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        self.socket = ctx.wrap_socket(self.socket, server_side=True)

    @property
    def port(self) -> int:
        return int(self.server_address[1])


class _HTTPS6(_HTTPS):
    address_family = socket.AF_INET6


@dataclass
class Proxy:
    port: int
    seen: list[str]  # CONNECT authorities received
    auth_seen: list[str]
    required_auth: str | None  # base64 "user:pass" the proxy requires, or None


def _pipe(a: socket.socket, b: socket.socket) -> None:
    sockets = [a, b]
    while True:
        ready, _, _ = select.select(sockets, [], [], 5)
        if not ready:
            return
        for s in ready:
            data = s.recv(65536)
            if not data:
                return
            (b if s is a else a).sendall(data)


def _proxy_loop(listener: socket.socket, state: Proxy) -> None:
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        threading.Thread(target=_proxy_conn, args=(client, state), daemon=True).start()


def _proxy_conn(client: socket.socket, state: Proxy) -> None:
    try:
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = client.recv(1024)
            if not chunk:
                return
            head += chunk
        lines = head.split(b"\r\n")
        authority = lines[0].split()[1].decode()
        state.seen.append(authority)
        auth = ""
        for line in lines[1:]:
            if line.lower().startswith(b"proxy-authorization: basic "):
                auth = line.split(b" ", 2)[2].decode()
        state.auth_seen.append(auth)
        if state.required_auth is not None and auth != state.required_auth:
            client.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")
            return
        host, _, port = authority.rpartition(":")
        target = socket.create_connection((host.strip("[]"), int(port)), timeout=5)
        client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        _pipe(client, target)
        target.close()
    except OSError:
        return
    finally:
        client.close()


IPV6_LOOPBACK = "::1"


def ipv6_loopback_available() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as probe:
            probe.bind((IPV6_LOOPBACK, 0))
    except OSError:
        return False
    return True


class Fixtures:
    """Owns the running fixture servers for one test session."""

    def __init__(self, directory: Path) -> None:
        self.ca, self.cert, self.key = make_pki(directory)
        self.rogue = directory / "rogue.pem"
        self.https = _HTTPS(self.cert, self.key)
        threading.Thread(target=self.https.serve_forever, daemon=True).start()
        self.https6: _HTTPS | None = None
        if ipv6_loopback_available():
            self.https6 = _HTTPS6(self.cert, self.key, IPV6_LOOPBACK)
            threading.Thread(target=self.https6.serve_forever, daemon=True).start()
        self._listener = socket.create_server((FIXTURE_IP, 0))
        self.proxy = Proxy(
            port=self._listener.getsockname()[1],
            seen=[],
            auth_seen=[],
            required_auth=None,
        )
        threading.Thread(target=_proxy_loop, args=(self._listener, self.proxy), daemon=True).start()

    @property
    def port(self) -> int:
        return self.https.port

    def require_proxy_auth(self, user: str, password: str) -> None:
        self.proxy.required_auth = base64.b64encode(f"{user}:{password}".encode()).decode()

    def close(self) -> None:
        if self.https6 is not None:
            self.https6.shutdown()
        self.https.shutdown()
        self._listener.close()


def closed_port() -> int:
    """A port with nothing listening on FIXTURE_IP."""
    with socket.socket() as s:
        s.bind((FIXTURE_IP, 0))
        return int(s.getsockname()[1])
