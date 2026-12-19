#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""TEST ONLY (F-038): per-finding mapping of selected vulnerabilities across raw Grype reports.

Usage: finding-map.py <dispositions.json> <platform> <CVE,CVE,...> <label>=<artifact>=<grype.json>...

For every listed vulnerability and every report: each raw match (package, version, type, fix
state, file locations and image layers) and the disposition entry that covers it, if any
(package, version, artifact scope and platform must all match). Informational: the gate itself
is check-scan.py. Exit 1 only when a report cannot be read.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def scopes(artifact: str) -> set[str]:
    """``aegis-app/base=X;libpq5=Y`` is scoped as ``aegis-app/base=X`` and ``aegis-app/libpq5=Y``
    (which layer a component belongs to is decided by check-scan.py); others are themselves."""
    first, *rest = artifact.split(";")
    prefix = first.split("/", 1)[0] + "/" if first.startswith("aegis-app/") else ""
    return {artifact, first, *(prefix + r for r in rest)}


def main(argv: list[str]) -> int:
    if len(argv) < 5:
        print(__doc__, file=sys.stderr)
        return 2
    dispositions = json.loads(Path(argv[1]).read_text(encoding="utf-8"))["dispositions"]
    platform, wanted = argv[2], [v for v in argv[3].split(",") if v]
    reports = []
    for spec in argv[4:]:
        label, _, rest = spec.partition("=")
        artifact, _, path = rest.rpartition("=")  # artifact references contain "=" themselves
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"cannot read {label}: {exc}")
            return 1
        db = data.get("descriptor", {}).get("db", {})
        built = db.get("built") or db.get("status", {}).get("built")
        print(f"report {label}: artifact {artifact}; scanner {data.get('descriptor', {}).get('version')} db {built}")
        reports.append((label, artifact, data.get("matches", [])))
    for vuln in wanted:
        print(f"== {vuln}")
        for label, artifact, matches in reports:
            hits = [m for m in matches if m.get("vulnerability", {}).get("id") == vuln]
            if not hits:
                print(f"  {label}: not reported")
                continue
            for m in hits:
                a = m.get("artifact", {})
                v = m.get("vulnerability", {})
                locs = sorted({(loc.get("path"), (loc.get("layerID") or "")[:19]) for loc in a.get("locations", [])})
                cover = [
                    d
                    for d in dispositions
                    if d["id"] == vuln
                    and d["package"] == a.get("name")
                    and d["version"] == a.get("version")
                    and d["artifact"] in scopes(artifact)
                    and platform in d["platforms"]
                ]
                state = f"{cover[0]['disposition']} (scope {cover[0]['artifact'][:60]}…)" if cover else "none in scope"
                print(
                    f"  {label}: {a.get('name')} {a.get('version')} type={a.get('type')} severity={v.get('severity')} "
                    f"fix={v.get('fix', {}).get('state')} disposition={state}"
                )
                for path, layer in locs:
                    print(f"      at {path} layer {layer}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
