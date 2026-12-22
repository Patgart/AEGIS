#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (F-069, COORD-20261222-PO-017): synthetic regression cases for
deploy/release/k1-inventory.py. No image, wheel or scanner is used: the record, the image SBOM,
uv.lock, the approved requirements and the scanner reports are synthetic files.

Usage: k1-inventory-test.py [--legacy <old k1-inventory.py>]
Each case runs one command and states the expected exit code; prints PASS/FAIL per case and
exits 1 on any failure. With --legacy the same cases are also run against an older copy of the
tool (as at c352f89) with its own argument forms, and its exit codes are printed next to the
expected ones: "old exit 0" on a refusal case is a false pass of that version.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

TOOL = Path(__file__).resolve().parents[1] / "release" / "k1-inventory.py"
VER, OV = "51.0.1", "4.1.1"
WHEEL = f"cryptography-{VER}-cp311-abi3-manylinux_2_34_x86_64.whl"
OTHER_WHEEL = f"cryptography-{VER}-cp311-abi3-manylinux_2_28_x86_64.whl"
NOT_APPROVED_WHEEL = f"cryptography-{VER}-cp311-abi3-manylinux_2_39_x86_64.whl"
P = "aegis:k1:"


def h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


DIGEST, OTHER_DIGEST, UNAPPROVED = h("synthetic wheel"), h("synthetic other wheel"), h("unapproved")
failures = 0


def record() -> dict[str, Any]:
    wref, oref = f"k1:pkg:pypi/cryptography@{VER}", f"k1:openssl@{OV}"
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "components": [
            {
                "bom-ref": wref,
                "type": "library",
                "name": "cryptography",
                "version": VER,
                "purl": f"pkg:pypi/cryptography@{VER}",
                "hashes": [{"alg": "SHA-256", "content": DIGEST}],
                "properties": [
                    {"name": P + "wheel", "value": WHEEL},
                    {"name": P + "wheel-sha256", "value": DIGEST},
                    {"name": P + "tags", "value": "cp311-abi3-manylinux_2_34_x86_64"},
                    {"name": P + "machine", "value": "x86_64"},
                    {"name": P + "native-module", "value": "/opt/venv/lib/python3.14/site-packages/x/_rust.abi3.so"},
                    {"name": P + "native-module-sha256", "value": h("synthetic module")},
                ],
            },
            {
                "bom-ref": oref,
                "type": "library",
                "name": "openssl",
                "version": OV,
                "purl": f"pkg:generic/openssl@{OV}",
                "cpe": f"cpe:2.3:a:openssl:openssl:{OV}:*:*:*:*:*:*:*",
                "properties": [
                    {"name": P + "version-text", "value": f"OpenSSL {OV} 1 Dec 2026"},
                    {"name": P + "bundled-by", "value": f"pkg:pypi/cryptography@{VER}"},
                ],
            },
        ],
        "dependencies": [{"ref": wref, "dependsOn": [oref]}, {"ref": oref, "dependsOn": []}],
    }


def image_sbom() -> dict[str, Any]:
    ref = f"pkg:pypi/cryptography@{VER}?package-id=0001"
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "components": [
            {"bom-ref": ref, "type": "library", "name": "cryptography", "version": VER, "purl": ref},
            {
                "bom-ref": "deb-openssl",
                "type": "library",
                "name": "openssl",
                "version": "3.5.10-1~deb13u1",
                "purl": "pkg:deb/debian/openssl@3.5.10-1~deb13u1",
            },
        ],
        "dependencies": [{"ref": ref, "dependsOn": []}],
    }


def wc(r: dict[str, Any]) -> dict[str, Any]:
    return next(c for c in r["components"] if c["name"] == "cryptography")


def oc(r: dict[str, Any]) -> dict[str, Any]:
    return next(c for c in r["components"] if c["name"] == "openssl")


def setprop(c: dict[str, Any], key: str, value: str) -> None:
    for p in c["properties"]:
        if p["name"] == P + key:
            p["value"] = value


