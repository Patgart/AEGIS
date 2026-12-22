#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit component record of the K1 cryptography wheel and the OpenSSL it bundles (C-15i).

COORD-20261222-PO-014 (DEC-029, DR-19). The cryptography wheel links OpenSSL statically into its
native module; Syft catalogues the wheel (pkg:pypi/cryptography) but not the OpenSSL inside it
(K1 image probe, COORD-20261220-PO-010). This tool records that OpenSSL as an explicit CycloneDX
1.6 component with a dependency relationship from the wheel, ships the record in the image as
/app/k1.cdx.json, and lets the deployment suite merge it into the image SBOM and prove that the
scanner assesses it. Standard library only. Every command exits 1 on any failed check.

  generate <wheels dir> <requirements.lock> <out.json>
      Build stage, run with the image's own interpreter after the hash-locked install. Requires
      exactly one cryptography wheel in <wheels dir> whose SHA-256 is one of the lock's hashes for
      the installed version, reads the bundled OpenSSL from the loaded module and writes the record
      (wheel file name and SHA-256, wheel tags, machine, native-module SHA-256, OpenSSL version text).
  observe <record.json>
      Inside the built image (as its runtime principal): re-derives every recorded value from the
      installed distribution and the loaded module and compares; prints the system OpenSSL that
      the interpreter's ssl module links (Debian libssl) separately.
  merge <image.cdx.json> <record.json> <out.cdx.json>
      Requires exactly one pkg:pypi/cryptography component in the image SBOM at the recorded
      version, adds the OpenSSL component and a dependency entry from that cryptography component
      to it. Fails on a missing, duplicated or inconsistent component.
  included <sbom.cdx.json> <record.json>
      The SBOM carries the recorded OpenSSL component unchanged and the dependency relationship.
  control <sbom.cdx.json> <out.cdx.json> [unrecognised]
      Positive scanner control: a copy whose OpenSSL component is version 3.0.0 (published
      advisories). With "unrecognised" the component also loses its CPE and package URL.
  scanned <control.grype.json>
      The scanner matched the control's OpenSSL component (it consumed the explicit inventory).
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sys
from pathlib import Path

DIST = "cryptography"
CONTROL_VERSION = "3.0.0"
P = "aegis:k1:"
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


def lock_hashes(lock: str, name: str, version: str) -> set[str]:
    """SHA-256 hashes the exported requirements file admits for name==version."""
    m = re.search(rf"^{re.escape(name)}=={re.escape(version)}\b(.*?)(?=^\S|\Z)", lock, re.M | re.S)
    return set(re.findall(r"--hash=sha256:([0-9a-f]{64})", m.group(1))) if m else set()


def live() -> dict[str, str]:
    """Values derived from the installed distribution and the loaded module."""
    import importlib.metadata as md
    import platform

    from cryptography.hazmat.backends.openssl.backend import backend

    dist = md.distribution(DIST)
    tags = [ln.split(": ", 1)[1] for ln in (dist.read_text("WHEEL") or "").splitlines() if ln.startswith("Tag: ")]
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
        "native-module-sha256": sha256(so),
        "openssl-version-text": text,
        "openssl-version": text.split()[1],
    }


def props(component: dict) -> dict[str, str]:
    return {p["name"][len(P) :]: p["value"] for p in component.get("properties", []) if p["name"].startswith(P)}


def record_parts(record: dict) -> tuple[dict, dict]:
    comps = record.get("components", [])
    wheel = [c for c in comps if c.get("purl", "").startswith(f"pkg:pypi/{DIST}@")]
    ossl = [c for c in comps if c.get("name") == "openssl"]
    if len(wheel) != 1 or len(ossl) != 1 or len(comps) != 2:
        raise SystemExit("FAIL record must hold exactly the cryptography and openssl components")
    return wheel[0], ossl[0]


def cmd_generate(wheels: str, lockfile: str, out: str) -> None:
    v = live()
    found = sorted(Path(wheels).glob(f"{DIST}-{v['version']}-*.whl"))
    if not check(
        "exactly one cryptography wheel at the installed version", len(found) == 1, str([f.name for f in found])
    ):
        return
    wheel = found[0]
    digest = sha256(wheel)
    allowed = lock_hashes(Path(lockfile).read_text(encoding="utf-8"), DIST, v["version"])
    check("wheel SHA-256 is admitted by the hash-locked requirements", digest in allowed, f"{wheel.name} {digest}")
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
                "purl": f"pkg:generic/openssl@{ov}",
                "cpe": f"cpe:2.3:a:openssl:openssl:{ov}:*:*:*:*:*:*:*",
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
    if not fails:
        Path(out).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
        print(f"record {out}: {wheel.name} sha256 {digest}; bundled {v['openssl-version-text']}; {v['machine']}")


