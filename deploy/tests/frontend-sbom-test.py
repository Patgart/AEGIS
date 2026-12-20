#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (F-037): synthetic fixtures for deploy/release/frontend-sbom.py.

A correct fragment verifies; a missing, extra, renamed or re-versioned component, a changed
lock integrity or bundle file, a development-only or unlocked package, a missing notice and a
non-registry tarball all fail. The merged SBOM check (``included``, F-039) accepts any bundle
size and refuses a missing, substituted, extra or altered npm component. Usage: frontend-sbom-test.py [--validate]
(--validate also runs the strict CycloneDX 1.6 schema check; needs cyclonedx-python-lib).
Prints one PASS/FAIL line per case; exits 1 on any failure.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

TOOL = Path(__file__).resolve().parents[1] / "release" / "frontend-sbom.py"
BUNDLED = [("react", "19.3.1"), ("@scope/widget", "2.0.0-rc.1"), ("scheduler", "0.28.0")]
failures = 0


def integrity(name: str, version: str) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(f"{name}@{version}".encode()).digest()).decode()


def lock_for(packages: list[tuple[str, str]]) -> dict[str, Any]:
    entries: dict[str, Any] = {"": {"name": "aegis-frontend", "version": "0.0.0"}}
    for name, version in packages:
        short = name.split("/")[-1]
        entries[f"node_modules/{name}"] = {
            "version": version,
            "resolved": f"https://registry.npmjs.org/{name}/-/{short}-{version}.tgz",
            "integrity": integrity(name, version),
            "license": "MIT",
        }
    entries["node_modules/vite"] = {
        "version": "8.4.4",
        "resolved": "https://registry.npmjs.org/vite/-/vite-8.4.4.tgz",
        "integrity": integrity("vite", "8.4.4"),
        "license": "MIT",
        "dev": True,
    }
    return {"name": "aegis-frontend", "lockfileVersion": 3, "packages": entries}


def make(
    root: Path, inventory: list[tuple[str, str]], lock: dict[str, Any], notices: str | None = None
) -> tuple[Path, Path]:
    front = root / "frontend"
    (front / "assets").mkdir(parents=True)
    (front / "index.html").write_text("<!doctype html>")
    (front / "assets" / "index-AbC.js").write_text("console.log(1)")
    (front / "third-party-inventory.json").write_text(
        json.dumps([{"name": n, "version": v, "license": "MIT"} for n, v in inventory])
    )
    if notices is None:
        notices = "header\n\n" + "".join(f"{n} {v} (MIT)\n\nMIT text\n\n" for n, v in inventory)
    (front / "THIRD-PARTY-NOTICES.txt").write_text(notices)
    lock_path = root / "package-lock.json"
    lock_path.write_text(json.dumps(lock))
    return front, lock_path


def run(*args: str | Path) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, "-I", str(TOOL), *map(str, args)], capture_output=True, text=True, check=False
    )
    return done.returncode, done.stdout + done.stderr


def case(label: str, want_rc: int, want_text: str, setup: Callable[[Path], tuple[int, str]]) -> None:
    global failures
    with tempfile.TemporaryDirectory() as tmp:
        rc, out = setup(Path(tmp))
    ok = rc == want_rc and want_text in out
    failures += not ok
    first = next((line for line in out.splitlines() if line.startswith(("FAIL", "PASS"))), out.strip()[:120])
    print(f"{'PASS' if ok else 'FAIL'} {label}: exit={rc} {first!r}")


def generated(root: Path, inventory: list[tuple[str, str]] = BUNDLED) -> tuple[Path, Path, Path]:
    front, lock = make(root, inventory, lock_for(BUNDLED))
    frag = root / "fragment.cdx.json"
    rc, out = run("generate", front, lock, frag)
    if rc != 0:
        raise SystemExit(f"fixture generation failed: {out}")
    return front, lock, frag


def edited(edit: Callable[[dict[str, Any]], None]) -> Callable[[Path], tuple[int, str]]:
    def setup(root: Path) -> tuple[int, str]:
        front, lock, frag = generated(root)
        doc = json.loads(frag.read_text())
        edit(doc)
        frag.write_text(json.dumps(doc))
        return run("verify", frag, front, lock)

    return setup


def comp(doc: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in doc["components"] if c["name"] == name)


def routine(root: Path) -> tuple[int, str]:
    front, lock, frag = generated(root)
    rc, out = run("verify", frag, front, lock)
    doc = json.loads(frag.read_text())
    purls = sorted(c["purl"] for c in doc["components"])
    want = ["pkg:npm/%40scope/widget@2.0.0-rc.1", "pkg:npm/react@19.3.1", "pkg:npm/scheduler@0.28.0"]
    vite = any("vite" in c["name"] for c in doc["components"])
    return (rc if purls == want and not vite else 99), out + f" purls={purls}"


def drop(doc: dict[str, Any]) -> None:
    doc["components"] = [c for c in doc["components"] if c["name"] != "scheduler"]


def add_dev_tool(doc: dict[str, Any]) -> None:
    extra = copy.deepcopy(comp(doc, "react"))
    extra.update({"name": "vite", "version": "8.4.4", "purl": "pkg:npm/vite@8.4.4", "bom-ref": "pkg:npm/vite@8.4.4"})
    doc["components"].append(extra)


