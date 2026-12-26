# SPDX-License-Identifier: AGPL-3.0-only
"""F-105 (COORD-20261226-PO-003, DEC-084): runtime applicability evidence for the SQLite and
Kerberos High matches of the app image, run INSIDE a running app container of the exact image
(`docker exec -i <app> python -I -B - <mode> ... < applicability-probe.py`). Standard library only.

Modes (each prints its evidence and exits 1 on any failed expectation):

  kdb <package=version>...   CVE-2026-144715 is in MIT krb5's KDB (KDC and kadmind database code).
                             For each named Debian package of the krb5 source: the installed version
                             is exactly the one given; its dpkg file list has no KDB, KDC or kadmin
                             path; no shared object it ships exports a KDB or kadm5 symbol (ELF
                             dynamic symbol table, defined symbols only). The image holds no KDB
                             library, KDC, kadmind or KDB tool anywhere, and no krb5.conf, keytab or
                             KRB5 variable. Positive controls: the same symbol reader finds the client
                             entry points (krb5_init_context, gss_init_sec_context) and the same
                             filesystem walk finds libkrb5.so.3.
  sqlite <version>           CVE-2026-159452 is in SQLite's FTS5 (fts5PoslistFilterCallback): the
                             installed libsqlite3-0 is exactly <version>; no gunicorn process maps
                             libsqlite3 or the _sqlite3 extension and none has an open SQLite file.
                             Positive control: this probe's own process loads the same library on
                             `import sqlite3`, sees it mapped, and the library reports ENABLE_FTS5,
                             so the vulnerable code is present on disk and the check can see it.
"""

import contextlib
import glob
import os
import struct
import sys

FAILED = []
KDB_PREFIXES = ("krb5_db_", "krb5_dbe_", "krb5_dbekd_", "kdb_", "ulog_", "kadm5_", "krb5_ldap_")
KDB_FILES = (
    "libkdb5.so",
    "libkadm5srv",
    "libkadm5clnt",
    "libkdb_ldap",
    "krb5kdc",
    "kadmind",
    "kdb5_util",
    "kdb5_ldap_util",
    "kadmin.local",
    "kprop",
    "kpropd",
    "kproplog",
    "db2.so",
)


