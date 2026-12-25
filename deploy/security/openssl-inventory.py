#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""OpenSSL copies, dependants and certificate-validation paths of the AEGIS app image (F-076).

COORD-20261223-PO-002 (SEC-009, DR-19, DEC-062). Evidence only: no product change, no network,
no adversarial input. Runs INSIDE the app image (the deployment suite mounts this file read-only
and runs it with /opt/venv/bin/python -I -B under --network none, --read-only, --cap-drop ALL):

  image   static inventory of the image it runs in, printed as "key: value" lines and checked:
          - Debian packages of the OpenSSL source package, libpq5 and ca-certificates;
          - every ELF object under /usr, /opt and /app that embeds an OpenSSL version string and
            does not itself load libcrypto (= an OpenSSL copy); exactly two are expected: the
            Debian libcrypto.so.3 and the cryptography wheel's statically linked _rust module;
          - every ELF object whose DT_NEEDED names libssl.so.3 or libcrypto.so.3 (the dependants of
            the Debian copy), compared with an expected list so that a new dependant fails;
          - which Python code could reach the bundled copy's X.509 verifier: imports of
            cryptography.hazmat.bindings (the raw OpenSSL binding, the only Python path to
            X509_verify_cert in the wheel) outside the cryptography package itself, and pyOpenSSL;
          - TLS client modules imported by the product code under /app/src;
          - ordinary certificate validation through Python's ssl module (Debian copy) on loopback:
            untrusted issuer and wrong host name are refused, a trusted chain is accepted.
  scan <grype.json> <sbom.cdx.json> [control]  (on the host) every match of the scanner report on
          an OpenSSL component, per copy:
          vulnerability, severity, package type, purl, matcher and the identifiers the scanner searched
          by, the OpenSSL components of the scanned SBOM that have no match at all, and every match on a
          generic (non-Debian) OpenSSL component with the CPEs searched and the affected-version constraint;
          with "control" (the K1 positive control report) such a match is required.
  maps    run in a RUNNING app container (docker exec): for every gunicorn process, which OpenSSL
          objects are mapped (Debian libssl/libcrypto, the wheel's _rust module, providers), with
          a positive control in this process.

Exit 0 when every check holds, 1 otherwise. Linux ELF64 little-endian only (amd64, arm64).
"""

from __future__ import annotations

import glob
import os
import re
import struct
import subprocess
import sys

ROOTS = ("/usr", "/opt", "/app")
VERSION = re.compile(rb"OpenSSL (\d+\.\d+\.\d+[a-z]*)(?:[-+~][\w.~+-]*)? +\d{1,2} [A-Z][a-z]{2} \d{4}")
SSL_SONAMES = ("libssl.so.3", "libcrypto.so.3")
# Expected dependants of the Debian copy, by path pattern (anything else fails and must be reviewed).
EXPECTED_DEPENDANTS = (
    r"/usr/lib/[\w-]+-linux-gnu/libssl\.so\.3",
    r"/usr/lib/[\w-]+-linux-gnu/libpq\.so\.5(\.\d+)*",
    # libpq's own Debian dependencies (LDAP service lookup, SASL, Kerberos SPAKE pre-authentication plugin)
    r"/usr/lib/[\w-]+-linux-gnu/libldap\.so\.2(\.\d+)*",
    r"/usr/lib/[\w-]+-linux-gnu/libsasl2\.so\.2(\.\d+)*",
    r"/usr/lib/[\w-]+-linux-gnu/krb5/plugins/preauth/spake\.so",
    r"/usr/lib/[\w-]+-linux-gnu/ossl-modules/legacy\.so",
    r"/usr/lib/[\w-]+-linux-gnu/engines-3/\w+\.so",
    r"/usr/bin/openssl",
    r"/usr/bin/(cksum|md5sum|sha(1|224|256|384|512)sum)",  # coreutils digests (libcrypto only)
    r"/usr/lib/apt/methods/\w+",  # APT transport (no network at runtime; used only at build)
    r"/usr/lib/[\w-]+-linux-gnu/libapt-pkg\.so\.[\d.]+",
    r"/usr/local/lib/python3\.\d+/lib-dynload/_(ssl|hashlib)\.cpython-[\w-]+\.so",
)
EXPECTED_COPIES = (
    ("debian", r"/usr/lib/[\w-]+-linux-gnu/libcrypto\.so\.3"),
    ("wheel", r"/opt/venv/lib/python3\.\d+/site-packages/cryptography/hazmat/bindings/_rust\.abi3\.so"),
)
TLS_CLIENT_MODULES = (
    "ssl",
    "http.client",
    "urllib.request",
    "smtplib",
    "imaplib",
    "poplib",
    "ftplib",
    "xmlrpc.client",
    "asyncio.sslproto",
    "requests",
    "urllib3",
    "httpx",
    "OpenSSL",
)
FAILURES: list[str] = []


def out(key: str, value: object) -> None:
    print(f"{key}: {value}")


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        FAILURES.append(what)


# --- ELF -------------------------------------------------------------------------------------


def elf_needed(path: str) -> list[str] | None:
    """DT_NEEDED entries of an ELF64 LE object; None if not ELF; ValueError if not ELF64 LE."""
    with open(path, "rb") as fh:
        head = fh.read(64)
        if head[:4] != b"\x7fELF":
            return None
        if head[4] != 2 or head[5] != 1:
            raise ValueError("not ELF64 little-endian")
        (phoff,) = struct.unpack_from("<Q", head, 32)
        phentsize, phnum = struct.unpack_from("<HH", head, 54)
        fh.seek(phoff)
        phs = [struct.unpack_from("<IIQQQQQQ", fh.read(phentsize)) for _ in range(phnum)]
        loads = [(p[3], p[2], p[5]) for p in phs if p[0] == 1]  # (vaddr, offset, filesz)
        dyn = [p for p in phs if p[0] == 2]
        if not dyn:
            return []
        fh.seek(dyn[0][2])
        raw = fh.read(dyn[0][5])
        entries = [struct.unpack_from("<qQ", raw, i) for i in range(0, len(raw) - 15, 16)]
        strtab = next((v for t, v in entries if t == 5), None)
        if strtab is None:
            return []
        off = next((o + strtab - va for va, o, sz in loads if va <= strtab < va + sz), None)
        if off is None:
            return []
        names = []
        for tag, val in entries:
            if tag == 0:
                break
            if tag == 1:
                fh.seek(off + val)
                names.append(fh.read(256).split(b"\0", 1)[0].decode())
        return names


def walk_elf():
    for root in ROOTS:
        for d, _dirs, files in os.walk(root):
            if d.startswith("/proc"):
                continue
            for f in files:
                p = os.path.join(d, f)
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                try:
                    needed = elf_needed(p)
                except (OSError, ValueError, struct.error):
                    continue
                if needed is not None:
                    yield p, needed


def matches(patterns, path: str) -> bool:
    return any(re.fullmatch(p, path) for p in patterns)


# --- image -----------------------------------------------------------------------------------


def packages() -> None:
    rows = subprocess.run(
        ["dpkg-query", "-W", "-f", "${Package} ${Version} ${source:Package}\n"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    rel = sorted(r for r in rows if r.split()[2] == "openssl" or r.split()[0] in ("libpq5", "ca-certificates"))
    for r in rel:
        out("debian package", r)
    check(any(r.startswith("libssl3t64 ") for r in rel), "Debian libssl3t64 installed")


def copies_and_dependants() -> None:
    copies, dependants = [], []
    for path, needed in walk_elf():
        if any(n.startswith("libcrypto.so") for n in needed) or path.endswith("/libssl.so.3"):
            if any(n in SSL_SONAMES for n in needed):
                dependants.append((path, [n for n in needed if n in SSL_SONAMES]))
            continue
        try:
            with open(path, "rb") as fh:
                found = sorted({m.group(1).decode() for m in VERSION.finditer(fh.read())})
        except OSError:
            continue
        if found:
            copies.append((path, found, needed))
    for path, found, needed in copies:
        out("openssl copy", f"{path} version={','.join(found)} needed={needed}")
    for path, needed in sorted(dependants):
        out("debian openssl dependant", f"{path} needs={needed}")
    kinds = sorted(k for k, pat in EXPECTED_COPIES for p, _f, _n in copies if re.fullmatch(pat, p))
    check(
        kinds == ["debian", "wheel"] and len(copies) == 2,
        "exactly two OpenSSL copies: Debian libcrypto.so.3 and the cryptography wheel's _rust module",
    )
    rust = [c for c in copies if c[0].endswith("/_rust.abi3.so")]
    check(
        bool(rust) and not any(n.startswith(("libssl", "libcrypto")) for n in rust[0][2]),
        "the wheel's copy is statically linked (no libssl/libcrypto in DT_NEEDED of _rust.abi3.so)",
    )
    unexpected = [p for p, _n in dependants if not matches(EXPECTED_DEPENDANTS, p)]
    check(not unexpected, f"no unexpected dependant of the Debian copy {unexpected}")
    check(any("libpq.so.5" in p for p, _n in dependants), "libpq.so.5 is a dependant (positive control)")


def versions() -> None:
    import ssl

    from cryptography import __version__ as cv
    from cryptography.hazmat.backends.openssl.backend import backend

    out("python ssl.OPENSSL_VERSION", ssl.OPENSSL_VERSION)
    out("cryptography", f"{cv} bundled {backend.openssl_version_text()}")
    try:
        import psycopg

        out("psycopg", f"{psycopg.__version__} impl={psycopg.pq.__impl__} libpq={psycopg.pq.version()}")
    except ImportError as exc:
        out("psycopg", f"not importable: {exc}")


def python_paths() -> None:
    from importlib import metadata

    dists = sorted({(d.metadata["Name"] or "").lower() for d in metadata.distributions()})
    out("python distributions", " ".join(dists))
    check("pyopenssl" not in dists, "pyOpenSSL (the other Python consumer of the raw binding) is not installed")
    users = []
    for root in ("/app/src", "/opt/venv/lib"):
        for d, _dirs, files in os.walk(root):
            if "/site-packages/cryptography" in d or "/site-packages/cryptography-" in d:
                continue
            for f in files:
                if f.endswith(".py"):
                    p = os.path.join(d, f)
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        if re.search(r"hazmat\.bindings\.openssl|hazmat\.bindings import openssl", fh.read()):
                            users.append(p)
    check(not users, f"no code outside cryptography imports the raw OpenSSL binding {users}")
    pattern = re.compile(r"^\s*(?:import|from)\s+(" + "|".join(re.escape(m) for m in TLS_CLIENT_MODULES) + r")\b", re.M)
    hits = []
    for d, _dirs, files in os.walk("/app/src"):
        for f in files:
            if f.endswith(".py"):
                p = os.path.join(d, f)
                with open(p, encoding="utf-8") as fh:
                    hits += [f"{p}:{m.group(1)}" for m in pattern.finditer(fh.read())]
    check(not hits, f"product code under /app/src imports no TLS client module {hits}")
    out("environment PGSSL*", sorted(k for k in os.environ if k.startswith("PGSSL")) or "none")


def tls_validation() -> None:
    """Ordinary loopback validation with Python's ssl module (Debian copy); no adversarial input."""
    import datetime
    import socket
    import ssl
    import tempfile
    import threading

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, srv_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "F-076 test CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    srv = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "aegis.test")]))
        .issuer_name(ca_name)
        .public_key(srv_key.public_key())
        .serial_number(2)
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("aegis.test")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    tmp = tempfile.mkdtemp()
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM)  # noqa: E731
    with open(f"{tmp}/ca.pem", "wb") as fh:
        fh.write(pem(ca))
    with open(f"{tmp}/srv.pem", "wb") as fh:
        fh.write(
            pem(srv)
            + srv_key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(f"{tmp}/srv.pem")
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]

    def serve() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            try:
                with server_ctx.wrap_socket(conn, server_side=True) as s:
                    s.recv(1)
            except (OSError, ssl.SSLError):
                pass

    threading.Thread(target=serve, daemon=True).start()

    def attempt(ctx: ssl.SSLContext, host: str) -> str:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
            try:
                with ctx.wrap_socket(raw, server_hostname=host):
                    return "accepted"
            except ssl.SSLCertVerificationError as exc:
                return f"refused ({exc.verify_message})"

    default = ssl.create_default_context()
    out(
        "default context",
        f"verify_mode={default.verify_mode.name} check_hostname={default.check_hostname} "
        f"verify_flags={default.verify_flags!r}",
    )
    check(default.verify_mode == ssl.CERT_REQUIRED and default.check_hostname, "default client context verifies")
    r1 = attempt(default, "aegis.test")
    trusted = ssl.create_default_context(cafile=f"{tmp}/ca.pem")
    r2, r3 = attempt(trusted, "aegis.test"), attempt(trusted, "other.test")
    out("untrusted issuer", r1)
    out("trusted chain, matching name", r2)
    out("trusted chain, other name", r3)
    check(r1.startswith("refused"), "untrusted issuer refused: validation stops at the error")
    check(r2 == "accepted", "trusted chain accepted (positive control)")
    check(r3.startswith("refused"), "host name mismatch refused")
    listener.close()


