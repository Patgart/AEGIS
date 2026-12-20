#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""CycloneDX 1.6 component fragment for the frontend bundle shipped in the app image (F-037).

The components are exactly the third-party packages that the production build put into the
JavaScript bundle (``third-party-inventory.json``, written by the build from Rollup's module
graph). Each one is reconciled with ``frontend/package-lock.json`` (exact version, registry
tarball, SHA-512 integrity, not a development-only package) and with the bundle's
``THIRD-PARTY-NOTICES.txt``. Build-only tooling (Vite, TypeScript, ESLint, test libraries) is
never listed: it is not in the bundle, and a lock entry marked ``dev`` is refused.

Usage:
  frontend-sbom.py generate <frontend-dir> <package-lock.json> <out.cdx.json>
  frontend-sbom.py verify   <fragment.cdx.json> <frontend-dir> <package-lock.json>
  frontend-sbom.py merge    <image.cdx.json> <fragment.cdx.json> <out.cdx.json>
  frontend-sbom.py included <merged.cdx.json> <fragment.cdx.json>
  frontend-sbom.py validate <file.cdx.json>...   (needs cyclonedx-python-lib: strict JSON schema)
  frontend-sbom.py digests  <frontend-dir> <package-lock.json>

<frontend-dir> is the bundle as shipped (the build output without ``.vite/``). Exit status:
0 success, 1 verification failure (every reason printed), 2 usage or unreadable input.
Standard library only, except ``validate``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

SPEC = "1.6"
LOCATION = "/app/frontend"
BUNDLE_REF = "aegis-frontend-bundle"
REGISTRY = "https://registry.npmjs.org/"
NAMESPACE = uuid.UUID("6f1c7e52-5a0b-4c55-9d0e-3c2b7a1f0e61")  # fixed: reproducible serial numbers
NAME_RE = re.compile(r"^(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$")


