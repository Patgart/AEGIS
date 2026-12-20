# SPDX-License-Identifier: AGPL-3.0-only
"""K1 runtime-image probe commands (COORD-20261220-PO-010). Not product code.

State lives in two directories, mounted as separate volumes by run.sh:
  /run/aegis-k1   the key ring (directory 0700, one file per key, 0600; "current" names the key
                  that seals new secrets);
  /data           sealed synthetic TOTP secrets (stands in for the database rows).

Commands (each prints PASS/FAIL lines and exits 1 on any FAIL, or the stated code):
  report                 identity: cryptography version, wheel tags, bundled OpenSSL, licence
                         files and notices in the installed distributions, process principal
  init                   create the ring with one key
  seal <n>               seal n new synthetic secrets with the current key (appends)
  open                   open every sealed secret; exit 3 if the ring is missing or a key is absent
  rotate                 add a key and make it current (old key stays for opening)
  rewrap                 reseal every secret with the current key
  retire                 delete every key that no secret references
  inventory <out.json>   CycloneDX 1.6 fragment for the OpenSSL statically linked into the wheel
"""

from __future__ import annotations

import base64
import hashlib
import importlib.metadata as md
import json
import os
import secrets
import stat
import sys
from pathlib import Path

RING = Path("/run/aegis-k1")
DATA = Path("/data/sealed.json")
PURPOSE = b"aegis/identity/totp/v1"
fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}")


def kid_of(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:16]


def load_ring() -> tuple[dict[str, bytes], str]:
    from cryptography.exceptions import InvalidTag  # noqa: F401 - import proves the module loads

    keys = {}
    for p in sorted(RING.glob("*.key")):
        if stat.S_IMODE(p.stat().st_mode) & 0o077:
            raise PermissionError(f"{p.name} is readable by others")
        key = p.read_bytes()
        if len(key) != 32 or kid_of(key) != p.stem:
            raise ValueError(f"{p.name} is not a valid key")
        keys[p.stem] = key
    current = (RING / "current").read_text().strip()
    if current not in keys:
        raise KeyError("current key missing")
    return keys, current