def cmd_observe(path: str) -> None:
    import ssl

    record = json.loads(Path(path).read_text(encoding="utf-8"))
    wheel, ossl = record_parts(record)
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


def dependency_targets(sbom: dict, ref: str) -> list[str]:
    return [t for d in sbom.get("dependencies", []) if d.get("ref") == ref for t in d.get("dependsOn", [])]


def cmd_merge(image: str, rec: str, out: str) -> None:
    sbom = json.loads(Path(image).read_text(encoding="utf-8"))
    wheel, ossl = record_parts(json.loads(Path(rec).read_text(encoding="utf-8")))
    comps = sbom.get("components", [])
    syft = [c for c in comps if c.get("purl", "").split("?")[0].startswith(f"pkg:pypi/{DIST}@")]
    if not check(
        "one cryptography component catalogued in the image SBOM", len(syft) == 1, str([c.get("purl") for c in syft])
    ):
        return
    check(
        "catalogued cryptography version matches the record",
        syft[0].get("version") == wheel["version"],
        f"{syft[0].get('version')} vs {wheel['version']}",
    )
    check(
        "image SBOM has no OpenSSL component of that bom-ref yet",
        all(c.get("bom-ref") != ossl["bom-ref"] for c in comps),
    )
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
    sbom = json.loads(Path(path).read_text(encoding="utf-8"))
    wheel, ossl = record_parts(json.loads(Path(rec).read_text(encoding="utf-8")))
    found = [c for c in sbom.get("components", []) if c.get("bom-ref") == ossl["bom-ref"]]
    check("recorded OpenSSL component present once and unchanged", found == [ossl], f"{len(found)} found")
    syft = [c for c in sbom.get("components", []) if c.get("purl", "").split("?")[0] == wheel["purl"]]
    check("cryptography component present once", len(syft) == 1)
    if syft:
        check("dependency cryptography -> OpenSSL", ossl["bom-ref"] in dependency_targets(sbom, syft[0]["bom-ref"]))


def cmd_control(path: str, out: str, mode: str = "") -> None:
    sbom = json.loads(Path(path).read_text(encoding="utf-8"))
    hits = [c for c in sbom.get("components", []) if c.get("bom-ref", "").startswith("k1:openssl@")]
    if not check("SBOM carries the K1 OpenSSL component", len(hits) == 1):
        return
    c = hits[0]
    c["version"] = CONTROL_VERSION
    c["purl"] = f"pkg:generic/openssl@{CONTROL_VERSION}"
    c["cpe"] = f"cpe:2.3:a:openssl:openssl:{CONTROL_VERSION}:*:*:*:*:*:*:*"
    if mode == "unrecognised":
        del c["cpe"], c["purl"]
    Path(out).write_text(json.dumps(sbom), encoding="utf-8")
    print(f"control {out}: openssl {CONTROL_VERSION}{' without CPE and package URL' if mode else ''}")


def cmd_scanned(path: str) -> None:
    scan = json.loads(Path(path).read_text(encoding="utf-8"))
    hits = [
        m
        for m in scan.get("matches", [])
        if m["artifact"]["name"] == "openssl" and m["artifact"]["version"] == CONTROL_VERSION
    ]
    ids = sorted({(m["vulnerability"]["id"], m["vulnerability"]["severity"]) for m in hits})
    check("scanner matched the control OpenSSL component", bool(hits), f"{len(hits)} matches {ids[:8]}")


def main() -> int:
    a = sys.argv[1:]
    cmds = {
        "generate": (cmd_generate, 3, 3),
        "observe": (cmd_observe, 1, 1),
        "merge": (cmd_merge, 3, 3),
        "included": (cmd_included, 2, 2),
        "control": (cmd_control, 2, 3),
        "scanned": (cmd_scanned, 1, 1),
    }
    if not a or a[0] not in cmds or not cmds[a[0]][1] <= len(a) - 1 <= cmds[a[0]][2]:
        print(__doc__, file=sys.stderr)
        return 64
    if a[0] == "control" and len(a) == 4 and a[3] != "unrecognised":
        return 64
    cmds[a[0]][0](*a[1:])
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
