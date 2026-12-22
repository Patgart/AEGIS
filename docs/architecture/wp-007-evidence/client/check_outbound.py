# SPDX-License-Identifier: AGPL-3.0-only
"""WP-007 cases N-1 to N-8 against local fixtures (COORD-20261222-PO-010, DEC-032).

Runs the prototype client (outbound.py) against fixtures on 127.0.0.2 with a private CA, an
injected resolver and a stub CONNECT proxy. Controls show what the standard library's default
client (urllib) does in the same situations. Every mutation of outbound.py must fail at least
one case. Synthetic data only; nothing leaves the host.

    /tmp/idk1/bin/python -X warn_default_encoding -W error::EncodingWarning -I -B check_outbound.py
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import fields, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fixtures
import outbound
from outbound import OutboundError, Policy, Proxy, Trace, allow, fetch

FIX = "127.0.0.2"
SECRET = "S3cr3t-canary-7f1c"  # synthetic; must never appear in an error
RESULTS: list[tuple[str, str, bool, str]] = []


def case(code: str, name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((code, name, ok, detail))


def outcome(call: Callable[[], object]) -> tuple[str, str]:
    try:
        r = call()
    except OutboundError as exc:
        return exc.rule, str(exc)
    return "ok", getattr(r, "body", b"").decode("latin-1")


def resolver_for(
    table: dict[str, list[list[str]]],
) -> tuple[outbound.Resolver, list[str]]:
    calls: list[str] = []

    def resolve(host: str, port: int) -> list[str]:
        calls.append(host)
        answers = table.get(host)
        if answers is None:
            raise OSError("no such host")
        return answers[min(calls.count(host), len(answers)) - 1]

    return resolve, calls


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="wp007-"))
    ca_path, ca_key, ca_cert = fixtures.make_ca(tmp, "aegis-fixture-ca")
    _rogue_path, rogue_key, rogue_cert = fixtures.make_ca(tmp, "rogue-ca")
    names = ["svc.test", "svc2.test", "evil.test", "priv.test", "rebind.test"]
    cert, key = fixtures.make_leaf(tmp, names, ca_key, ca_cert)
    rcert, rkey = fixtures.make_leaf(
        tmp, ["svc.test"], rogue_key, rogue_cert, stem="rogue"
    )
    routes = {
        "/ok": (200, {}, b"ok"),
        "/to-evil": (302, {"Location": "https://evil.test:{port}/ok"}, b""),
        "/to-http": (302, {"Location": "http://svc.test:{port}/ok"}, b""),
        "/to-private": (302, {"Location": "https://priv.test:{port}/ok"}, b""),
        "/to-svc2": (302, {"Location": "https://svc2.test:{port}/ok"}, b""),
        "/to-rebind": (302, {"Location": "https://rebind.test:{port}/ok"}, b""),
        "/loop": (302, {"Location": "/loop"}, b""),
        "/big": (200, {}, b"x" * 4096),
    }
    _srv, port, hits = fixtures.https_server(cert, key, routes)
    _rsrv, rport, _ = fixtures.https_server(rcert, rkey, {"/ok": (200, {}, b"rogue")})
    silent, sport, accepted = fixtures.silent_server()
    hosts = ["svc.test", "svc2.test", "priv.test", "rebind.test"]
    base = Policy(
        allow=allow(*(f"{h}:{p}" for h in hosts for p in (port, rport, sport))),
        authorised={
            h: (f"{FIX}/32",) for h in ("svc.test", "svc2.test", "rebind.test")
        },
        ca_file=str(ca_path),
        connect_timeout=1.0,
        read_timeout=0.5,
        deadline=5.0,
    )
    table = {
        "svc.test": [[FIX]],
        "svc2.test": [[FIX]],
        "priv.test": [["10.0.0.1"]],
        "rebind.test": [[FIX], ["127.0.0.1"]],
    }
    os.environ["HTTPS_PROXY"] = os.environ["https_proxy"] = (
        "http://127.0.0.9:9"  # must be ignored
    )
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = ""

    # N-1
    resolve, calls = resolver_for(table)
    trace = Trace()
    rule, body = outcome(
        lambda: fetch(
            base, f"https://svc.test:{port}/ok", resolver=resolve, trace=trace
        )
    )
    case(
        "N-1",
        "allowlisted name, private CA bundle: allowed and verified",
        rule == "ok" and body == "ok" and trace.connected == [(FIX, port)],
        f"{rule}; dialled {trace.connected}",
    )
    case(
        "N-6",
        "environment HTTPS_PROXY ignored (no configured proxy): direct to the pinned address",
        rule == "ok" and trace.connected == [(FIX, port)],
        "HTTPS_PROXY=127.0.0.9:9 set",
    )

    # N-2
    resolve, calls = resolver_for(table)
    rule, msg = outcome(
        lambda: fetch(
            base, f"https://evil.test:{port}/p?token={SECRET}", resolver=resolve
        )
    )
    case(
        "N-2",
        "name outside the allowlist: refused before resolution, redacted error",
        rule == "not-allowlisted"
        and calls == []
        and SECRET not in msg
        and "/p" not in msg,
        msg,
    )
    rule, msg = outcome(
        lambda: fetch(
            base,
            f"https://svc.test:{port + 1 if port + 1 not in (rport, sport) else port + 2}/ok",
            resolver=resolve,
        )
    )
    case(
        "N-2",
        "allowlisted name on an unlisted port: refused",
        rule == "not-allowlisted",
        msg,
    )
    rule, msg = outcome(
        lambda: fetch(base, f"https://u:{SECRET}@svc.test:{port}/ok", resolver=resolve)
    )
    case(
        "N-2",
        "user information in the URL: refused, not echoed",
        rule == "userinfo-not-allowed" and SECRET not in msg,
        msg,
    )

    # N-3
    bad = [
        "127.0.0.1",
        "::1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "fc00::1",
        "fd12::1",
        "fe80::1",
        "169.254.169.254",
        "fd00:ec2::254",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe",
        "2002:7f00:1::1",
        "100.64.0.1",
        "0.0.0.0",
        "::",
        "224.0.0.1",
        "ff02::1",
        "240.0.0.1",
        "192.0.0.8",
        "::127.0.0.1",
    ]
    for addr in bad:
        r, _ = resolver_for({"svc.test": [[addr]]})
        rule, msg = outcome(
            lambda r=r: fetch(base, f"https://svc.test:{port}/ok", resolver=r)
        )
        case(
            "N-3",
            f"allowlisted name resolving to {addr}: refused",
            rule == "forbidden-address",
            rule,
        )
    embedded = {
        "::ffff:169.254.169.254": "169.254.169.254",
        "64:ff9b::a9fe:a9fe": "169.254.169.254",
        "2002:7f00:1::1": "127.0.0.1",
        "::127.0.0.1": "127.0.0.1",
    }
    case(
        "N-3",
        "embedded IPv4 extracted from mapped, NAT64, 6to4 and compatible forms (defence in depth; "
        "Python's own classification already rejects these)",
        all(
            str(outbound.embedded_ipv4(outbound.ipaddress.IPv6Address(a))) == v
            for a, v in embedded.items()
        ),
        "",
    )
    r, _ = resolver_for({"svc.test": [[FIX, "10.0.0.1"]]})
    rule, _ = outcome(lambda: fetch(base, f"https://svc.test:{port}/ok", resolver=r))
    case(
        "N-3",
        "mixed answers (authorised + private): the whole answer is refused",
        rule == "forbidden-address",
        rule,
    )
    r, _ = resolver_for({"priv.test": [[FIX]]})
    rule, _ = outcome(lambda: fetch(base, f"https://priv.test:{port}/ok", resolver=r))
    case(
        "N-3",
        "authorisation is per name: 127.0.0.2 refused for a name without it",
        rule == "forbidden-address",
        rule,
    )
    case(
        "N-3",
        "public addresses are not forbidden (classification only)",
        not any(
            outbound.forbidden(a)
            for a in ("93.184.215.14", "2606:4700::1111", "8.8.8.8")
        ),
        "",
    )

    # N-4
    resolve, calls = resolver_for(table)
    trace = Trace()
    outbound.resolver_of_last_resort = lambda h, p: resolve(h, p)[0]
    rule, body = outcome(
        lambda: fetch(
            base, f"https://rebind.test:{port}/ok", resolver=resolve, trace=trace
        )
    )
    case(
        "N-4",
        "rebinding (first answer authorised, second loopback): connection pinned to the validated address",
        rule == "ok" and calls == ["rebind.test"] and trace.connected == [(FIX, port)],
        f"{rule}; resolutions {calls}; dialled {trace.connected}",
    )
    resolve, calls = resolver_for(table)
    outbound.resolver_of_last_resort = lambda h, p: resolve(h, p)[0]
    rule, _ = outcome(
        lambda: (
            resolve("rebind.test", port),
            fetch(base, f"https://rebind.test:{port}/ok", resolver=resolve),
        )[1]
    )
    case(
        "N-4",
        "rebinding on a later request: re-validated and refused",
        rule == "forbidden-address",
        rule,
    )

    # N-5
    for path, want, label in (
        ("/to-evil", "not-allowlisted", "redirect to a name outside the allowlist"),
        ("/to-http", "scheme-not-https", "redirect downgrading to http"),
        (
            "/to-private",
            "forbidden-address",
            "redirect to an allowlisted name with a private address",
        ),
        ("/to-rebind", "ok", "redirect to an allowlisted name (validated hop)"),
        ("/loop", "too-many-redirects", "redirect loop: bounded"),
    ):
        resolve, calls = resolver_for(table)
        before = len(hits)
        rule, msg = outcome(
            lambda path=path, resolve=resolve: fetch(
                base, f"https://svc.test:{port}{path}", resolver=resolve
            )
        )
        case(
            "N-5",
            f"{label}: {want}",
            rule == want,
            f"{rule}; server requests {len(hits) - before}",
        )
        if path == "/loop":
            case(
                "N-5",
                "redirect loop: at most 6 requests (1 + 5 redirects)",
                len(hits) - before == 6,
                str(len(hits) - before),
            )

    # N-6 proxy
    creds = "Basic " + base64.b64encode(f"aegis:{SECRET}".encode()).decode()
    psock, pport, preq = fixtures.connect_proxy(creds)
    proxied = replace(base, proxy=Proxy(FIX, pport, "aegis", SECRET))
    resolve, calls = resolver_for(table)
    trace = Trace()
    rule, body = outcome(
        lambda: fetch(
            proxied, f"https://svc.test:{port}/ok", resolver=resolve, trace=trace
        )
    )
    case(
        "N-6",
        "configured proxy: CONNECT to the validated address literal, not the name",
        rule == "ok"
        and preq[-1:] == [f"CONNECT {FIX}:{port} HTTP/1.1"]
        and trace.connected == [(FIX, pport)],
        f"{rule}; proxy saw {preq[-1:]}",
    )
    rule, _ = outcome(
        lambda: fetch(proxied, f"https://priv.test:{port}/ok", resolver=resolve)
    )
    case(
        "N-6",
        "proxy configured: forbidden destination refused before the proxy is contacted",
        rule == "forbidden-address" and len(preq) == 1,
        f"{rule}; proxy requests {len(preq)}",
    )
    rule, msg = outcome(
        lambda: fetch(
            replace(base, proxy=Proxy(FIX, pport, "aegis", "wrong-" + SECRET)),
            f"https://svc.test:{port}/ok",
            resolver=resolve,
        )
    )
    case(
        "N-6",
        "wrong proxy credentials: refused, credentials not in the error",
        rule == "proxy-refused"
        and SECRET not in msg
        and "aegis" not in msg
        and "wrong" not in msg,
        msg,
    )
    case("N-6", "proxy credentials not in repr", SECRET not in repr(proxied), "")
    # control: the standard library default
    handler = urllib.request.ProxyHandler(
        {"https": f"http://aegis:{SECRET}@{FIX}:{pport}"}
    )
    opener = urllib.request.build_opener(
        handler, urllib.request.HTTPSHandler(context=outbound._context(base))
    )
    before = len(preq)
    try:
        opener.open(f"https://svc.test:{port}/ok", timeout=2).read()
        control = "ok"
    except (urllib.error.URLError, OSError) as exc:
        control = type(exc).__name__
    case(
        "N-6",
        "control: urllib sends the name in CONNECT, so the proxy resolves it (here to the wrong address)",
        preq[before:] == [f"CONNECT svc.test:{port} HTTP/1.0"]
        or preq[before:] == [f"CONNECT svc.test:{port} HTTP/1.1"],
        f"proxy saw {preq[before:]}; urllib result {control}",
    )

    # comparison: maintained clients present in the development environment (not adopted)
    try:
        import requests  # type: ignore[import-untyped]
        import urllib3
    except ImportError:
        case("CMP", "requests/urllib3 not installed: comparison skipped", True, "")
    else:
        try:
            requests.get(f"https://{FIX}:{port}/ok", timeout=2)
            control = "direct"
        except requests.exceptions.ProxyError:
            control = "ProxyError"
        except requests.exceptions.RequestException as exc:
            control = type(exc).__name__
        case(
            "CMP",
            f"requests {requests.__version__}: honours HTTPS_PROXY from the environment by default (trust_env)",
            control == "ProxyError",
            control,
        )
        before = len(preq)
        with requests.Session() as session:
            session.trust_env = False
            try:
                session.get(
                    f"https://svc.test:{port}/ok",
                    verify=str(ca_path),
                    timeout=2,
                    proxies={"https": f"http://{FIX}:{pport}"},
                )
            except requests.exceptions.RequestException:
                pass
        case(
            "CMP",
            "requests with a proxy: CONNECT carries the name, so the proxy resolves it",
            any(r.startswith("CONNECT svc.test:") for r in preq[before:]),
            f"proxy saw {preq[before:]}",
        )
        before = len(preq)
        pool = urllib3.ProxyManager(
            f"http://{FIX}:{pport}", cert_reqs="CERT_REQUIRED", ca_certs=str(ca_path)
        )
        try:
            pool.request("GET", f"https://svc.test:{port}/ok", timeout=2, retries=False)
        except urllib3.exceptions.HTTPError:
            pass
        case(
            "CMP",
            f"urllib3 {urllib3.__version__} ProxyManager: CONNECT carries the name as well",
            any(r.startswith("CONNECT svc.test:") for r in preq[before:]),
            f"proxy saw {preq[before:]}",
        )
        before = len(hits)
        urllib3.disable_warnings(
            urllib3.exceptions.InsecureRequestWarning
        )  # the control is deliberately unverified
        with requests.Session() as session:
            session.trust_env = False
            try:
                session.get(f"https://{FIX}:{port}/loop", verify=False, timeout=2)
                control = "ok"
            except requests.exceptions.TooManyRedirects:
                control = "TooManyRedirects"
        case(
            "CMP",
            "requests: follows up to 30 redirects by default, and verify=False is one argument",
            control == "TooManyRedirects" and len(hits) - before == 31,
            f"{control}; server requests {len(hits) - before}",
        )

    # N-7
    resolve, _ = resolver_for(table)
    rule, _ = outcome(
        lambda: fetch(
            replace(base, ca_file=None), f"https://svc.test:{port}/ok", resolver=resolve
        )
    )
    case(
        "N-7",
        "private CA not in the system store: refused without the bundle",
        rule == "tls-verification-failed",
        rule,
    )
    rule, _ = outcome(
        lambda: fetch(base, f"https://svc.test:{rport}/ok", resolver=resolve)
    )
    case(
        "N-7",
        "certificate from another CA: refused",
        rule == "tls-verification-failed",
        rule,
    )
    nm = Policy(
        allow=allow(f"other.test:{port}"),
        authorised={"other.test": (f"{FIX}/32",)},
        ca_file=str(ca_path),
    )
    r, _ = resolver_for({"other.test": [[FIX]]})
    rule, _ = outcome(lambda: fetch(nm, f"https://other.test:{port}/ok", resolver=r))
    case(
        "N-7",
        "certificate not valid for the name: refused",
        rule == "tls-verification-failed",
        rule,
    )
    case(
        "N-7",
        "no option to disable verification",
        not {f.name for f in fields(Policy)} & {"verify", "insecure", "check_hostname"},
        "",
    )
    ctx = outbound._context(base)
    case(
        "N-7",
        "TLS 1.2 minimum, hostname check on",
        ctx.minimum_version >= outbound.ssl.TLSVersion.TLSv1_2 and ctx.check_hostname,
        "",
    )
    # controls: what the standard library does by default
    try:
        urllib.request.urlopen(f"https://{FIX}:{rport}/ok", timeout=2).read()
        control = "connected"
    except urllib.error.URLError as exc:
        control = f"URLError({type(exc.reason).__name__})"
    case(
        "N-6",
        "control: urllib.urlopen honours HTTPS_PROXY from the environment (bogus proxy -> connection refused)",
        control == "URLError(ConnectionRefusedError)",
        control,
    )
    direct = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=outbound.ssl._create_unverified_context()),
    )
    try:
        control = direct.open(f"https://{FIX}:{rport}/ok", timeout=2).read().decode()
    except OSError as exc:
        control = type(exc).__name__
    case(
        "N-7",
        "control: the standard library permits an unverified context (the prototype exposes none)",
        control == "rogue",
        control,
    )

    # N-8
    resolve, _ = resolver_for(table)
    closed = socket_port_closed()
    unreach = replace(
        base, allow={**base.allow, "svc.test": base.allow["svc.test"] | {closed}}
    )
    health = outbound.Health()
    health.observe(
        lambda: fetch(base, f"https://svc.test:{port}/ok", resolver=resolve),
        now=lambda: 1000.0,
    )
    t = time.monotonic()
    health.observe(
        lambda: fetch(unreach, f"https://svc.test:{closed}/ok", resolver=resolve),
        now=lambda: 2000.0,
    )
    case(
        "N-8",
        "closed port: unavailable quickly, last success kept",
        health.status == "unavailable"
        and health.reason == "unavailable:connect"
        and health.last_success == 1000.0
        and time.monotonic() - t < 1.5,
        f"{health.status} {health.reason} last_success={health.last_success}",
    )
    rule, _ = outcome(
        lambda: fetch(
            replace(base, allow={**base.allow, "gone.test": frozenset({port})}),
            f"https://gone.test:{port}/ok",
            resolver=resolve,
        )
    )
    case(
        "N-8",
        "resolution failure: unavailable:resolution",
        rule == "unavailable:resolution",
        rule,
    )
    t = time.monotonic()
    rule, _ = outcome(
        lambda: fetch(base, f"https://svc.test:{sport}/ok", resolver=resolve)
    )
    elapsed = time.monotonic() - t
    case(
        "N-8",
        "silent server: bounded timeout, one connection, no retry",
        rule == "unavailable:timeout" and elapsed < 1.5 and len(accepted) == 1,
        f"{rule} after {elapsed:.2f}s; connections {len(accepted)}",
    )
    rule, _ = outcome(
        lambda: fetch(
            replace(base, max_body=1024),
            f"https://svc.test:{port}/big",
            resolver=resolve,
        )
    )
    case(
        "N-8",
        "response larger than the limit: refused",
        rule == "response-too-large",
        rule,
    )
    deadline_cases(base, cert, key, resolve, sport)
    silent.close()
    psock.close()

    failed = [r for r in RESULTS if not r[2]]
    if os.environ.get("AEGIS_OUTBOUND_MUTATION"):
        print(f"{len(failed)} case(s) failed")
        return 1 if failed else 0
    for code, name, ok, detail in RESULTS:
        print(
            f"{'PASS' if ok else 'FAIL'} {code} {name}"
            + (f" [{detail}]" if detail else "")
        )
    ok = not failed
    for mutation in outbound.MUTATIONS:
        out = subprocess.run(
            [sys.executable, "-I", "-B", __file__],
            env={**os.environ, "AEGIS_OUTBOUND_MUTATION": mutation},
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )
        caught = out.returncode == 1
        print(
            f"{'PASS' if caught else 'FAIL'} mutation {'caught' if caught else 'NOT caught'}: {mutation} ({out.stdout.strip()[-40:]}; exit {out.returncode})"
        )
        ok = ok and caught
    print(
        f"cases: {len(RESULTS)}; WP-007 outbound fixture check: {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


def timed(call: Callable[[], object]) -> tuple[str, str, float]:
    t = time.monotonic()
    rule, body = outcome(call)
    return rule, body, time.monotonic() - t


def deadline_cases(
    base: Policy,
    cert: Path,
    key: Path,
    resolve: outbound.Resolver,
    sport: int,
) -> None:
    """F-067 (COORD-20261222-PO-012): one monotonic deadline over resolution, proxy, TLS,
    redirects and slow reads. Every peer below sends a byte well within the per-operation
    read timeout (0.5 s), so only the total deadline can stop it."""
    step = 0.1
    sim = [0.0]
    _srv, wport, hits = fixtures.slow_server(cert, key, step, sim)
    tsock, tport = fixtures.trickle_proxy(step)
    policy = replace(
        base,
        allow={**base.allow, "svc.test": base.allow["svc.test"] | {wport}},
        deadline=1.5,
    )
    url = f"https://svc.test:{wport}"

    rule, body, took = timed(lambda: fetch(policy, f"{url}/slow-ok", resolver=resolve))
    case(
        "P8",
        "success control: 5 trickled bytes (0.5 s) within a 1.5 s deadline",
        rule == "ok" and body == "slow!" and took < 1.5,
        f"{rule} {body!r} after {took:.2f}s",
    )
    for path, what in (
        ("/trickle-body", "body trickled 1 byte/0.1 s (4 s in all)"),
        ("/trickle-head", "status line and headers trickled 1 byte/0.1 s"),
    ):
        rule, _, took = timed(lambda path=path: fetch(policy, url + path, resolver=resolve))
        case(
            "P8",
            f"{what}: stopped at the 1.5 s deadline",
            rule == "unavailable:deadline" and 1.4 <= took < 2.0,
            f"{rule} after {took:.2f}s",
        )
    rule, _, took = timed(
        lambda: fetch(replace(policy, deadline=1.0), f"{url}/hop/1", resolver=resolve)
    )
    case(
        "P8",
        "redirect chain, 0.3 s per hop: the deadline spans all hops (1.0 s)",
        rule == "unavailable:deadline" and 0.9 <= took < 1.5,
        f"{rule} after {took:.2f}s",
    )
    rule, body, took = timed(
        lambda: fetch(replace(policy, deadline=5.0), f"{url}/hop/1", resolver=resolve)
    )
    case(
        "P8",
        "success control: the same 5 redirects within a 5 s deadline",
        rule == "ok" and body == "ok",
        f"{rule} after {took:.2f}s",
    )

    def stalled(host: str, port: int) -> list[str]:
        time.sleep(3.0)
        return [FIX]

    def slowish(host: str, port: int) -> list[str]:
        time.sleep(0.2)
        return [FIX]

    for resolver, label, expected in (
        (stalled, "stalled resolver (3 s)", "unavailable:deadline"),
        (slowish, "success control: resolver answering in 0.2 s", "ok"),
    ):
        rule, _, took = timed(
            lambda resolver=resolver: fetch(
                replace(policy, deadline=1.0), f"{url}/ok", resolver=resolver
            )
        )
        case(
            "P8",
            f"{label} under a 1.0 s deadline",
            rule == expected and took < 1.5,
            f"{rule} after {took:.2f}s",
        )
    proxied = replace(policy, proxy=Proxy(FIX, tport), deadline=1.0)
    rule, _, took = timed(lambda: fetch(proxied, f"{url}/ok", resolver=resolve))
    case(
        "P8",
        "proxy CONNECT reply trickled 1 byte/0.1 s: stopped at the 1.0 s deadline",
        rule == "unavailable:deadline" and 0.9 <= took < 1.5,
        f"{rule} after {took:.2f}s",
    )
    rule, _, took = timed(
        lambda: fetch(
            replace(base, deadline=0.3), f"https://svc.test:{sport}/ok", resolver=resolve
        )
    )
    case(
        "P8",
        "TLS handshake stalled: the 0.3 s deadline wins over the 0.5 s read timeout",
        rule == "unavailable:deadline" and took < 0.5,
        f"{rule} after {took:.2f}s",
    )
    rule, _, _took = timed(
        lambda: fetch(
            replace(policy, deadline=1.0),
            f"{url}/sim",
            resolver=resolve,
            clock=lambda: time.monotonic() + sim[0],
        )
    )
    case(
        "P8",
        "simulated 4 s read under an injected clock and a 1 s deadline: no result returned",
        rule == "unavailable:deadline",
        rule,
    )
    tsock.close()
    del hits


def socket_port_closed() -> int:
    import socket

    s = socket.socket()
    s.bind((FIX, 0))
    p = s.getsockname()[1]
    s.close()
    return p


if __name__ == "__main__":
    status = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # Daemon fixture threads (abandoned resolver, trickling servers) may still be running:
    # leave without interpreter finalisation so that they cannot alter the exit status.
    os._exit(status)
