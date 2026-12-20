# SPDX-License-Identifier: AGPL-3.0-only
"""TEST CLIENT (COORD-20261217-PO-006): HTTPS requests to a disposable AEGIS deployment.

python3 api-preview-client.py <connect-host> <port> <ca-file> <mode> [options]
  mode ident   N requests to /__preview__/ident: identities and worker PIDs seen by the app
  mode burst   N requests to /api/v1/meta: status counts, 429 problem and Retry-After checks;
               the summary carries the burst's start and end (epoch seconds) for throttle-contrast.py
Options: --n N, --header 'Name: value' (repeatable), --cert FILE --key FILE (client TLS),
         --source ADDR (local address to connect from, e.g. 127.0.0.2 for a second host client),
         --expect-ident ADDR|self (fail unless every identity equals ADDR or this client's address),
         --expect-allowed LO:HI (burst: fail unless LO <= allowed responses <= HI)
Each request uses a new TLS connection with server-certificate verification for aegis.test.
Prints one JSON summary; exits 1 when a check fails. Standard library only.
"""

from __future__ import annotations

import argparse
import http.client
import json
import socket
import ssl
import sys
import time
from collections import Counter
from typing import Any

META = {"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []}


class Conn(http.client.HTTPSConnection):
    """Connects to connect_host but verifies and sends SNI for aegis.test."""

    def __init__(self, connect_host: str, port: int, context: ssl.SSLContext, source: str | None) -> None:
        super().__init__("aegis.test", port, context=context, timeout=10)
        self.connect_host = connect_host
        self.source = (source, 0) if source else None
        self.local: str | None = None

    def connect(self) -> None:
        raw = socket.create_connection((self.connect_host, self.port), self.timeout, self.source)
        self.local = raw.getsockname()[0]
        self.sock = self._context.wrap_socket(raw, server_hostname="aegis.test")  # type: ignore[attr-defined]


def request(args: argparse.Namespace, ctx: ssl.SSLContext, path: str) -> dict[str, Any]:
    conn = Conn(args.host, args.port, ctx, args.source)
    headers = dict(h.split(": ", 1) for h in args.header)
    conn.request("GET", path, headers=headers)
    r = conn.getresponse()
    body = r.read()
    out = {
        "status": r.status,
        "headers": {k.lower(): v for k, v in r.getheaders()},
        "body": body.decode("utf-8", "replace"),
        "local": conn.local,
    }
    conn.close()
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("host")
    p.add_argument("port", type=int)
    p.add_argument("ca")
    p.add_argument("mode", choices=["ident", "burst"])
    p.add_argument("--n", type=int, default=10)
    p.add_argument("--header", action="append", default=[])
    p.add_argument("--cert")
    p.add_argument("--key")
    p.add_argument("--source")
    p.add_argument("--expect-ident")
    p.add_argument("--expect-allowed")
    args = p.parse_args()
    ctx = ssl.create_default_context(cafile=args.ca)
    # Full chain and host name verification stay on. Only Python's additional strict RFC 5280
    # profile check is relaxed: the suite's synthetic server CA (shared with curl and nginx in
    # the other sections) carries no keyUsage extension.
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    if args.cert:
        ctx.load_cert_chain(args.cert, args.key)
    bad: list[str] = []
    if args.mode == "ident":
        seen = [request(args, ctx, "/__preview__/ident") for _ in range(args.n)]
        bodies = [json.loads(s["body"]) for s in seen if s["status"] == 200]
        idents = sorted({b["throttle_ident"] for b in bodies})
        summary = {
            "mode": "ident",
            "client_local_address": seen[0]["local"],
            "statuses": dict(Counter(s["status"] for s in seen)),
            "throttle_idents": idents,
            "remote_addrs": sorted({b["remote_addr"] for b in bodies}),
            "x_forwarded_for": sorted({str(b["x_forwarded_for"]) for b in bodies}),
            "worker_pids": sorted({b["worker_pid"] for b in bodies}),
            "sent_headers": args.header,
        }
        if len(bodies) != args.n:
            bad.append("not every ident request was 200")
        if args.expect_ident:
            want = seen[0]["local"] if args.expect_ident == "self" else args.expect_ident
            if idents != [want]:
                bad.append(f"identity {idents} is not [{want}]")
    else:
        started = time.time()
        seen = [request(args, ctx, "/api/v1/meta") for _ in range(args.n)]
        finished = time.time()
        statuses = [s["status"] for s in seen]
        limited = [s for s in seen if s["status"] == 429]
        ok = [s for s in seen if s["status"] == 200]
        retry_after = sorted({s["headers"].get("retry-after", "") for s in limited})
        summary = {
            "mode": "burst",
            "client_local_address": seen[0]["local"],
            "requests": args.n,
            "allowed": len(ok),
            "limited": len(limited),
            "first_429_at": statuses.index(429) + 1 if limited else None,
            "statuses_in_order": "".join("." if s == 200 else "x" if s == 429 else "?" for s in statuses),
            "retry_after_values": retry_after,
            "sent_headers": args.header,
            "started": round(started, 3),
            "finished": round(finished, 3),
        }
        if any(s not in (200, 429) for s in statuses):
            bad.append("status other than 200 or 429")
        for s in ok:
            if json.loads(s["body"]) != META or s["headers"].get("content-type") != "application/json":
                bad.append("a 200 is not the version-only JSON")
                break
        for s in limited:
            problem = json.loads(s["body"])
            ra = s["headers"].get("retry-after", "")
            if not (
                s["headers"].get("content-type") == "application/problem+json"
                and problem.get("code") == "rate-limited"
                and problem.get("request_id") == s["headers"].get("x-request-id")
                and ra.isdigit()
                and 1 <= int(ra) <= 60
            ):
                bad.append("a 429 is not a rate-limited problem with Retry-After 1..60")
                break
        if args.expect_allowed:
            lo, hi = (int(v) for v in args.expect_allowed.split(":"))
            if not lo <= len(ok) <= hi:
                bad.append(f"allowed {len(ok)} not in {lo}..{hi}")
        if any(len(s["headers"].get("x-request-id", "")) != 32 for s in seen):
            bad.append("missing X-Request-ID")
    summary["checks"] = "PASS" if not bad else "FAIL " + "; ".join(bad)
    print(json.dumps(summary))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