def mutate(fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    r = record()
    fn(r)
    return r


def no_ids(r: dict[str, Any]) -> None:
    o = oc(r)
    del o["cpe"], o["purl"]
    setprop(wc(r), "wheel-sha256", "0" * 64)


RECORD_CASES: dict[str, Callable[[dict[str, Any]], None]] = {
    "openssl CPE missing": lambda r: oc(r).pop("cpe"),
    "openssl package URL missing": lambda r: oc(r).pop("purl"),
    "both identifiers missing and wheel-sha256 zeroed (PO-016 case)": no_ids,
    "openssl CPE for another version": lambda r: oc(r).update(cpe="cpe:2.3:a:openssl:openssl:3.5.10:*:*:*:*:*:*:*"),
    "openssl package URL of another type": lambda r: oc(r).update(purl=f"pkg:deb/debian/openssl@{OV}"),
    "openssl CPE of another product": lambda r: oc(r).update(cpe=f"cpe:2.3:a:libressl:libressl:{OV}:*:*:*:*:*:*:*"),
    "wheel-sha256 property zeroed": lambda r: setprop(wc(r), "wheel-sha256", "0" * 64),
    "CycloneDX hash differs from wheel-sha256": lambda r: wc(r).update(
        hashes=[{"alg": "SHA-256", "content": OTHER_DIGEST}]
    ),
    "CycloneDX hash missing": lambda r: wc(r).pop("hashes"),
    "wheel file not in uv.lock with that hash": lambda r: setprop(wc(r), "wheel", OTHER_WHEEL),
    "wheel hash in uv.lock but not DR-19 approved": lambda r: (
        setprop(wc(r), "wheel-sha256", UNAPPROVED),
        wc(r).update(hashes=[{"alg": "SHA-256", "content": UNAPPROVED}]),
        setprop(wc(r), "wheel", NOT_APPROVED_WHEEL),
        setprop(wc(r), "tags", "cp311-abi3-manylinux_2_39_x86_64"),
    ),
    "recorded tags differ from the file name": lambda r: setprop(wc(r), "tags", "cp311-abi3-manylinux_2_28_x86_64"),
    "openssl version differs from version text": lambda r: setprop(oc(r), "version-text", "OpenSSL 4.0.0 1 Jan 2026"),
    "bundled-by names another package": lambda r: setprop(oc(r), "bundled-by", "pkg:pypi/cffi@2.1.1"),
    "record edge lost": lambda r: r.update(dependencies=[]),
}


def run(tool: Path, args: list[str], env: dict[str, str]) -> int:
    return subprocess.run([sys.executable, "-I", "-B", str(tool), *args], env=env, capture_output=True).returncode


def case(
    name: str, want: int, args: list[str], env: dict[str, str], legacy: Path | None, old_args: list[str] | None
) -> None:
    global failures
    got = run(TOOL, args, env)
    ok = got == want
    failures += not ok
    old = ""
    if legacy is not None:
        old = "; old n/a" if old_args is None else f"; old exit {run(legacy, old_args, env)}"
    print(f"{'PASS' if ok else 'FAIL'} {name}: exit {got} (expected {want}){old}")


def main(argv: list[str]) -> int:
    legacy = Path(argv[2]).resolve() if len(argv) == 3 and argv[1] == "--legacy" else None
    if len(argv) not in (1, 3) or (len(argv) == 3 and legacy is None):
        print(__doc__, file=sys.stderr)
        return 64
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        lock = d / "uv.lock"
        lock.write_text(
            'version = 1\n\n[[package]]\nname = "cryptography"\nversion = "51.0.1"\nwheels = [\n'
            f'    {{ url = "https://files.example.invalid/p/{WHEEL}", hash = "sha256:{DIGEST}" }},\n'
            f'    {{ url = "https://files.example.invalid/p/{OTHER_WHEEL}", hash = "sha256:{OTHER_DIGEST}" }},\n'
            f'    {{ url = "https://files.example.invalid/p/{NOT_APPROVED_WHEEL}", hash = "sha256:{UNAPPROVED}" }},\n'
            "]\n",
            encoding="utf-8",
        )
        approved = d / "approved.txt"
        approved.write_text(
            f"cryptography==51.0.1 \\\n    --hash=sha256:{DIGEST} \\\n    --hash=sha256:{OTHER_DIGEST}\n",
            encoding="utf-8",
        )
        env = {**os.environ, "AEGIS_K1_LOCK": str(lock), "AEGIS_K1_APPROVED": str(approved)}

        def write(name: str, data: Any) -> str:
            (d / name).write_text(json.dumps(data), encoding="utf-8")
            return str(d / name)

        img = write("image.cdx.json", image_sbom())
        good = write("record.json", record())
        merged = str(d / "merged.json")
        print("== valid record and SBOM")
        case("valid record validates", 0, ["validate", good], env, legacy, None)
        case(
            "valid record merges",
            0,
            ["merge", img, good, merged],
            env,
            legacy,
            ["merge", img, good, str(d / "old.json")],
        )
        case("merged SBOM includes the record", 0, ["included", merged, good], env, legacy, ["included", merged, good])
        ctrl = str(d / "control.json")
        case(
            "positive control from the merged SBOM",
            0,
            ["control", merged, ctrl],
            env,
            legacy,
            ["control", merged, str(d / "oc.json")],
        )
        unrec = str(d / "unrec.json")
        case("unrecognised control is written", 0, ["control", merged, unrec, "unrecognised"], env, legacy, None)

        print("== record mutations: validate, merge and included must refuse")
        for name, fn in RECORD_CASES.items():
            bad = write("bad.json", mutate(fn))
            # merged SBOM made from the bad record by the old merge semantics (component appended)
            sb = image_sbom()
            badrec = json.loads(Path(bad).read_text())
            sb["components"].append(next(c for c in badrec["components"] if c["name"] == "openssl"))
            sb["dependencies"][0]["dependsOn"] = [oc(badrec)["bom-ref"]]
            badsbom = write("bad-sbom.json", sb)
            case(f"validate: {name}", 1, ["validate", bad], env, legacy, None)
            case(
                f"merge: {name}",
                1,
                ["merge", img, bad, str(d / "x.json")],
                env,
                legacy,
                ["merge", img, bad, str(d / "y.json")],
            )
            case(f"included: {name}", 1, ["included", badsbom, bad], env, legacy, ["included", badsbom, bad])

        print("== SBOM mutations")
        m = json.loads(Path(merged).read_text())
        lost = copy.deepcopy(m)
        for dep in lost["dependencies"]:
            dep["dependsOn"] = [t for t in dep["dependsOn"] if not t.startswith("k1:openssl@")]
        case(
            "included: merged SBOM lost the edge",
            1,
            ["included", write("lost.json", lost), good],
            env,
            legacy,
            ["included", str(d / "lost.json"), good],
        )
        dup = copy.deepcopy(m)
        dup["components"].append(
            {
                "bom-ref": "other",
                "type": "library",
                "name": "openssl",
                "version": OV,
                "purl": f"pkg:generic/openssl@{OV}",
            }
        )
        case(
            "included: another component claims the OpenSSL package URL",
            1,
            ["included", write("dup.json", dup), good],
            env,
            legacy,
            ["included", str(d / "dup.json"), good],
        )
        stripped = copy.deepcopy(m)
        k = next(c for c in stripped["components"] if str(c.get("bom-ref", "")).startswith("k1:openssl@"))
        del k["cpe"], k["purl"]
        case(
            "included: merged component lost its identifiers",
            1,
            ["included", write("strip.json", stripped), good],
            env,
            legacy,
            ["included", str(d / "strip.json"), good],
        )
        case(
            "control: source component without identifiers is not repaired",
            1,
            ["control", str(d / "strip.json"), str(d / "c2.json")],
            env,
            legacy,
            ["control", str(d / "strip.json"), str(d / "c3.json")],
        )
        case(
            "merge: image SBOM already has a component with the OpenSSL CPE",
            1,
            [
                "merge",
                write(
                    "pre.json",
                    {
                        **image_sbom(),
                        "components": [
                            *image_sbom()["components"],
                            {
                                "bom-ref": "x",
                                "name": "openssl",
                                "version": OV,
                                "cpe": f"cpe:2.3:a:openssl:openssl:{OV}:*:*:*:*:*:*:*",
                            },
                        ],
                    },
                ),
                good,
                str(d / "z.json"),
            ],
            env,
            legacy,
            None,
        )

        print("== scanner reports against the positive control")
        cpe3 = "cpe:2.3:a:openssl:openssl:3.0.0:*:*:*:*:*:*:*"

        def scan(*arts: dict[str, Any]) -> str:
            matches = [
                {"vulnerability": {"id": f"CVE-2022-{i:04d}", "severity": "High"}, "artifact": a}
                for i, a in enumerate(arts)
            ]
            return write(f"scan-{len(arts)}-{h(json.dumps(arts))[:8]}.json", {"matches": matches})

        own = {
            "name": "openssl",
            "version": "3.0.0",
            "type": "binary",
            "purl": "pkg:generic/openssl@3.0.0",
            "cpes": [cpe3],
        }
        deb = {
            "name": "openssl",
            "version": "3.0.0",
            "type": "deb",
            "purl": "pkg:deb/debian/openssl@3.0.0",
            "cpes": [cpe3],
        }
        nocpe = {**own, "cpes": []}
        for name, want, rep in (
            ("match on the control component itself", 0, scan(own)),
            ("only an unrelated openssl 3.0.0 match (Debian package)", 1, scan(deb)),
            ("match without the component's CPE", 1, scan(nocpe)),
            ("no match", 1, scan()),
        ):
            case(f"scanned: {name}", want, ["scanned", ctrl, rep], env, legacy, ["scanned", rep])
        case(
            "scanned: unrecognised control cannot count as scanned", 1, ["scanned", unrec, scan(own)], env, legacy, None
        )
    print(f"{'FAIL' if failures else 'PASS'}: {failures} case(s) differ from expectation")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
