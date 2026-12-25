#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit component record of the K1 cryptography wheel and the OpenSSL it bundles (C-15i).

COORD-20261222-PO-014 (DEC-029, DR-19), corrected for F-069 (COORD-20261222-PO-017). The
cryptography wheel links OpenSSL statically into its native module; Syft catalogues the wheel
(pkg:pypi/cryptography) but not the OpenSSL inside it. This tool records that OpenSSL as an
explicit CycloneDX 1.6 component with a dependency relationship from the wheel, ships the record
in the image as /app/k1.cdx.json, and lets the deployment suite merge it into the image SBOM and
prove that the scanner assesses exactly that component. Standard library only. Every command
exits 1 on any failed check (fail closed); usage errors exit 64.

Every command that reads a record first validates it. A record is valid only if all hold:
  * exactly two components (cryptography, openssl) and the edge cryptography -> openssl;
  * wheel: package URL pkg:pypi/cryptography@<version>, bom-ref k1:<purl>; the file name is
    cryptography-<version>-<tags>.whl and its tag set equals the recorded tags; the wheel-sha256
    property is 64 hex digits and equals the single CycloneDX SHA-256 hash;
  * OpenSSL: version equals the version in the recorded version text; package URL, CPE and
    bom-ref are exactly the canonical ones for that version; bundled-by names the wheel;
  * trusted evidence (every command except generate and observe, which run in the image):
    backend/uv.lock lists that file name with that SHA-256 for cryptography at that version, and
    the DR-19 approved requirements (backend/identity_tests/k1-requirements.txt) admit the hash.
    AEGIS_K1_LOCK and AEGIS_K1_APPROVED name other files (tests only).

  generate <wheels dir> <requirements.lock> <out.json>
      Build stage, with the image's own interpreter after the hash-locked install: exactly one
      cryptography wheel at the installed version, admitted by the exported lock, whose native
      module is byte-identical to the installed one; writes the record from the loaded module.
  observe <record.json>
      Inside the built image: structural validation, then every recorded value must equal what
      the installed distribution and the loaded module report; prints the system OpenSSL.
  validate <record.json>
      Structural and trusted-evidence validation only.
  wheel <record.json> <wheels dir>
      Host: the recorded wheel file in the build context has the recorded SHA-256, and its
      native module has the recorded native-module SHA-256 (binds the wheel to the loaded module).
  merge <image.cdx.json> <record.json> <out.cdx.json>
      Exactly one pkg:pypi/cryptography component at the recorded version in the image SBOM and
      no component with the OpenSSL identifiers yet; adds the OpenSSL component and the edge.
  included <sbom.cdx.json> <record.json>
      The SBOM carries the recorded OpenSSL component unchanged and canonical, once, no other
      component with its package URL or CPE, one cryptography component and the edge.
  control <sbom.cdx.json> <out.cdx.json> [unrecognised]
      Positive scanner control: the SBOM's K1 OpenSSL component must already carry its canonical
      identifiers (nothing is repaired); the copy changes only the version inside them to 3.0.0
      (published advisories). With "unrecognised" the copy drops CPE and package URL.
  scanned <control.cdx.json> <control.grype.json>
      The scanner matched that control component itself: a match counts only if its artifact has
      the component's name, version and package URL and lists the component's CPE.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

import tomllib

DIST = "cryptography"
CONTROL_VERSION = "3.0.0"
P = "aegis:k1:"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
OSSL_VERSION = re.compile(r"^\d+\.\d+\.\d+[a-z]?$")
fails = 0


def check(name: str, ok: bool, detail: str = "") -> bool:
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}")
    return ok


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ossl_purl(version: str) -> str:
    return f"pkg:generic/openssl@{version}"


def ossl_cpe(version: str) -> str:
    return f"cpe:2.3:a:openssl:openssl:{version}:*:*:*:*:*:*:*"


def wheel_tags(filename: str, version: str) -> set[str] | None:
    """Expanded tag set of cryptography-<version>-<py>-<abi>-<plat>.whl, or None."""
    m = re.fullmatch(rf"{DIST}-{re.escape(version)}-([^-]+)-([^-]+)-([^-]+)\.whl", filename)
    if not m:
        return None
    return {f"{p}-{a}-{q}" for p in m[1].split(".") for a in m[2].split(".") for q in m[3].split(".")}


