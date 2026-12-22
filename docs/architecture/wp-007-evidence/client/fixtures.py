# SPDX-License-Identifier: AGPL-3.0-only
"""Local fixtures for check_outbound.py: a private CA, an HTTPS server, a CONNECT proxy, a
silent server. Everything binds to 127.0.0.2 on ephemeral ports and is synthetic.

Needs ``cryptography`` (present in the K1 development environment) to make the certificates.
"""

from __future__ import annotations

import datetime as dt
import http.server
import socket
import socketserver
import ssl
import threading
import time
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HOST = "127.0.0.2"


def make_ca(
    directory: Path, name: str
) -> tuple[Path, ec.EllipticCurvePrivateKey, x509.Certificate]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    path = directory / f"{name}.pem"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return path, key, cert


def make_leaf(
    directory: Path,
    names: list[str],
    ca_key: ec.EllipticCurvePrivateKey,
    ca_cert: x509.Certificate,
    *,
    ocsp_url: str | None = None,
    stem: str = "leaf",
) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(n) for n in names]),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()),  # type: ignore[arg-type]
            critical=False,
        )
    )
    if ocsp_url:
        builder = builder.add_extension(
            x509.AuthorityInformationAccess(
                [
                    x509.AccessDescription(
                        x509.oid.AuthorityInformationAccessOID.OCSP,
                        x509.UniformResourceIdentifier(ocsp_url),
                    )
                ]
            ),
            critical=False,
        )
    cert = builder.sign(ca_key, hashes.SHA256())
    cert_path, key_path = directory / f"{stem}.pem", directory / f"{stem}.key"
    cert_path.write_bytes(
        cert.public_bytes(serialization.Encoding.PEM)
        + ca_cert.public_bytes(serialization.Encoding.PEM)
    )
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def https_server(
    cert: Path, key: Path, routes: dict[str, tuple[int, dict[str, str], bytes]]
) -> tuple[_Server, int, list[str]]:
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            hits.append(f"{self.headers.get('Host')}{self.path}")
            status, headers, body = routes.get(
                self.path.split("?")[0], (404, {}, b"missing")
            )
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v.replace("{port}", str(port)))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return

    server = _Server((HOST, 0), Handler)
    port = server.server_address[1]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port, hits


def silent_server() -> tuple[socket.socket, int, list[int]]:
    """Accepts connections and never answers (N-8 timeout)."""
    accepted: list[int] = []
    sock = socket.socket()
    sock.bind((HOST, 0))
    sock.listen()
    held: list[socket.socket] = []

    def loop() -> None:
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            accepted.append(1)
            held.append(conn)

    threading.Thread(target=loop, daemon=True).start()
    return sock, sock.getsockname()[1], accepted


def connect_proxy(credentials: str | None) -> tuple[socket.socket, int, list[str]]:
    """A minimal CONNECT proxy that records request lines and tunnels to 127.0.0.2 only.

    It resolves names on its own (``svc.test`` -> 127.0.0.1, the wrong answer) to show that a
    client sending a name would let the proxy decide the address.
    """
    requests: list[str] = []
    sock = socket.socket()
    sock.bind((HOST, 0))
    sock.listen()
    own_dns = {"svc.test": "127.0.0.1"}

    def pipe(a: socket.socket, b: socket.socket) -> None:
        try:
            while data := a.recv(65536):
                b.sendall(data)
        except OSError:
            pass
        finally:
            for s in (a, b):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def handle(conn: socket.socket) -> None:
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = conn.recv(1024)
            if not chunk:
                conn.close()
                return
            head += chunk
        lines = head.decode("latin-1").split("\r\n")
        requests.append(lines[0])
        auth = next(
            (
                ln.split(":", 1)[1].strip()
                for ln in lines[1:]
                if ln.lower().startswith("proxy-authorization:")
            ),
            None,
        )
        if credentials is not None and auth != credentials:
            conn.sendall(
                b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n"
            )
            conn.close()
            return
        target = lines[0].split()[1]
        name, _, port = target.rpartition(":")
        name = own_dns.get(name.strip("[]"), name.strip("[]"))
        try:
            upstream = socket.create_connection((name, int(port)), timeout=2)
        except OSError:
            conn.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            conn.close()
            return
        conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        threading.Thread(target=pipe, args=(conn, upstream), daemon=True).start()
        threading.Thread(target=pipe, args=(upstream, conn), daemon=True).start()

    def loop() -> None:
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return sock, sock.getsockname()[1], requests


def slow_server(
    cert: Path, key: Path, step: float, on_sim: list[float]
) -> tuple[_Server, int, list[str]]:
    """F-067 fixture: responses that arrive slowly, each byte separately.

    - ``/trickle-body``: headers at once, then 40 body bytes, one every ``step`` seconds;
    - ``/trickle-head``: the status line and headers one byte every ``step`` seconds;
    - ``/slow-ok``: 5 body bytes, one every ``step`` seconds (a success control);
    - ``/hop/<n>``: waits ``step`` x 3, then redirects to ``/hop/<n+1>`` (``/hop/5``: 200);
    - ``/sim``: advances the test's simulated clock (``on_sim[0] += 4``) and answers 200 at
      once: a four-second read as seen by an injected clock (the PO's control).
    """
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _drip(self, data: bytes) -> None:
            for i in range(len(data)):
                self.wfile.write(data[i : i + 1])
                self.wfile.flush()
                time.sleep(step)

        def do_GET(self) -> None:
            path = self.path
            hits.append(path)
            try:
                if path == "/trickle-head":
                    self._drip(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                    return
                if path.startswith("/hop/"):
                    n = int(path.rsplit("/", 1)[1])
                    time.sleep(step * 3)
                    if n < 5:
                        self.send_response(302)
                        self.send_header("Location", f"/hop/{n + 1}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                if path == "/sim":
                    on_sim[0] += 4.0
                body = {"/trickle-body": b"x" * 40, "/slow-ok": b"slow!"}.get(path, b"ok")
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if path in ("/trickle-body", "/slow-ok"):
                    self._drip(body)
                else:
                    self.wfile.write(body)
            except OSError:
                return  # the client gave up (deadline): expected

        def log_message(self, *args: object) -> None:
            return

    server = _Server((HOST, 0), Handler)
    port = server.server_address[1]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port, hits


def trickle_proxy(step: float) -> tuple[socket.socket, int]:
    """F-067 fixture: a CONNECT proxy that answers ``200`` one byte every ``step`` seconds."""
    sock = socket.socket()
    sock.bind((HOST, 0))
    sock.listen()

    def handle(conn: socket.socket) -> None:
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = conn.recv(1024)
                if not chunk:
                    return
                head += chunk
            for byte in b"HTTP/1.1 200 Connection established\r\n\r\n":
                conn.sendall(bytes([byte]))
                time.sleep(step)
        except OSError:
            return
        finally:
            conn.close()

    def loop() -> None:
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return sock, sock.getsockname()[1]