# --- maps ------------------------------------------------------------------------------------


def maps() -> None:
    def classify(data: str) -> list[str]:
        found = set()
        for line in data.splitlines():
            path = line.split(None, 5)[5] if len(line.split(None, 5)) == 6 else ""
            base = os.path.basename(path)
            if base.startswith(("libssl.so", "libcrypto.so")):
                found.add("debian:" + base)
            elif base == "_rust.abi3.so" and "/cryptography/" in path:
                found.add("wheel:cryptography/_rust.abi3.so")
            elif "/ossl-modules/" in path:
                found.add("debian-provider:" + base)
            elif base.startswith(("_ssl.", "_hashlib.")):
                found.add("python:" + base.split(".")[0])
            elif base.startswith("libpq.so"):
                found.add("debian:" + base)
        return sorted(found)

    checked = 0
    for path in sorted(glob.glob("/proc/[0-9]*/maps")):
        pid = path.split("/")[2]
        if int(pid) == os.getpid():
            continue
        try:
            with open(path) as fh:
                data = fh.read()
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            continue
        if "gunicorn" not in cmd:
            continue
        checked += 1
        out(f"pid {pid}", f"{cmd[:60]!r} maps {classify(data)}")
    check(checked >= 3, f"{checked} gunicorn processes inspected")
    import ssl  # noqa: F401  positive control: the same classification sees the Debian copy once loaded

    with open("/proc/self/maps") as fh:
        mine = classify(fh.read())
    out("control (this process after import ssl)", mine)
    check(any(m.startswith("debian:libssl") for m in mine), "control: libssl mapped after import ssl")