def new_key() -> str:
    key = os.urandom(32)
    kid = kid_of(key)
    fd = os.open(RING / f"{kid}.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    tmp = RING / "current.tmp"
    tmp.write_text(kid)
    tmp.chmod(0o600)
    tmp.replace(RING / "current")
    return kid


def aad(account: str, kid: str) -> bytes:
    return PURPOSE + b"|" + account.encode() + b"|" + kid.encode()


def seal(keys: dict[str, bytes], kid: str, account: str, plaintext: bytes) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    ct = AESGCM(keys[kid]).encrypt(nonce, plaintext, aad(account, kid))
    return f"v1:{kid}:{base64.b64encode(nonce).decode()}:{base64.b64encode(ct).decode()}"


def open_(keys: dict[str, bytes], account: str, sealed: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    version, kid, n, ct = sealed.split(":")
    if version != "v1" or kid not in keys:
        raise KeyError("unknown key")
    return AESGCM(keys[kid]).decrypt(base64.b64decode(n), base64.b64decode(ct), aad(account, kid))


def rows() -> dict:
    return json.loads(DATA.read_text()) if DATA.exists() else {"rows": {}, "digests": {}}


def save(d: dict) -> None:
    tmp = DATA.with_suffix(".tmp")
    tmp.write_text(json.dumps(d))
    tmp.replace(DATA)


def openssl_identity() -> tuple[str, str]:
    from cryptography.hazmat.backends.openssl.backend import backend

    text = backend.openssl_version_text()  # e.g. "OpenSSL 4.1.1 1 Dec 2026"
    return text, text.split()[1]


def cmd_report() -> None:
    dist = md.distribution("cryptography")
    wheel = dist.read_text("WHEEL") or ""
    tags = [ln.split(": ", 1)[1] for ln in wheel.splitlines() if ln.startswith("Tag: ")]
    text, _ = openssl_identity()
    print(f"principal uid={os.getuid()} gid={os.getgid()} euid={os.geteuid()}")
    print(f"cryptography {dist.version}; wheel tags {tags}; bundled {text}; machine {os.uname().machine}")
    for name in ("cryptography", "cffi", "pycparser"):
        d = md.distribution(name)
        lic = d.metadata.get("License-Expression") or d.metadata.get("License") or "?"
        files = sorted(
            str(f)
            for f in (d.files or [])
            if "licen" in str(f).lower() or "notice" in str(f).lower() or "copying" in str(f).lower()
        )
        print(f"distribution {name} {d.version}: licence {lic}; licence/notice files {files}")
    so = [str(f) for f in (dist.files or []) if str(f).endswith(".so")]
    print(f"native modules in cryptography: {so}")
    check("runs as the non-root product principal", os.getuid() == 10001 and os.getgid() == 10001)
    check("binary wheel (no local build)", bool(tags) and "none-any" not in tags[0])


def cmd_init() -> None:
    RING.chmod(0o700)
    kid = new_key()
    mode = stat.S_IMODE((RING / f"{kid}.key").stat().st_mode)
    st = (RING / f"{kid}.key").stat()
    check(
        "key file created 0600 by the runtime principal",
        mode == 0o600 and st.st_uid == os.getuid(),
        f"{oct(mode)} uid {st.st_uid}",
    )
    check("ring directory 0700", stat.S_IMODE(RING.stat().st_mode) == 0o700)


def cmd_seal(n: int) -> None:
    keys, cur = load_ring()
    d = rows()
    start = len(d["rows"])
    for i in range(start, start + n):
        acct = f"acct-{i}"
        secret = secrets.token_bytes(20)
        d["rows"][acct] = seal(keys, cur, acct, secret)
        d["digests"][acct] = hashlib.sha256(secret).hexdigest()  # test oracle only, never in product
    save(d)
    check(f"sealed {n} secrets with key {cur}", True)


def cmd_open() -> int:
    try:
        keys, _ = load_ring()
    except (OSError, KeyError, ValueError) as exc:
        print(f"FAIL-CLOSED key ring unavailable: {type(exc).__name__}")
        return 3
    d = rows()
    good = 0
    errors: dict[str, int] = {}
    for acct, sealed in d["rows"].items():
        try:
            if hashlib.sha256(open_(keys, acct, sealed)).hexdigest() == d["digests"][acct]:
                good += 1
        except Exception as exc:  # fail closed per row, counted by error type
            errors[type(exc).__name__] = errors.get(type(exc).__name__, 0) + 1
    if errors:
        print(f"rows refused by error type: {errors}")
    used = sorted({s.split(":")[1] for s in d["rows"].values()})
    if good != len(d["rows"]):
        print(f"FAIL-CLOSED {len(d['rows']) - good} of {len(d['rows'])} rows did not open")
        return 3
    check(f"opened {good}/{len(d['rows'])} secrets", True, f"keys in ring {sorted(keys)}, keys referenced {used}")
    return 0


def cmd_rotate() -> None:
    _, old = load_ring()
    new = new_key()
    check("rotation added a key and made it current", new != old and new in load_ring()[0], f"{old} -> {new}")


def cmd_rewrap() -> None:
    keys, cur = load_ring()
    d = rows()
    for acct, sealed in d["rows"].items():
        d["rows"][acct] = seal(keys, cur, acct, open_(keys, acct, sealed))
    save(d)
    check("rewrapped every secret to the current key", {s.split(":")[1] for s in d["rows"].values()} == {cur})


def cmd_retire() -> None:
    keys, cur = load_ring()
    used = {s.split(":")[1] for s in rows()["rows"].values()} | {cur}
    gone = [k for k in keys if k not in used]
    for k in gone:
        (RING / f"{k}.key").unlink()
    check("retired unreferenced keys", True, f"removed {gone}")


def cmd_inventory(out: str) -> None:
    text, version = openssl_identity()
    dist = md.distribution("cryptography")
    so = next(str(f) for f in (dist.files or []) if str(f).endswith(".so"))
    location = str(Path(dist.locate_file(so)))
    frag = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "components": [
            {
                "bom-ref": f"k1-openssl-{version}",
                "type": "library",
                "name": "openssl",
                "version": version,
                "purl": f"pkg:generic/openssl@{version}",
                "cpe": f"cpe:2.3:a:openssl:openssl:{version}:*:*:*:*:*:*:*",
                "licenses": [{"license": {"id": "Apache-2.0"}}],
                "properties": [
                    {"name": "aegis:inventory:source", "value": "runtime: cryptography backend.openssl_version_text()"},
                    {"name": "aegis:inventory:version-text", "value": text},
                    {"name": "aegis:inventory:location", "value": location},
                    {"name": "aegis:inventory:bundled-by", "value": f"pkg:pypi/cryptography@{dist.version}"},
                ],
            }
        ],
    }
    Path(out).write_text(json.dumps(frag, indent=1))
    check("OpenSSL inventory fragment written", True, f"openssl {version} at {location}")


def main() -> int:
    a = sys.argv[1:]
    simple = {"report": cmd_report, "init": cmd_init, "rotate": cmd_rotate, "rewrap": cmd_rewrap, "retire": cmd_retire}
    if len(a) == 1 and a[0] == "open":
        return cmd_open()
    if len(a) == 1 and a[0] in simple:
        simple[a[0]]()
    elif len(a) == 2 and a[0] == "seal":
        cmd_seal(int(a[1]))
    elif len(a) == 2 and a[0] == "inventory":
        cmd_inventory(a[1])
    else:
        print(__doc__)
        return 2
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