def reversion(doc: dict[str, Any]) -> None:
    c = comp(doc, "react")
    c.update({"version": "19.3.0", "purl": "pkg:npm/react@19.3.0", "bom-ref": "pkg:npm/react@19.3.0"})


def rename(doc: dict[str, Any]) -> None:
    c = comp(doc, "react")
    c.update({"name": "preact", "purl": "pkg:npm/preact@19.3.1", "bom-ref": "pkg:npm/preact@19.3.1"})


def purl_mismatch(doc: dict[str, Any]) -> None:
    comp(doc, "react")["purl"] = "pkg:npm/react@18.0.0"


def rehash(doc: dict[str, Any]) -> None:
    comp(doc, "react")["hashes"][0]["content"] = "00" * 64


def relicense(doc: dict[str, Any]) -> None:
    comp(doc, "react")["licenses"] = [{"license": {"id": "GPL-3.0-only"}}]


def bundle_changed(root: Path) -> tuple[int, str]:
    front, lock, frag = generated(root)
    (front / "assets" / "index-AbC.js").write_text("console.log(2)")
    return run("verify", frag, front, lock)


def lock_changed(root: Path) -> tuple[int, str]:
    front, lock, frag = generated(root)
    data = json.loads(lock.read_text())
    data["packages"]["node_modules/react"]["integrity"] = integrity("react", "tampered")
    lock.write_text(json.dumps(data))
    return run("verify", frag, front, lock)


def generate_with(inventory: list[tuple[str, str]], lock: dict[str, Any], notices: str | None = None):
    def setup(root: Path) -> tuple[int, str]:
        front, lock_path = make(root, inventory, lock, notices)
        return run("generate", front, lock_path, root / "out.cdx.json")

    return setup


def non_registry() -> dict[str, Any]:
    lock = lock_for(BUNDLED)
    lock["packages"]["node_modules/react"]["resolved"] = "git+https://example.invalid/react.git"
    return lock


def merge_ok(root: Path) -> tuple[int, str]:
    _, _, frag = generated(root)
    image = root / "image.cdx.json"
    image.write_text(
        json.dumps(
            {
                "bomFormat": "CycloneDX",
                "specVersion": "1.6",
                "components": [
                    {
                        "type": "library",
                        "bom-ref": "pkg:deb/debian/tar@1.35",
                        "name": "tar",
                        "purl": "pkg:deb/debian/tar@1.35",
                    }
                ],
            }
        )
    )
    rc, out = run("merge", image, frag, root / "merged.cdx.json")
    merged = json.loads((root / "merged.cdx.json").read_text()) if rc == 0 else {"components": []}
    names = sorted(c["name"] for c in merged["components"])
    return (rc if names == ["@scope/widget", "aegis-frontend", "react", "scheduler", "tar"] else 99), out + str(names)


def merge_clash(root: Path) -> tuple[int, str]:
    _, _, frag = generated(root)
    image = root / "image.cdx.json"
    image.write_text(
        json.dumps(
            {
                "bomFormat": "CycloneDX",
                "specVersion": "1.6",
                "components": [
                    {
                        "type": "library",
                        "bom-ref": "pkg:npm/react@19.3.1",
                        "name": "react",
                        "purl": "pkg:npm/react@19.3.1",
                    }
                ],
            }
        )
    )
    return run("merge", image, frag, root / "merged.cdx.json")


IMAGE = {
    "bomFormat": "CycloneDX",
    "specVersion": "1.6",
    "components": [
        {"type": "library", "bom-ref": "pkg:deb/debian/tar@1.35", "name": "tar", "purl": "pkg:deb/debian/tar@1.35"}
    ],
}


def merged_with(
    packages: list[tuple[str, str]], edit: Callable[[dict[str, Any]], None] | None = None
) -> Callable[[Path], tuple[int, str]]:
    """Generate a fragment for ``packages``, merge it, optionally edit the merged SBOM, check it."""

    def setup(root: Path) -> tuple[int, str]:
        front, lock = make(root, packages, lock_for(packages))
        frag, image, merged = root / "fragment.cdx.json", root / "image.cdx.json", root / "merged.cdx.json"
        image.write_text(json.dumps(IMAGE))
        for args in (("generate", front, lock, frag), ("verify", frag, front, lock), ("merge", image, frag, merged)):
            rc, out = run(*args)
            if rc != 0:
                return 99, out
        if edit is not None:
            doc = json.loads(merged.read_text())
            edit(doc)
            merged.write_text(json.dumps(doc))
        return run("included", merged, frag)

    return setup


def m_drop(doc: dict[str, Any]) -> None:
    doc["components"] = [c for c in doc["components"] if c["name"] != "scheduler"]


def m_substitute(doc: dict[str, Any]) -> None:
    c = comp(doc, "react")
    c["version"] = "19.3.2"
    c["purl"] = c["bom-ref"] = "pkg:npm/react@19.3.2"


