# SPDX-License-Identifier: AGPL-3.0-only
"""F-068 fixture client: one HTTPS GET with certificate and host name verification ALWAYS on,
against a CA file given on the command line. Runs inside a disposable container (the pinned
Python base image of the AEGIS app) on the network or in the network namespace under test.

    python -I -B verify_get.py URL CAFILE [TIMEOUT]   -> "ok <status>" (exit 0)
                                                     -> "refused <error class>" (exit 1)
    python -I -B verify_get.py --routes               -> the IPv4 and IPv6 routing tables of
                                                         this network namespace (/proc/net)
"""

import http.client
import ssl
import sys
from urllib.parse import urlsplit


def get(url: str, cafile: str, timeout: float) -> int:
    parts = urlsplit(url)
    ctx = ssl.create_default_context(cafile=cafile)  # verification and host names: on
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    conn = http.client.HTTPSConnection(
        parts.hostname, parts.port or 443, timeout=timeout, context=ctx
    )
    try:
        conn.request("GET", parts.path or "/")
        response = conn.getresponse()
        response.read()
        print(f"ok {response.status}")
        return 0
    except Exception as exc:  # reported by class only
        print(f"refused {type(exc).__name__}")
        return 1
    finally:
        conn.close()


def routes() -> int:
    with open("/proc/net/route", encoding="ascii") as handle:
        rows = handle.read().splitlines()[1:]
    for row in rows:
        iface, dest, _gw, _flags, *_rest = row.split()
        mask = row.split()[7]
        d = ".".join(str(b) for b in bytes.fromhex(dest)[::-1])
        m = bin(int.from_bytes(bytes.fromhex(mask)[::-1], "big")).count("1")
        print(f"ipv4 {d}/{m} dev {iface}")
    try:
        with open("/proc/net/ipv6_route", encoding="ascii") as handle:
            rows6 = handle.read().splitlines()
    except FileNotFoundError:
        rows6 = []
    for row in rows6:
        fields = row.split()
        dest, plen, iface = fields[0], int(fields[1], 16), fields[9]
        if iface == "lo":
            continue  # loopback and the kernel's unreachable entries
        print(f"ipv6 {dest}/{plen} dev {iface}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--routes"]:
        sys.exit(routes())
    sys.exit(get(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 3.0))
