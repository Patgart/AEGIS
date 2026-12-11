#!/usr/bin/env python3
"""Proposed AC-10 domain-list workload (WP-007, Developer 1 runtime evidence).

Signs in once per worker and walks GET /api/v1/tenants/{tenant}/domains with
cursors for a fixed duration, then prints one JSON object with request count,
error rate and latency percentiles. Thresholds are not judged here: they await
DR-001 sign-off. Run it through scripts/ac10-domain-list.sh, which builds the
isolated loopback stack and records dataset, host and query plan alongside.

The password is read from AEGIS_PERF_PASSWORD so it never appears in argv.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


def percentile(sorted_ms: list[float], p: float) -> float | None:
    if not sorted_ms:
        return None
    k = max(0, min(len(sorted_ms) - 1, round(p / 100 * len(sorted_ms) + 0.5) - 1))
    return round(sorted_ms[k], 2)


def _opener() -> urllib.request.OpenerDirector:
    # Measure the API directly: never route loopback traffic through an
    # HTTP(S)_PROXY from the environment.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sign_in(base_url: str, login: str, password: str) -> str:
    """Return a Cookie header for a new session.

    The session cookie is Secure, so a cookie jar would not send it back over
    plain-HTTP loopback; the header is carried by hand instead (as curl does).
    """
    body = json.dumps({"login": login, "password": password}).encode()
    req = urllib.request.Request(  # noqa: S310 - operator-supplied loopback URL
        base_url + "/api/v1/session",
        data=body,
        headers={"Content-Type": "application/json", "Origin": base_url},
    )
    with _opener().open(req, timeout=30) as resp:
        resp.read()
        cookies = [c.split(";", 1)[0] for c in resp.headers.get_all("Set-Cookie") or []]
    if not cookies:
        raise RuntimeError("sign-in returned no session cookie")
    return "; ".join(cookies)


class Worker(threading.Thread):
    def __init__(self, args: argparse.Namespace, cookie: str, stop_at: float) -> None:
        super().__init__(daemon=True)
        self.args, self.cookie, self.stop_at = args, cookie, stop_at
        self.latencies: list[float] = []
        self.errors: dict[str, int] = {}
        self.items = 0
        self.opener = _opener()

    def _error(self, key: str) -> None:
        self.errors[key] = self.errors.get(key, 0) + 1

    def run(self) -> None:
        base = f"{self.args.base_url}/api/v1/tenants/{self.args.tenant}/domains"
        cursor: str | None = None
        while time.monotonic() < self.stop_at:
            query = {"limit": str(self.args.page_size)}
            if cursor:
                query["cursor"] = cursor
            req = urllib.request.Request(  # noqa: S310
                base + "?" + urllib.parse.urlencode(query), headers={"Cookie": self.cookie}
            )
            started = time.perf_counter()
            try:
                with self.opener.open(req, timeout=10) as resp:
                    page = json.loads(resp.read())
                self.latencies.append((time.perf_counter() - started) * 1000)
                self.items += len(page["items"])
                cursor = page["next_cursor"]  # None restarts the walk at page one
            except urllib.error.HTTPError as exc:
                self._error(f"http {exc.code}")
                cursor = None
            except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
                self._error(type(exc).__name__)
                cursor = None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8020")
    parser.add_argument("--login", required=True)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--duration", type=float, default=30.0, help="seconds")
    parser.add_argument("--page-size", type=int, default=50)
    args = parser.parse_args()
    password = os.environ.get("AEGIS_PERF_PASSWORD")
    if not password:
        parser.error("set AEGIS_PERF_PASSWORD")

    # One session per worker, created one after another: sign-in is not the
    # measured operation, and Argon2 verification is deliberately memory-heavy.
    cookies = [sign_in(args.base_url, args.login, password) for _ in range(args.concurrency)]
    stop_at = time.monotonic() + args.duration
    workers = [Worker(args, cookie, stop_at) for cookie in cookies]
    started = time.monotonic()
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    elapsed = time.monotonic() - started

    latencies = sorted(x for w in workers for x in w.latencies)
    errors: dict[str, int] = {}
    for w in workers:
        for k, v in w.errors.items():
            errors[k] = errors.get(k, 0) + v
    total = len(latencies) + sum(errors.values())
    result = {
        "workload": "domain list cursor walk",
        "concurrency": args.concurrency,
        "page_size": args.page_size,
        "duration_s": round(elapsed, 1),
        "requests": total,
        "throughput_rps": round(total / elapsed, 1) if elapsed else 0,
        "items_returned": sum(w.items for w in workers),
        "error_rate": round(sum(errors.values()) / total, 4) if total else 1.0,
        "errors": errors,
        "latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "p99": percentile(latencies, 99),
            "max": round(latencies[-1], 2) if latencies else None,
            "mean": round(statistics.fmean(latencies), 2) if latencies else None,
        },
    }
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if total and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