def m_extra(doc: dict[str, Any]) -> None:
    doc["components"].append(
        {
            "type": "library",
            "bom-ref": "pkg:npm/lodash@4.17.15",
            "name": "lodash",
            "version": "4.17.15",
            "purl": "pkg:npm/lodash@4.17.15",
        }
    )


def m_rehash(doc: dict[str, Any]) -> None:
    comp(doc, "react")["hashes"][0]["content"] = "0" * 128


def m_duplicate(doc: dict[str, Any]) -> None:
    doc["components"].append(copy.deepcopy(comp(doc, "react")))


def m_fragment_digest(doc: dict[str, Any]) -> None:
    for prop in doc["metadata"]["properties"]:
        if prop["name"] == "aegis:frontend:fragment-sha256":
            prop["value"] = "0" * 64


ONE = [("react", "19.3.1")]
SIX = [*BUNDLED, ("lodash", "4.17.21"), ("@scope/extra", "1.0.0"), ("i18next", "26.0.1")]


def validate(root: Path) -> tuple[int, str]:
    _, _, frag = generated(root)
    return run("validate", frag)


def main() -> int:
    case("routine bundle: fragment verifies; scoped purl encoded; build tool absent", 0, "PASS fragment", routine)
    case("component missing from the fragment", 1, "missing from the fragment: pkg:npm/scheduler", edited(drop))
    case("build-only tool added to the fragment", 1, "not bundled: pkg:npm/vite@8.4.4", edited(add_dev_tool))
    case("component version changed", 1, "missing from the fragment: pkg:npm/react@19.3.1", edited(reversion))
    case("component renamed", 1, "not bundled: pkg:npm/preact", edited(rename))
    case("purl disagrees with name/version", 1, "purl does not match", edited(purl_mismatch))
    case("component hash changed", 1, "differs from the bundle and lock: pkg:npm/react", edited(rehash))
    case("component licence changed", 1, "differs from the bundle and lock: pkg:npm/react", edited(relicense))
    case("bundle file changed after generation", 1, "bundle identity", bundle_changed)
    case("lock integrity changed after generation", 1, "differs from the bundle and lock", lock_changed)
    case(
        "bundled package missing from the lock",
        1,
        "not in package-lock.json",
        generate_with([*BUNDLED, ("lodash", "4.17.21")], lock_for(BUNDLED)),
    )
    case(
        "bundled package at another version than locked",
        1,
        "react@19.3.2: bundled but not in package-lock",
        generate_with([("react", "19.3.2")], lock_for(BUNDLED)),
    )
    case(
        "development-only package in the bundle inventory",
        1,
        "development-only",
        generate_with([*BUNDLED, ("vite", "8.4.4")], lock_for(BUNDLED)),
    )
    case("notice heading missing", 1, "notice heading", generate_with(BUNDLED, lock_for(BUNDLED), "header only\n"))
    case("range instead of exact version", 1, "not exact", generate_with([("react", "^19.3.1")], lock_for(BUNDLED)))
    case("listed twice", 1, "listed twice", generate_with([*BUNDLED, ("react", "19.3.1")], lock_for(BUNDLED)))
    case("non-registry tarball", 1, "not a https://registry.npmjs.org/ tarball", generate_with(BUNDLED, non_registry()))
    case("merge adds the bundle and its components", 0, "merged:", merge_ok)
    case("merge refuses a component already in the image SBOM", 1, "already in the image SBOM", merge_clash)
    case(
        "merged SBOM: 3 bundled components verify by identity",
        0,
        "PASS merged SBOM npm components = fragment: 3",
        merged_with(BUNDLED),
    )
    case(
        "merged SBOM: 1 bundled component (smaller set) verifies",
        0,
        "PASS merged SBOM npm components = fragment: 1",
        merged_with(ONE),
    )
    case(
        "merged SBOM: 6 bundled components (larger set) verify",
        0,
        "PASS merged SBOM npm components = fragment: 6",
        merged_with(SIX),
    )
    case(
        "merged SBOM: component missing",
        1,
        "missing from the merged SBOM: pkg:npm/scheduler",
        merged_with(BUNDLED, m_drop),
    )
    case(
        "merged SBOM: component substituted (same count)",
        1,
        "missing from the merged SBOM: pkg:npm/react@19.3.1",
        merged_with(BUNDLED, m_substitute),
    )
    case(
        "merged SBOM: extra npm component",
        1,
        "not in the fragment: pkg:npm/lodash@4.17.15",
        merged_with(BUNDLED, m_extra),
    )
    case(
        "merged SBOM: component hash altered",
        1,
        "differs between the merged SBOM and the fragment: pkg:npm/react",
        merged_with(BUNDLED, m_rehash),
    )
    case("merged SBOM: component listed twice", 1, "listed twice in the merged SBOM", merged_with(BUNDLED, m_duplicate))
    case("merged SBOM: fragment digest not recorded", 1, "fragment's SHA-256", merged_with(BUNDLED, m_fragment_digest))
    if "--validate" in sys.argv[1:]:
        case("strict CycloneDX 1.6 schema", 0, "PASS CycloneDX 1.6 strict schema", validate)
    print(f"{'FAILED' if failures else 'OK'}: {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
