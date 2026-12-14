#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Vulnerability scan gate for one deployed image (SEC-009 policy, PO-010, PO-012 F-017).

Usage: check-scan.py <grype.json> <dispositions.json> <artifact> <platform> <system|binary>

  artifact   the scanned image's pinned identity, e.g. "postgres:18-trixie@sha256:..." or,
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
"""

import collections
import json
import sys
from pathlib import Path

GATED = ("Critical", "High")
REQUIRED = ("id", "package", "version", "artifact", "platforms", "disposition", "applicability")


def main() -> int:
    if len(sys.argv) != 6:
        print(__doc__, file=sys.stderr)
        return 64
    scan_path, disp_path, artifact, platform, variant = sys.argv[1:6]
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
        if d["artifact"] == artifact and platform in d["platforms"]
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
    for m in sorted(matches, key=lambda m: (m["artifact"]["name"], m["vulnerability"]["id"], m["artifact"]["version"])):
        v, a = m["vulnerability"], m["artifact"]
        state = (v.get("fix") or {}).get("state", "unknown")
        key = (v["id"], a["name"], a["version"])
        d = in_scope.get(key) if v["severity"] in GATED else None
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
    )
    if variant != "system":
        print("development image: reported only, not gated")
        return 0
    return 1 if fixable or undisposed else 0


if __name__ == "__main__":
    sys.exit(main())