class Failed(Exception):
    """Verification failure: every collected reason is reported."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bundle_manifest(root: Path) -> str:
    """One line per shipped file, ``<sha256> <relative path>``, sorted bytewise by path."""
    files = sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: p.relative_to(root).as_posix().encode())
    return "".join(f"{sha256_file(p)} {p.relative_to(root).as_posix()}\n" for p in files)


def purl(name: str, version: str) -> str:
    if name.startswith("@"):
        scope, short = name.split("/", 1)
        return f"pkg:npm/{quote(scope, safe='')}/{quote(short, safe='')}@{quote(version, safe='')}"
    return f"pkg:npm/{quote(name, safe='')}@{quote(version, safe='')}"


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"cannot read {path}: {exc}") from exc


def lock_entry(lock: dict[str, Any], name: str, version: str, errors: list[str]) -> dict[str, Any] | None:
    """The lock entry the bundled ``name@version`` was installed from; one integrity only."""
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        errors.append("package-lock.json has no 'packages' map (lockfileVersion 2 or 3 required)")
        return None
    # Keys are install paths: node_modules/<name>, nested node_modules/<a>/node_modules/<name>.
    entries = [
        v
        for k, v in packages.items()
        if k.split("node_modules/")[-1] == name and isinstance(v, dict) and v.get("version") == version
    ]
    if not entries:
        errors.append(f"{name}@{version}: bundled but not in package-lock.json at that version")
        return None
    integrities = {v.get("integrity") for v in entries}
    if len(integrities) != 1:
        errors.append(f"{name}@{version}: conflicting lock integrities {sorted(map(str, integrities))}")
        return None
    entry = entries[0]
    if all(v.get("dev") is True for v in entries):
        errors.append(f"{name}@{version}: lock marks it development-only (build tooling must not ship)")
    resolved = entry.get("resolved", "")
    if not isinstance(resolved, str) or not resolved.startswith(REGISTRY):
        errors.append(f"{name}@{version}: lock 'resolved' is not a {REGISTRY} tarball: {resolved!r}")
    integrity = entry.get("integrity", "")
    if not isinstance(integrity, str) or not integrity.startswith("sha512-"):
        errors.append(f"{name}@{version}: lock integrity is not SHA-512: {integrity!r}")
    return entry


def expected(frontend: Path, lock_path: Path) -> dict[str, Any]:
    """The fragment that the shipped bundle and the lock require, or Failed with all reasons."""
    errors: list[str] = []
    inv_path = frontend / "third-party-inventory.json"
    notices_path = frontend / "THIRD-PARTY-NOTICES.txt"
    inventory = load_json(inv_path)
    lock = load_json(lock_path)
    notices = notices_path.read_text(encoding="utf-8") if notices_path.is_file() else ""
    if not notices:
        errors.append("THIRD-PARTY-NOTICES.txt missing or empty in the bundle")
    if not isinstance(inventory, list) or not inventory:
        errors.append("third-party-inventory.json is not a non-empty list")
        inventory = []
    seen: set[str] = set()
    components: list[dict[str, Any]] = []
    for item in inventory:
        if not isinstance(item, dict) or set(item) != {"name", "version", "license"}:
            errors.append(f"inventory entry malformed: {item!r}")
            continue
        name, version, licence = item["name"], item["version"], item["license"]
        if not (isinstance(name, str) and NAME_RE.match(name)):
            errors.append(f"inventory name invalid: {name!r}")
            continue
        if not (isinstance(version, str) and VERSION_RE.match(version)):
            errors.append(f"{name}: inventory version is not exact: {version!r}")
            continue
        if name in seen:
            errors.append(f"{name}: listed twice in the inventory")
            continue
        seen.add(name)
        if f"{name} {version} ({licence})\n" not in notices:
            errors.append(
                f"{name}@{version}: no '{name} {version} ({licence})' notice heading in THIRD-PARTY-NOTICES.txt"
            )
        entry = lock_entry(lock, name, version, errors)
        if entry is None:
            continue
        if entry.get("license") not in (None, licence):
            errors.append(f"{name}@{version}: inventory licence {licence!r} differs from lock {entry.get('license')!r}")
        integrity = str(entry.get("integrity", ""))
        try:
            sha512 = base64.b64decode(integrity.removeprefix("sha512-"), validate=True).hex()
        except ValueError:
            errors.append(f"{name}@{version}: integrity is not base64")
            continue
        ref = purl(name, version)
        components.append(
            {
                "type": "library",
                "bom-ref": ref,
                "name": name,
                "version": version,
                "purl": ref,
                "licenses": [{"license": {"id": licence}}],
                "hashes": [{"alg": "SHA-512", "content": sha512}],
                "externalReferences": [{"type": "distribution", "url": entry.get("resolved")}],
                "properties": [{"name": "aegis:bundled-in", "value": LOCATION}],
            }
        )
    if errors:
        raise Failed(errors)
    root = lock.get("packages", {}).get("", {})
    manifest_sha = hashlib.sha256(bundle_manifest(frontend).encode()).hexdigest()
    lock_sha = sha256_file(lock_path)
    components.sort(key=lambda c: c["purl"])
    bundle = {
        "type": "application",
        "bom-ref": BUNDLE_REF,
        "name": str(root.get("name", "aegis-frontend")),
        "version": str(root.get("version", "0.0.0")),
        "licenses": [{"license": {"id": "AGPL-3.0-only"}}],
        "hashes": [{"alg": "SHA-256", "content": manifest_sha}],
        "properties": [
            {"name": "aegis:frontend:location", "value": LOCATION},
            {"name": "aegis:frontend:bundle-manifest-sha256", "value": manifest_sha},
            {"name": "aegis:frontend:package-lock-sha256", "value": lock_sha},
        ],
    }
    body = {"bundle": bundle, "components": components}
    serial = uuid.uuid5(NAMESPACE, json.dumps(body, sort_keys=True))
    return {
        "bomFormat": "CycloneDX",
        "specVersion": SPEC,
        "serialNumber": f"urn:uuid:{serial}",
        "version": 1,
        "metadata": {
            "tools": {"components": [{"type": "application", "name": "aegis frontend-sbom.py", "version": "1"}]},
            "component": bundle,
        },
        "components": components,
        "dependencies": [
            {"ref": BUNDLE_REF, "dependsOn": [c["bom-ref"] for c in components]},
            *({"ref": c["bom-ref"], "dependsOn": []} for c in components),
        ],
    }


def structure(doc: Any) -> list[str]:
    """Shape checks that hold with or without the schema validator."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    if doc.get("bomFormat") != "CycloneDX" or doc.get("specVersion") != SPEC:
        errors.append(f"not CycloneDX {SPEC}")
    comps = doc.get("components")
    if not isinstance(comps, list) or not comps:
        return [*errors, "no components"]
    refs = [c.get("bom-ref") for c in comps if isinstance(c, dict)]
    if len(refs) != len(set(refs)) or len(refs) != len(comps):
        errors.append("component bom-refs missing or not unique")
    for c in comps:
        if not isinstance(c, dict) or c.get("purl") != purl(str(c.get("name")), str(c.get("version"))):
            errors.append(f"component purl does not match name and version: {c!r}"[:200])
    return errors