def lock_hashes(lock: str, name: str, version: str) -> set[str]:
    """SHA-256 hashes an exported or hand-written requirements file admits for name==version."""
    m = re.search(rf"^{re.escape(name)}=={re.escape(version)}\b(.*?)(?=^\S|\Z)", lock, re.M | re.S)
    return set(re.findall(r"--hash=sha256:([0-9a-f]{64})", m.group(1))) if m else set()


def uv_lock_wheels(path: Path, version: str) -> dict[str, str]:
    """File name -> SHA-256 of the cryptography wheels uv.lock lists at that version."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for pkg in data.get("package", []):
        if pkg.get("name") == DIST and pkg.get("version") == version:
            for w in pkg.get("wheels", []):
                out[w["url"].rsplit("/", 1)[-1]] = w["hash"].removeprefix("sha256:")
    return out


def live() -> dict[str, str]:
    """Values derived from the installed distribution and the loaded module."""
    import importlib.metadata as md
    import platform

    from cryptography.hazmat.backends.openssl.backend import backend

    dist = md.distribution(DIST)
    wheel = dist.read_text("WHEEL") or ""
    tags = [ln.split(": ", 1)[1] for ln in wheel.splitlines() if ln.startswith("Tag: ")]
    native = [f for f in (dist.files or []) if str(f).endswith(".so")]
    if len(native) != 1:
        raise SystemExit(f"FAIL expected one native module in {DIST}, found {[str(f) for f in native]}")
    so = Path(str(dist.locate_file(native[0])))
    text = backend.openssl_version_text()
    return {
        "version": dist.version,
        "tags": ",".join(tags),
        "machine": platform.machine(),
        "native-module": str(so),
        "native-module-member": str(native[0]),
        "native-module-sha256": sha256(so),
        "openssl-version-text": text,
        "openssl-version": text.split()[1],
    }


def props(component: dict) -> dict[str, str]:
    return {
        p["name"][len(P) :]: p["value"]
        for p in component.get("properties", [])
        if isinstance(p, dict) and str(p.get("name", "")).startswith(P)
    }


def parts(record: dict) -> tuple[dict, dict] | None:
    comps = record.get("components", [])
    wheel = [c for c in comps if c.get("name") == DIST]
    ossl = [c for c in comps if c.get("name") == "openssl"]
    ok = len(wheel) == 1 and len(ossl) == 1 and len(comps) == 2
    if not check("record holds exactly the cryptography and openssl components", ok):
        return None
    return wheel[0], ossl[0]


def canonical_ossl(c: dict, what: str) -> bool:
    """The OpenSSL component carries exactly the identifiers the scanner needs for its version."""
    v = str(c.get("version", ""))
    ok = check(f"{what}: OpenSSL version is a release version", bool(OSSL_VERSION.match(v)), v)
    ok &= check(f"{what}: OpenSSL package URL is canonical", c.get("purl") == ossl_purl(v), str(c.get("purl")))
    ok &= check(f"{what}: OpenSSL CPE is canonical", c.get("cpe") == ossl_cpe(v), str(c.get("cpe")))
    ok &= check(f"{what}: OpenSSL bom-ref is canonical", c.get("bom-ref") == f"k1:openssl@{v}", str(c.get("bom-ref")))
    return ok


def validate(record: dict, *, trusted: bool = True) -> tuple[dict, dict] | None:
    got = parts(record)
    if got is None:
        return None
    wheel, ossl = got
    before = fails
    ver = str(wheel.get("version", ""))
    wp, op = props(wheel), props(ossl)
    purl = f"pkg:pypi/{DIST}@{ver}"
    check("wheel package URL", wheel.get("purl") == purl, str(wheel.get("purl")))
    check("wheel bom-ref", wheel.get("bom-ref") == f"k1:{purl}", str(wheel.get("bom-ref")))
    for key in ("wheel", "wheel-sha256", "tags", "machine", "native-module", "native-module-sha256"):
        check(f"wheel property {key} present", bool(wp.get(key)))
    digest = wp.get("wheel-sha256", "")
    check("wheel-sha256 is a SHA-256", bool(HEX64.match(digest)), digest)
    check("native-module-sha256 is a SHA-256", bool(HEX64.match(wp.get("native-module-sha256", ""))))
    check(
        "CycloneDX hash is exactly the wheel SHA-256",
        wheel.get("hashes") == [{"alg": "SHA-256", "content": digest}],
        json.dumps(wheel.get("hashes")),
    )
    tags = wheel_tags(wp.get("wheel", ""), ver)
    check(
        "wheel file name names this version and the recorded tags",
        tags is not None and tags == set(wp.get("tags", "").split(",")),
        wp.get("wheel", ""),
    )
    text = op.get("version-text", "")
    words = text.split()
    check(
        "OpenSSL version equals the recorded version text",
        len(words) > 1 and words[0] == "OpenSSL" and words[1] == ossl.get("version"),
        text,
    )
    canonical_ossl(ossl, "record")
    check("OpenSSL bundled-by names the wheel", op.get("bundled-by") == purl, op.get("bundled-by", ""))
    deps = {d.get("ref"): d.get("dependsOn") for d in record.get("dependencies", [])}
    check("record edge cryptography -> openssl", deps.get(wheel.get("bom-ref")) == [ossl.get("bom-ref")])
    if trusted:
        repo = Path(__file__).resolve().parents[2]  # deploy/release/ in a checkout
        lock = Path(os.environ.get("AEGIS_K1_LOCK") or repo / "backend/uv.lock")
        approved = Path(os.environ.get("AEGIS_K1_APPROVED") or repo / "backend/identity_tests/k1-requirements.txt")
        listed = uv_lock_wheels(lock, ver).get(wp.get("wheel", ""), "absent")
        check("uv.lock lists the recorded wheel file with the recorded SHA-256", listed == digest, listed)
        admitted = lock_hashes(approved.read_text(encoding="utf-8"), DIST, ver)
        check("DR-19 approved requirements admit the wheel SHA-256", digest in admitted, approved.name)
    return (wheel, ossl) if fails == before else None


def load(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def cmd_generate(wheels: str, lockfile: str, out: str) -> None:
    v = live()
    found = sorted(Path(wheels).glob(f"{DIST}-{v['version']}-*.whl"))
    names = str([f.name for f in found])
    if not check("exactly one cryptography wheel at the installed version", len(found) == 1, names):
        return
    wheel = found[0]
    digest = sha256(wheel)
    allowed = lock_hashes(Path(lockfile).read_text(encoding="utf-8"), DIST, v["version"])
    check("wheel SHA-256 is admitted by the hash-locked requirements", digest in allowed, f"{wheel.name} {digest}")
    with zipfile.ZipFile(wheel) as z:
        member = hashlib.sha256(z.read(v["native-module-member"])).hexdigest()
    check("installed native module is the wheel's", member == v["native-module-sha256"], member)
    ov = v["openssl-version"]
    wheel_ref = f"k1:pkg:pypi/{DIST}@{v['version']}"
    ossl_ref = f"k1:openssl@{ov}"
    record = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {
            "properties": [
                {"name": f"{P}source", "value": "deploy/release/k1-inventory.py generate (image build stage)"},
                {"name": f"{P}approval", "value": "DR-19 (COORD-20261221-PO-002), COORD-20261222-PO-014"},
            ]
        },
        "components": [
            {
                "bom-ref": wheel_ref,
                "type": "library",
                "name": DIST,
                "version": v["version"],
                "purl": f"pkg:pypi/{DIST}@{v['version']}",
                "hashes": [{"alg": "SHA-256", "content": digest}],
                "licenses": [{"expression": "Apache-2.0 OR BSD-3-Clause"}],
                "properties": [
                    {"name": f"{P}wheel", "value": wheel.name},
                    {"name": f"{P}wheel-sha256", "value": digest},
                    {"name": f"{P}tags", "value": v["tags"]},
                    {"name": f"{P}machine", "value": v["machine"]},
                    {"name": f"{P}native-module", "value": v["native-module"]},
                    {"name": f"{P}native-module-sha256", "value": v["native-module-sha256"]},
                ],
            },
            {
                "bom-ref": ossl_ref,
                "type": "library",
                "name": "openssl",
                "version": ov,
                "purl": ossl_purl(ov),
                "cpe": ossl_cpe(ov),
                "licenses": [{"license": {"id": "Apache-2.0"}}],
                "properties": [
                    {"name": f"{P}version-text", "value": v["openssl-version-text"]},
                    {"name": f"{P}linkage", "value": f"static, inside {v['native-module']}"},
                    {"name": f"{P}bundled-by", "value": f"pkg:pypi/{DIST}@{v['version']}"},
                ],
            },
        ],
        "dependencies": [{"ref": wheel_ref, "dependsOn": [ossl_ref]}, {"ref": ossl_ref, "dependsOn": []}],
    }
    if fails:
        return
    validate(record, trusted=False)
    if not fails:
        Path(out).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        print(f"record {out}: {wheel.name} sha256 {digest}; bundled {v['openssl-version-text']}; {v['machine']}")


def cmd_observe(path: str) -> None:
    import ssl

    got = validate(load(path), trusted=False)
    if got is None:
        return
    wheel, ossl = got
    wp, op = props(wheel), props(ossl)
    v = live()
    check("cryptography version", wheel["version"] == v["version"], v["version"])
    for key in ("tags", "machine", "native-module", "native-module-sha256"):
        check(f"wheel {key}", wp.get(key) == v[key], v[key])
    check("bundled OpenSSL version", ossl["version"] == v["openssl-version"], v["openssl-version-text"])
    check("bundled OpenSSL version text", op.get("version-text") == v["openssl-version-text"])
    print(f"wheel {wp.get('wheel')} sha256 {wp.get('wheel-sha256')}")
    print(f"system OpenSSL (Python ssl module, Debian libssl; not the K1 component): {ssl.OPENSSL_VERSION}")
    print(f"process uid={os.getuid()} gid={os.getgid()}")


def cmd_validate(path: str) -> None:
    validate(load(path))


def cmd_wheel(path: str, wheels: str) -> None:
    got = validate(load(path))
    if got is None:
        return
    wp = props(got[0])
    f = Path(wheels) / wp["wheel"]
    if not check("recorded wheel file is in the build context", f.is_file(), str(f)):
        return
    digest = sha256(f)
    check("wheel file SHA-256 equals the record", digest == wp["wheel-sha256"], digest)
    rel = wp["native-module"].split("site-packages/", 1)[-1]
    with zipfile.ZipFile(f) as z:
        member = hashlib.sha256(z.read(rel)).hexdigest() if rel in z.namelist() else "absent"
    check("wheel's native module equals the recorded (loaded) module", member == wp["native-module-sha256"], member)


def dependency_targets(sbom: dict, ref: str) -> list[str]:
    return [t for d in sbom.get("dependencies", []) if d.get("ref") == ref for t in d.get("dependsOn", [])]


def catalogued_wheels(sbom: dict) -> list[dict]:
    want = f"pkg:pypi/{DIST}@"
    return [c for c in sbom.get("components", []) if str(c.get("purl", "")).split("?")[0].startswith(want)]


def cmd_merge(image: str, rec: str, out: str) -> None:
    got = validate(load(rec))
    if got is None:
        return
    wheel, ossl = got
    sbom = load(image)
    comps = sbom.get("components", [])
    syft = catalogued_wheels(sbom)
    purls = str([c.get("purl") for c in syft])
    if not check("one cryptography component catalogued in the image SBOM", len(syft) == 1, purls):
        return
    check(
        "catalogued cryptography version matches the record",
        syft[0].get("version") == wheel["version"],
        f"{syft[0].get('version')} vs {wheel['version']}",
    )
    clash = [
        c
        for c in comps
        if c.get("bom-ref") == ossl["bom-ref"] or c.get("purl") == ossl["purl"] or c.get("cpe") == ossl["cpe"]
    ]
    check("image SBOM has no component with the OpenSSL bom-ref, package URL or CPE yet", not clash)
    if fails:
        return
    merged = copy.deepcopy(sbom)
    merged["components"].append(copy.deepcopy(ossl))
    deps = merged.setdefault("dependencies", [])
    ref = syft[0]["bom-ref"]
    entry = next((d for d in deps if d.get("ref") == ref), None)
    if entry is None:
        entry = {"ref": ref, "dependsOn": []}
        deps.append(entry)
    entry.setdefault("dependsOn", []).append(ossl["bom-ref"])
    deps.append({"ref": ossl["bom-ref"], "dependsOn": []})
    Path(out).write_text(json.dumps(merged), encoding="utf-8")
    print(f"merged {ossl['name']} {ossl['version']} into {out}; {ref} dependsOn {ossl['bom-ref']}")


def cmd_included(path: str, rec: str) -> None:
    got = validate(load(rec))
    if got is None:
        return
    wheel, ossl = got
    sbom = load(path)
    comps = sbom.get("components", [])
    found = [c for c in comps if c.get("bom-ref") == ossl["bom-ref"]]
    check("recorded OpenSSL component present once and unchanged", found == [ossl], f"{len(found)} found")
    if found:
        canonical_ossl(found[0], "SBOM")
    same_id = [c for c in comps if c.get("purl") == ossl["purl"] or c.get("cpe") == ossl["cpe"]]
    check("no other component claims the OpenSSL package URL or CPE", len(same_id) == 1, f"{len(same_id)} found")
    syft = [c for c in catalogued_wheels(sbom) if c.get("version") == wheel["version"]]
    check("cryptography component present once at the recorded version", len(syft) == 1)
    if syft:
        check("dependency cryptography -> OpenSSL", ossl["bom-ref"] in dependency_targets(sbom, syft[0]["bom-ref"]))


def k1_component(sbom: dict) -> dict | None:
    hits = [c for c in sbom.get("components", []) if str(c.get("bom-ref", "")).startswith("k1:openssl@")]
    return hits[0] if check("SBOM carries one K1 OpenSSL component", len(hits) == 1, str(len(hits))) else None


def cmd_control(path: str, out: str, mode: str = "") -> None:
    sbom = load(path)
    c = k1_component(sbom)
    if c is None or not canonical_ossl(c, "control source"):
        return
    old = c["version"]
    c["version"] = CONTROL_VERSION
    c["purl"] = c["purl"].replace(f"@{old}", f"@{CONTROL_VERSION}")
    c["cpe"] = c["cpe"].replace(f":{old}:", f":{CONTROL_VERSION}:")
    c["bom-ref"] = c["bom-ref"].replace(f"@{old}", f"@{CONTROL_VERSION}")
    for d in sbom.get("dependencies", []):
        if d.get("ref") == f"k1:openssl@{old}":
            d["ref"] = c["bom-ref"]
        d["dependsOn"] = [c["bom-ref"] if t == f"k1:openssl@{old}" else t for t in d.get("dependsOn", [])]
    if not canonical_ossl(c, "control"):  # the substitution must yield the canonical form again
        return
    if mode == "unrecognised":
        del c["cpe"], c["purl"]
    Path(out).write_text(json.dumps(sbom), encoding="utf-8")
    print(f"control {out}: openssl {CONTROL_VERSION}{' without CPE and package URL' if mode else ''}")


def cmd_scanned(control: str, scan_path: str) -> None:
    c = k1_component(load(control))
    if c is None or not canonical_ossl(c, "control"):
        return
    scan = load(scan_path)
    named = [m for m in scan.get("matches", []) if m["artifact"].get("name") == "openssl"]
    mine = [
        m
        for m in named
        if m["artifact"].get("version") == c["version"]
        and m["artifact"].get("purl") == c["purl"]
        and c["cpe"] in (m["artifact"].get("cpes") or [])
    ]
    ids = sorted({(m["vulnerability"]["id"], m["vulnerability"]["severity"]) for m in mine})
    check(
        "scanner matched the control component itself (name, version, package URL, CPE)",
        bool(mine),
        f"{len(mine)} matches {ids[:8]}; {len(named) - len(mine)} other openssl matches not counted",
    )


def main() -> int:
    a = sys.argv[1:]
    cmds = {
        "generate": (cmd_generate, 3, 3),
        "observe": (cmd_observe, 1, 1),
        "validate": (cmd_validate, 1, 1),
        "wheel": (cmd_wheel, 2, 2),
        "merge": (cmd_merge, 3, 3),
        "included": (cmd_included, 2, 2),
        "control": (cmd_control, 2, 3),
        "scanned": (cmd_scanned, 2, 2),
    }
    if not a or a[0] not in cmds or not cmds[a[0]][1] <= len(a) - 1 <= cmds[a[0]][2]:
        print(__doc__, file=sys.stderr)
        return 64
    if a[0] == "control" and len(a) == 4 and a[3] != "unrecognised":
        return 64
    try:
        cmds[a[0]][0](*a[1:])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as exc:
        check("input readable and well-formed", False, f"{type(exc).__name__}: {exc}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
