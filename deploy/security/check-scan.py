#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Vulnerability scan gate for one deployed image (SEC-009 policy, PO-010, PO-012 F-017).

Usage: check-scan.py <grype.json> <dispositions.json> <artifact> <platform> <system|binary> [<base.cdx.json>]

  artifact   the scanned image's pinned identity, e.g. "docker.io/library/postgres:18-trixie@sha256:..." or,
             for the AEGIS app image, "aegis-app@<pinned base image reference>"
  platform   e.g. linux/amd64

Every match of the raw report is counted and listed (all severities); nothing is filtered out
of the report. The gate fails (exit 1) if any Critical or High match has a fix available, or
if a Critical or High match has no disposition whose scope covers it exactly: same
vulnerability ID, package name, package version and artifact, with the platform listed.
Dispositions are explanations reviewed by the PO, not ignore rules. A disposition that matches
the vulnerability and package but not the version, artifact or platform is reported as out of
scope and does not pass. Dispositions for this artifact and platform that match nothing are
reported as stale. A development image (binary) is reported but never gated.

The AEGIS app image is rebuilt for every candidate (PO-013 F-017). Its artifact argument is
"aegis-app/base=<pinned base reference>;libpq5=<pinned libpq5 version>" and the CycloneDX SBOM of
the pinned base image must be given. A disposition scoped "aegis-app/base=<reference>" covers a
match only if that package name, version and type is in the base SBOM (inherited unchanged); a
disposition scoped "aegis-app/libpq5=<version>" covers a match only if it is not in the base SBOM
(added by the pinned libpq5 installation). Anything else has no in-scope disposition.
"""

import collections
import json
import sys
from pathlib import Path

GATED = ("Critical", "High")
APP_PREFIX = "aegis-app/base="


def _components(items: list[dict]) -> list[dict]:
    out = []
    for c in items:
        out.append(c)
        out.extend(_components(c.get("components", [])))
    return out


def _component_key(c: dict) -> tuple[str, str, str]:
    purl = c.get("purl", "")
    kind = purl[4 : purl.index("/")] if purl.startswith("pkg:") and "/" in purl else c.get("type", "")
    return (c.get("name", ""), c.get("version", ""), kind)


def _artifact_key(a: dict) -> tuple[str, str, str]:
    purl = a.get("purl", "")
    kind = purl[4 : purl.index("/")] if purl.startswith("pkg:") and "/" in purl else a.get("type", "")
    return (a["name"], a["version"], kind)


REQUIRED = ("id", "package", "version", "artifact", "platforms", "disposition", "applicability")


def main() -> int:
    if len(sys.argv) not in (6, 7):
        print(__doc__, file=sys.stderr)
        return 64
    scan_path, disp_path, artifact, platform, variant = sys.argv[1:6]
    inherited: set[tuple[str, str, str]] | None = None
    scopes = {artifact: None}
    if artifact.startswith(APP_PREFIX):
        base_ref, _, libpq = artifact.partition(";libpq5=")
        if not libpq:
            print("an app-image artifact must name the pinned libpq5 version", file=sys.stderr)
            return 64
        scopes = {base_ref: True, f"aegis-app/libpq5={libpq}": False}  # True: must be inherited
        if len(sys.argv) != 7:
            print("an app-image artifact needs the SBOM of its pinned base image", file=sys.stderr)
            return 64
        base = json.loads(Path(sys.argv[6]).read_text(encoding="utf-8"))
        inherited = {_component_key(c) for c in _components(base.get("components", []))}
        print("base image SBOM:", sys.argv[6], len(inherited), "components")
    scan = json.loads(Path(scan_path).read_text(encoding="utf-8"))
    disp = json.loads(Path(disp_path).read_text(encoding="utf-8"))
    for d in disp["dispositions"]:
        missing = [k for k in REQUIRED if not d.get(k)]
        if missing:
            print(f"invalid disposition {d.get('id')}/{d.get('package')}: missing {missing}")
            return 1
    in_scope = {
        (d["id"], d["package"], d["version"]): d
        for d in disp["dispositions"]
        if d["artifact"] in scopes and platform in d["platforms"]
    }
    by_name = collections.defaultdict(list)
    for d in disp["dispositions"]:
        by_name[(d["id"], d["package"])].append(d)

    db = scan.get("descriptor", {}).get("db", {})
    status = db.get("status") if isinstance(db.get("status"), dict) else db
    print("artifact:", artifact, "platform:", platform)
    print("grype db:", json.dumps({k: status.get(k) for k in ("built", "schemaVersion", "valid")}))
    matches = scan["matches"]
    print(
        len(matches),
        "matches in the raw report",
        dict(collections.Counter(m["vulnerability"]["severity"] for m in matches)),
    )
    fixable, undisposed, out_of_scope, seen = [], [], [], set()
    not_inherited: list[tuple[str, str, str]] = []
    for m in sorted(matches, key=lambda m: (m["artifact"]["name"], m["vulnerability"]["id"], m["artifact"]["version"])):
        v, a = m["vulnerability"], m["artifact"]
        state = (v.get("fix") or {}).get("state", "unknown")
        key = (v["id"], a["name"], a["version"])
        d = in_scope.get(key) if v["severity"] in GATED else None
        if d is not None and inherited is not None:
            want = scopes[d["artifact"]]
            if (_artifact_key(a) in inherited) != want:
                where = "inherited from the pinned base" if not want else "added on top of the pinned base"
                print(f"scope mismatch: {a['name']} {a['version']} is {where}; disposition is {d['artifact']}")
                not_inherited.append(key)
                d = None
        label = d["disposition"] if d else ("MISSING" if v["severity"] in GATED else "-")
        print(
            f"{v['severity']:10} {v['id']:20} {a['name']} {a['version']} type={a.get('type')} "
            f"fix={state} disposition={label}"
        )
        if v["severity"] not in GATED:
            continue
        seen.add(key)
        if state == "fixed":
            fixable.append(key)
        elif d is None:
            undisposed.append(key)
            for other in by_name.get(key[:2], []):
                out_of_scope.append((key, other))
    for key, other in out_of_scope:
        print(
            "out of scope:",
            *key,
            "has a disposition only for",
            f"version={other['version']} artifact={other['artifact']} platforms={other['platforms']}",
        )
    stale = sorted(set(in_scope) - seen)
    for key in stale:
        print("stale disposition (no longer matched):", *key)
    print(
        f"fixable Critical/High: {len(fixable)}; without in-scope disposition: {len(undisposed)}; "
        f"out of scope: {len(out_of_scope)}; stale: {len(stale)}"
        + (f"; layer scope mismatch: {len(not_inherited)}" if inherited is not None else "")
    )
    if variant != "system":
        print("development image: reported only, not gated")
        return 0
    return 1 if fixable or undisposed else 0


if __name__ == "__main__":
    sys.exit(main())