def cmd_generate(frontend: Path, lock: Path, out: Path) -> int:
    try:
        doc = expected(frontend, lock)
    except Failed as exc:
        for reason in exc.args[0]:
            print(f"FAIL {reason}")
        return 1
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    names = ", ".join(f"{c['name']}@{c['version']}" for c in doc["components"])
    print(f"fragment {out.name}: {len(doc['components'])} bundled components ({names})")
    print(f"sha256 {sha256_file(out)}")
    return 0


def cmd_verify(fragment: Path, frontend: Path, lock: Path) -> int:
    doc = load_json(fragment)
    errors = structure(doc)
    try:
        want = expected(frontend, lock)
    except Failed as exc:
        errors += list(exc.args[0])
        want = None
    if want is not None and isinstance(doc, dict):
        have = {c.get("purl"): c for c in doc.get("components") or [] if isinstance(c, dict)}
        need = {c["purl"]: c for c in want["components"]}
        for ref in sorted(set(need) - set(have), key=str):
            errors.append(f"missing from the fragment: {ref}")
        for ref in sorted(set(have) - set(need), key=str):
            errors.append(f"in the fragment but not bundled: {ref}")
        for ref in sorted(set(have) & set(need), key=str):
            if have[ref] != need[ref]:
                errors.append(f"differs from the bundle and lock: {ref}")
        if doc.get("metadata", {}).get("component") != want["metadata"]["component"]:
            errors.append("bundle identity (manifest or lock SHA-256) differs")
    for reason in errors:
        print(f"FAIL {reason}")
    if errors:
        return 1
    meta = {p["name"]: p["value"] for p in doc["metadata"]["component"]["properties"]}
    print(
        f"PASS fragment = bundle inventory = lock: {len(doc['components'])} components, notices present, none dev-only"
    )
    print(f"bundle manifest sha256 {meta['aegis:frontend:bundle-manifest-sha256']}")
    print(f"package-lock sha256 {meta['aegis:frontend:package-lock-sha256']}")
    return 0


def cmd_merge(image: Path, fragment: Path, out: Path) -> int:
    base = load_json(image)
    frag = load_json(fragment)
    errors = structure(frag)
    comps = base.get("components")
    if not isinstance(comps, list):
        errors.append("image SBOM has no components list")
        comps = []
    present = {c.get("purl") for c in comps if isinstance(c, dict)} | {c.get("bom-ref") for c in comps}
    added = [*frag.get("components", []), frag.get("metadata", {}).get("component")]
    clash = [c.get("bom-ref") for c in added if isinstance(c, dict) and (c.get("bom-ref") in present)]
    if clash:
        errors.append(f"fragment components already in the image SBOM: {clash}")
    for reason in errors:
        print(f"FAIL {reason}")
    if errors:
        return 1
    base["components"] = [*comps, *added]
    base["dependencies"] = [*(base.get("dependencies") or []), *frag.get("dependencies", [])]
    props = base.setdefault("metadata", {}).setdefault("properties", [])
    props.append({"name": "aegis:frontend:fragment-sha256", "value": sha256_file(fragment)})
    out.write_text(json.dumps(base) + "\n", encoding="utf-8")
    print(f"merged: {len(comps)} image components + {len(added)} frontend components -> {out.name}")
    return 0