def expect(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILED.append(label)


def dpkg_status():
    """{package: version} of installed packages, from the dpkg database itself."""
    out, pkg, ver, ok = {}, None, None, False
    with open("/var/lib/dpkg/status", encoding="utf-8", errors="replace") as fh:
        for line in [*fh, "\n"]:
            if line.startswith("Package: "):
                pkg = line.split(": ", 1)[1].strip()
            elif line.startswith("Version: "):
                ver = line.split(": ", 1)[1].strip()
            elif line.startswith("Status: "):
                ok = line.split(": ", 1)[1].strip() == "install ok installed"
            elif not line.strip():
                if pkg and ok:
                    out[pkg] = ver
                pkg, ver, ok = None, None, False
    return out


def dpkg_files(pkg):
    lists = glob.glob(f"/var/lib/dpkg/info/{pkg}.list") + glob.glob(f"/var/lib/dpkg/info/{pkg}:*.list")
    if len(lists) != 1:
        return None
    with open(lists[0], encoding="utf-8", errors="replace") as fh:
        return [s.strip() for s in fh if s.strip()]


def exported(path):
    """Defined symbols of an ELF shared object's dynamic symbol table (64-bit, little endian)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("not a 64-bit little-endian ELF file")
    (shoff,) = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
    names = set()
    for _, kind, _, _, off, size, link, _, _, entsize in sections:
        if kind != 11:  # SHT_DYNSYM
            continue
        stroff, strsize = sections[link][4], sections[link][5]
        strtab = data[stroff : stroff + strsize]
        for j in range(size // entsize):
            st_name, st_info, _, st_shndx = struct.unpack_from("<IBBH", data, off + j * entsize)
            if st_shndx == 0 or st_info >> 4 == 0:  # undefined or local
                continue
            end = strtab.index(b"\0", st_name)
            names.add(strtab[st_name:end].decode(errors="replace").split("@")[0])
    return names


def walk(match):
    hits = []
    for root, dirs, files in os.walk("/", onerror=None):
        if root.startswith(("/proc", "/sys", "/dev")):
            dirs[:] = []
            continue
        for name in files + dirs:
            p = os.path.join(root, name)
            if match(p, name):
                hits.append(p)
    return sorted(hits)


def kdb(specs):
    installed = dpkg_status()
    seen_client = set()
    for spec in specs:
        pkg, _, want = spec.partition("=")
        expect(f"{pkg} installed at exactly {want}", installed.get(pkg) == want, installed.get(pkg))
        files = dpkg_files(pkg)
        expect(f"{pkg}: dpkg file list present", files is not None)
        files = files or []
        bad = [f for f in files if any(k in f for k in ("kdb", "kadm", "krb5kdc", "kprop"))]
        expect(f"{pkg}: no KDB, KDC or kadmin path among its {len(files)} files", not bad, bad)
        for f in files:
            if ".so" not in os.path.basename(f) or os.path.islink(f) or not os.path.isfile(f):
                continue
            syms = exported(f)
            kdbsyms = sorted(s for s in syms if s.startswith(KDB_PREFIXES))
            print(f"  {f}: {len(syms)} exported symbols")
            expect(f"{f}: exports no KDB or kadm5 symbol", not kdbsyms, kdbsyms[:10])
            seen_client |= syms & {"krb5_init_context", "gss_init_sec_context", "krb5_c_encrypt", "krb5int_mutex_alloc"}
    for sym in ("krb5_init_context", "gss_init_sec_context", "krb5_c_encrypt", "krb5int_mutex_alloc"):
        expect(f"positive control: the symbol reader finds the client entry point {sym}", sym in seen_client)
    found = walk(lambda p, n: n.startswith(KDB_FILES) or p.endswith("/krb5/plugins/kdb") or n == "libkrb5.so.3")
    kdbfiles = [p for p in found if not p.endswith("/libkrb5.so.3")]
    print("  filesystem walk:", found)
    expect("no KDB library, KDC, kadmind or KDB tool anywhere in the image", not kdbfiles, kdbfiles)
    expect("positive control: the same walk finds libkrb5.so.3", any(p.endswith("/libkrb5.so.3") for p in found))
    for p in ("/etc/krb5.conf", "/etc/krb5.keytab", "/etc/krb5kdc"):
        expect(f"no {p}", not os.path.lexists(p))
    env = sorted(k for k in os.environ if k.startswith("KRB5"))
    expect("no KRB5* variable in this process's environment", not env, env)


def gunicorn():
    procs = []
    for maps in sorted(glob.glob("/proc/[0-9]*/maps")):
        pid = maps.split("/")[2]
        if int(pid) == os.getpid():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\0", b" ").decode(errors="replace").strip()
            with open(maps) as fh:
                mapped = {line.split()[-1] for line in fh if len(line.split()) >= 6}
            fds = []
            for fd in glob.glob(f"/proc/{pid}/fd/*"):
                with contextlib.suppress(OSError):
                    fds.append(os.readlink(fd))
        except OSError:
            continue
        if "gunicorn" in cmd:
            procs.append((pid, cmd, mapped, fds))
    return procs


def sqlite(want):
    installed = dpkg_status()
    expect(
        f"libsqlite3-0 installed at exactly {want}",
        installed.get("libsqlite3-0") == want,
        installed.get("libsqlite3-0"),
    )
    procs = gunicorn()
    expect("at least three gunicorn processes (master and workers) found", len(procs) >= 3, len(procs))
    for pid, cmd, mapped, fds in procs:
        libs = sorted(m for m in mapped if "sqlite" in m)
        krb = sorted(os.path.basename(m) for m in mapped if "krb5" in m or "k5crypto" in m)
        files = sorted(f for f in fds if f.endswith((".sqlite3", ".sqlite", ".db", "-journal", "-wal")))
        print(f"  pid {pid} ({cmd[:60]}): sqlite objects {libs}, krb5 objects {krb}, sqlite-like files {files}")
        expect(f"pid {pid}: libsqlite3 and _sqlite3 not mapped", not libs, libs)
        expect(f"pid {pid}: no open SQLite database file", not files, files)
    import sqlite3  # positive control: only now, in this probe process

    with open(f"/proc/{os.getpid()}/maps") as fh:
        own = sorted({line.split()[-1] for line in fh if "sqlite" in line})
    print("  probe process after import sqlite3:", own)
    expect("positive control: the probe process maps libsqlite3 after import", any("libsqlite3" in m for m in own))
    con = sqlite3.connect(":memory:")
    opts = [r[0] for r in con.execute("pragma compile_options")]
    version = con.execute("select sqlite_version()").fetchone()[0]
    print("  library", version, "FTS5" if "ENABLE_FTS5" in opts else "no FTS5")
    expect("positive control: the library on disk has FTS5 (the affected component exists)", "ENABLE_FTS5" in opts)
    expect(f"the loaded library is {want.split('-')[0]}", want.startswith(version + "-"), version)


def main(argv):
    if len(argv) >= 3 and argv[1] == "kdb":
        kdb(argv[2:])
    elif len(argv) == 3 and argv[1] == "sqlite":
        sqlite(argv[2])
    else:
        raise SystemExit(__doc__)
    print(f"applicability {argv[1]}: {'FAILED ' + str(len(FAILED)) if FAILED else 'all expectations met'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
