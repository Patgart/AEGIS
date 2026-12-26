#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (COORD-20261217-PO-011; default routes since COORD-20261219-PO-002): HTTP checks of
the packaged shell through Caddy over HTTPS with normal certificate validation against the
synthetic CA.

Usage: shell-preview-check.py <connect-host> <port> <ca.pem> <frontend-dir>
<frontend-dir> is the bundle as staged into the app image (build-image.sh context); every file
in it must be served byte-identical, and the navigation fallback must leave API, health and asset paths alone.
Prints one PASS/FAIL line per check; exits 1 on any failure.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import socket
import ssl
import sys
from pathlib import Path

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
}
NAVIGATION = [
    "/",
    "/settings",
    "/settings/",
    "/domains",
    "/findings",
    "/reports",
    "/no-such-section",
    "/settings/deeper",
    "/settings?tab=appearance",
    "/setup",
    "/sign-in",
]
API_NOT_FOUND = [
    "/api",
    "/api/",
    "/api/v1",
    "/api/v1/",
    "/api/v1/jobs",
    "/api/v1/jobs/7d8b1a52-6a4e-4f0e-9a40-1f1f8c9b2f00",
    "/api/v1/jobs/7d8b1a52-6a4e-4f0e-9a40-1f1f8c9b2f00/cancel",
    "/api/v1/unknown",
    "/api/v2/meta",
    "/api/v1/meta/",
    "/api/schema",
    "/api/v1/schema.json",
    "/api/settings",
]
OTHER_NOT_FOUND = [
    "/assets",
    "/assets/",
    "/assets/index-Missing0.js",
    "/assets/index-Missing0.css",
    "/assets/missing",
    "/favicon.ico",
    "/robots.txt",
    "/index.html",
    "/.vite/manifest.json",
    "/settings.json",
    "/src/main.tsx",
    "/livez/x",
    "/readyz/x",
    "/__test__/boundary/session",
    "/__anything",
]
# Raw paths, sent as they are. Caddy passes them to the app (404 problem); an operator's relay
# proxy may reject some itself (nginx: 400). Either way they never receive the shell.
RAW = [
    "//settings",
    "/settings//x",
    "/settings/../api/v1/session",
    "/%2e%2e/api/v1/session",
    "/assets/../index.html",
    "/./settings",
]

failures = 0


def check(ok: bool, name: str, detail: str = "") -> None:
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}{f' ({detail})' if detail and not ok else ''}")