def cmd_included(merged: Path, fragment: Path) -> int:
    """The merged SBOM's npm components are exactly the fragment's, unchanged (F-039).

    Identity is the full component record (name, version, purl, bom-ref, hashes, licences,
    references), not a count, so any bundle size verifies once ``verify`` accepted the fragment.
    """
    doc = load_json(merged)
    frag = load_json(fragment)
    errors = structure(frag)
    comps = doc.get("components") if isinstance(doc, dict) else None
    if not isinstance(comps, list):
        errors.append("merged SBOM has no components list")
        comps = []
    have: dict[str, dict[str, Any]] = {}
    for c in comps:
        ref = str(c.get("purl", "")) if isinstance(c, dict) else ""
        if ref.startswith("pkg:npm/"):
            if ref in have:
                errors.append(f"listed twice in the merged SBOM: {ref}")
            have[ref] = c
    need = {c.get("purl"): c for c in frag.get("components") or [] if isinstance(c, dict)}
    for ref in sorted(set(need) - set(have), key=str):
        errors.append(f"fragment component missing from the merged SBOM: {ref}")
    for ref in sorted(set(have) - set(need), key=str):
        errors.append(f"npm component in the merged SBOM but not in the fragment: {ref}")
    for ref in sorted(set(have) & set(need), key=str):
        if have[ref] != need[ref]:
            errors.append(f"differs between the merged SBOM and the fragment: {ref}")
    bundle = frag.get("metadata", {}).get("component")
    if not any(isinstance(c, dict) and c == bundle for c in comps):
        errors.append(f"bundle component {BUNDLE_REF} missing or changed in the merged SBOM")
    props = {
        p.get("name"): p.get("value")
        for p in (doc.get("metadata", {}).get("properties") or [] if isinstance(doc, dict) else [])
        if isinstance(p, dict)
    }
    if props.get("aegis:frontend:fragment-sha256") != sha256_file(fragment):
        errors.append("merged SBOM does not record this fragment's SHA-256")
    for reason in errors:
        print(f"FAIL {reason}")
    if errors:
        return 1
    print(f"PASS merged SBOM npm components = fragment: {len(need)} ({', '.join(sorted(map(str, need)))})")
    return 0


def cmd_validate(paths: list[Path]) -> int:
    try:
        from cyclonedx.schema import SchemaVersion
        from cyclonedx.validation.json import JsonStrictValidator
    except ImportError:
        print("cyclonedx-python-lib is required for validate (backend dev group)")
        return 2
    bad = 0
    for p in paths:
        error = JsonStrictValidator(SchemaVersion.V1_6).validate_str(p.read_text(encoding="utf-8"))
        print(
            f"{'FAIL' if error else 'PASS'} CycloneDX 1.6 strict schema: {p.name}"
            + (f": {error}"[:300] if error else "")
        )
        bad |= bool(error)
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    cmd, args = (argv[1], [Path(a) for a in argv[2:]]) if len(argv) > 1 else ("", [])
    if cmd == "generate" and len(args) == 3:
        return cmd_generate(*args)
    if cmd == "verify" and len(args) == 3:
        return cmd_verify(*args)
    if cmd == "merge" and len(args) == 3:
        return cmd_merge(*args)
    if cmd == "included" and len(args) == 2:
        return cmd_included(*args)
    if cmd == "validate" and args:
        return cmd_validate(args)
    if cmd == "digests" and len(args) == 2:
        print(f"bundle manifest sha256 {hashlib.sha256(bundle_manifest(args[0]).encode()).hexdigest()}")
        print(f"package-lock sha256 {sha256_file(args[1])}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