# --- scan ------------------------------------------------------------------------------------


def scan(report_path: str, sbom_path: str, control: bool = False) -> None:
    import json

    with open(report_path) as fh:
        report = json.load(fh)
    with open(sbom_path) as fh:
        sbom = json.load(fh)
    db = report.get("descriptor", {}).get("db", {})
    out(
        "scanner",
        f"{report.get('descriptor', {}).get('version')} database built "
        f"{db.get('built') or db.get('status', {}).get('built')}",
    )
    names = ("openssl", "libssl3t64", "openssl-provider-legacy")
    rows = []
    for m in report["matches"]:
        a, v = m["artifact"], m["vulnerability"]
        if a["name"] not in names:
            continue
        how = sorted(
            {f"{d.get('type')}:{(d.get('searchedBy') or {}).get('namespace', '-')}" for d in m.get("matchDetails", [])}
        )
        rows.append(
            (
                v["id"],
                v.get("severity"),
                a["name"],
                a["version"],
                a.get("type"),
                a.get("purl"),
                v.get("fix", {}).get("state"),
                ",".join(how),
            )
        )
    for r in sorted(rows):
        out("openssl match", " | ".join(str(x) for x in r))
    cve = sorted({(r[2], r[3], r[4]) for r in rows if r[0] == "CVE-2026-120664"})
    out("CVE-2026-120664 matched components", cve)
    matched = {(r[2], r[3]) for r in rows}
    comps = [c for c in sbom.get("components", []) if c.get("name") in names]
    for c in comps:
        n = sum(
            1 for r in rows if (r[2], r[3]) == (c["name"], c.get("version")) and (r[5] or "") == (c.get("purl") or "")
        )
        out(
            "sbom openssl component",
            f"{c['name']} {c.get('version')} purl={c.get('purl')} cpe={c.get('cpe')} matches={n}",
        )
    check(bool(comps), "the scanned SBOM has OpenSSL components")
    out("components with any match", sorted(matched))
    # Upstream (non-Debian) matches: how the scanner matched a generic OpenSSL component (CPE or package URL) and
    # with which affected-version constraint; with "control", the positive control must produce such matches.
    generic = []
    for m in report["matches"]:
        a, v = m["artifact"], m["vulnerability"]
        if a["name"] != "openssl" or a.get("type") == "deb":
            continue
        for d in m.get("matchDetails", []):
            by, found = d.get("searchedBy") or {}, d.get("found") or {}
            generic.append(
                (
                    v["id"],
                    v.get("severity"),
                    a["version"],
                    d.get("type"),
                    by.get("namespace") or found.get("namespace"),
                    ",".join(by.get("cpes") or found.get("cpes") or []),
                    found.get("versionConstraint"),
                )
            )
    out("generic openssl matches", len(generic))
    for g in sorted(generic):
        if g[0] == "CVE-2026-120664" or len(generic) <= 20:
            out("generic openssl match", " | ".join(str(x) for x in g))
    out("CVE-2026-120664 among generic matches", any(g[0] == "CVE-2026-120664" for g in generic))
    if control:
        check(bool(generic), "positive control: the generic OpenSSL component is matched by the scanner")


def main(argv: list[str]) -> int:
    if argv[1:] == ["image"]:
        out("machine", os.uname().machine)
        packages()
        versions()
        copies_and_dependants()
        python_paths()
        tls_validation()
    elif len(argv) in (4, 5) and argv[1] == "scan" and argv[4:] in ([], ["control"]):
        scan(argv[2], argv[3], control=argv[4:] == ["control"])
    elif argv[1:] == ["maps"]:
        maps()
    else:
        print(__doc__, file=sys.stderr)
        return 2
    print(f"{len(FAILURES)} failed check(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