class Conn(http.client.HTTPSConnection):
    def __init__(self, connect_host: str, port: int, context: ssl.SSLContext) -> None:
        super().__init__("aegis.test", port, context=context, timeout=10)
        self.connect_host = connect_host

    def connect(self) -> None:
        raw = socket.create_connection((self.connect_host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname="aegis.test")  # type: ignore[attr-defined]


def fetch(
    host: str, port: int, ctx: ssl.SSLContext, method: str, path: str, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    conn = Conn(host, port, ctx)
    conn.putrequest(method, path, skip_accept_encoding=True)  # the path is sent as given
    for k, v in (headers or {}).items():
        conn.putheader(k, v)
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        conn.putheader("Content-Length", "0")
    conn.endheaders()
    r = conn.getresponse()
    body = r.read()
    conn.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, body


def main() -> int:
    host, port, ca, root = sys.argv[1], int(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
    ctx = ssl.create_default_context(cafile=ca)
    # Full chain and host name verification stay on. Only Python's additional strict RFC 5280
    # profile check is relaxed: the suite's synthetic server CA carries no keyUsage extension
    # (as in api-preview-client.py).
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    get = lambda p, **kw: fetch(host, port, ctx, "GET", p, **kw)  # noqa: E731
    index = (root / "index.html").read_bytes()

    for path in NAVIGATION:
        s, h, b = get(path)
        check(s == 200 and b == index, f"GET {path} is the shell (index.html)", f"{s}")
        check(h.get("content-type") == TYPES[".html"], f"GET {path} content type", h.get("content-type", ""))
        check(h.get("content-security-policy") == CSP, f"GET {path} strict CSP", h.get("content-security-policy", ""))
        check(h.get("cache-control") == "no-cache", f"GET {path} revalidated (no-cache)")
        check(
            h.get("x-content-type-options") == "nosniff" and h.get("x-frame-options") == "DENY",
            f"GET {path} nosniff and frame denial",
        )
        check("max-age=31536000" in h.get("strict-transport-security", ""), f"GET {path} HSTS")
        check("set-cookie" not in h, f"GET {path} sets no cookie")

    files = sorted(p for p in root.rglob("*") if p.is_file())
    for f in files:
        rel = f.relative_to(root).as_posix()
        if rel == "index.html":
            continue
        s, h, b = get("/" + rel)
        same = hashlib.sha256(b).hexdigest() == hashlib.sha256(f.read_bytes()).hexdigest()
        check(s == 200 and same, f"GET /{rel} byte-identical to the bundle", f"{s}")
        check(h.get("content-type") == TYPES[f.suffix], f"GET /{rel} content type", h.get("content-type", ""))
        want = "public, max-age=31536000, immutable" if rel.startswith("assets/") else "no-cache"
        check(h.get("cache-control") == want, f"GET /{rel} cache rule {want}", h.get("cache-control", ""))
        check(h.get("content-security-policy") == CSP, f"GET /{rel} strict CSP")

    for path in API_NOT_FOUND + OTHER_NOT_FOUND:
        s, h, b = get(path)
        problem = h.get("content-type") == "application/problem+json"
        code = json.loads(b).get("code") if problem else None
        check(
            s == 404 and problem and code == "not-found" and b"<html" not in b,
            f"GET {path} is a 404 not-found problem, not the shell",
            f"{s} {h.get('content-type')}",
        )

    # DEC-085: getCurrentSession is an operation of the product; without a session it is a 401
    # problem with the AEGIS-Session challenge, never the shell.
    s, h, b = get("/api/v1/session")
    check(
        s == 401
        and h.get("content-type") == "application/problem+json"
        and h.get("www-authenticate") == 'AEGIS-Session realm="aegis"'
        and b"<html" not in b,
        "GET /api/v1/session is a 401 problem with the challenge, not the shell",
        f"{s} {h.get('content-type')}",
    )

    for path in RAW:
        s, h, b = get(path)
        check(
            s in (400, 404) and b != index and b"<!doctype html>\n<!--" not in b,
            f"raw GET {path} is refused or 404, never the shell",
            f"{s} {h.get('content-type')}",
        )

    s, h, b = get("/api/v1/meta")
    check(
        s in (200, 429) and h.get("content-type", "").startswith("application/"),
        "GET /api/v1/meta stays the API",
        f"{s}",
    )
    for path in ("/livez", "/readyz"):
        s, h, b = get(path)
        check(
            s == 200 and b"<html" not in b and "content-security-policy" not in h,
            f"GET {path} stays the health endpoint",
            f"{s}",
        )

    for method, path in (
        ("POST", "/"),
        ("PUT", "/settings"),
        ("DELETE", "/assets/x.js"),
        ("POST", "/appearance-init.js"),
    ):
        s, h, b = fetch(host, port, ctx, method, path)
        if path == "/assets/x.js":
            check(s == 404, f"{method} {path} is 404", f"{s}")
        else:
            check(s == 405 and h.get("allow") == "GET, HEAD", f"{method} {path} is 405 GET, HEAD", f"{s}")

    s, h, b = fetch(host, port, ctx, "HEAD", "/settings")
    check(s == 200 and b == b"" and h.get("content-length") == str(len(index)), "HEAD /settings")
    s, h, b = get("/")
    s2, _, b2 = get("/settings", headers={"If-None-Match": h.get("etag", "")})
    check(s2 == 304 and b2 == b"", "conditional GET with the shell ETag is 304", f"{s2}")

    print(f"{'PASS' if not failures else 'FAIL'} shell preview HTTP checks: {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
