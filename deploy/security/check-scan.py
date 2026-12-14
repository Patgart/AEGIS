#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Vulnerability scan gate for the AEGIS application image (SEC-009 policy, PO-010).

Usage: check-scan.py <grype.json> <dispositions.json> <system|binary>

Fails (exit 1) if any Critical or High match has a fix available, or if any Critical or High
match has no disposition for that vulnerability and package. Dispositions are explanations
reviewed by the PO, not ignore rules: they never hide a match from the report, and every
disposition that no longer matches anything is reported as stale. A development image
(binary) is reported but never gated as release evidence.
"""

import collections
import json
import sys
from pathlib import Path


def main() -> int:
    scan_path, disp_path, variant = sys.argv[1:4]
    scan = json.loads(Path(scan_path).read_text(encoding="utf-8"))
    disp = json.loads(Path(disp_path).read_text(encoding="utf-8"))
    entries = {(d["id"], d["package"]): d for d in disp["dispositions"]}
    db = scan.get("descriptor", {}).get("db", {})
    print("grype db:", json.dumps({k: db.get(k) for k in ("built", "schemaVersion", "status")}))
    matches = scan["matches"]
    print(len(matches), "matches", dict(collections.Counter(m["vulnerability"]["severity"] for m in matches)))
    fixable, undisposed, seen = [], [], set()
    for m in sorted(matches, key=lambda m: (m["artifact"]["name"], m["vulnerability"]["id"])):
        v, a = m["vulnerability"], m["artifact"]
        if v["severity"] not in ("Critical", "High"):
            continue
        state = (v.get("fix") or {}).get("state", "unknown")
        key = (v["id"], a["name"])
        seen.add(key)
        d = entries.get(key)
        print(
            f"{v['severity']:8} {v['id']:20} {a['name']} {a['version']} fix={state} "
            f"disposition={d['disposition'] if d else 'MISSING'}"
        )
        if state == "fixed":
            fixable.append(key)
        elif d is None:
            undisposed.append(key)
    stale = sorted(set(entries) - seen)
    for key in stale:
        print("stale disposition (no longer matched):", *key)
    print(f"fixable Critical/High: {len(fixable)}; without disposition: {len(undisposed)}; stale: {len(stale)}")
    if variant != "system":
        print("development image: reported only, not gated")
        return 0
    return 1 if fixable or undisposed else 0


if __name__ == "__main__":
    sys.exit(main())
