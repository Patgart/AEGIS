#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Compare a pinned official image with its remediation candidate (PO-013 F-018 study, carried
into the PO-014 candidate suite).

Usage: compare.py <official prefix> <candidate prefix>   (reads <prefix>.grype.json, <prefix>.cdx.json)

Prints raw match counts, fixable Critical/High per image, the Critical/High findings of the
derived image that the official image does not have (by vulnerability and package), the findings
carried over at an upgraded package version (they need a disposition scoped to the new version),
and the SBOM component changes. Exit 1 if the derived image has a fixable Critical/High match or a
Critical/High finding for a vulnerability and package the official image lacks; otherwise 0.
This is comparison evidence only: it does not replace the scan gate
(deploy/security/check-scan.py, which gates the candidate under its own dispositions) and
approves nothing.
"""

import collections
import json
import sys

GATED = ("Critical", "High")


def load(prefix: str) -> tuple[dict, dict]:
    with open(prefix + ".grype.json", encoding="utf-8") as g, open(prefix + ".cdx.json", encoding="utf-8") as c:
        return json.load(g), json.load(c)


def components(items: list[dict]) -> dict[tuple[str, str], set[str]]:
    out: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    stack = list(items)
    while stack:
        c = stack.pop()
        stack.extend(c.get("components", []))
        purl = c.get("purl", "")
        kind = purl[4 : purl.index("/")] if purl.startswith("pkg:") and "/" in purl else c.get("type", "")
        out[(kind, c.get("name", ""))].add(c.get("version", ""))
    return out


def summary(label: str, scan: dict) -> tuple[set, set]:
    matches = scan["matches"]
    sev = collections.Counter(m["vulnerability"]["severity"] for m in matches)
    gated, fixable = set(), set()
    for m in matches:
        v, a = m["vulnerability"], m["artifact"]
        if v["severity"] not in GATED:
            continue
        key = (v["id"], a["name"], a["version"])
        gated.add(key)
        if (v.get("fix") or {}).get("state") == "fixed":
            fixable.add((*key, ",".join(v["fix"].get("versions", []))))
    db = scan.get("descriptor", {}).get("db", {})
    status = db.get("status") if isinstance(db.get("status"), dict) else db
    print(
        f"{label}: {len(matches)} matches {dict(sev)}; Critical/High {len(gated)}; fixable Critical/High {len(fixable)}"
    )
    print(f"{label}: grype db built {status.get('built')}")
    return gated, fixable


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 64
    (os_, oc), (ds, dc) = load(sys.argv[1]), load(sys.argv[2])
    og, of = summary("official", os_)
    dg, df = summary("derived", ds)
    for key in sorted(df):
        print("derived FIXABLE:", *key)
    official_pairs = {k[:2] for k in og}
    new = sorted(k for k in dg if k[:2] not in official_pairs)
    for key in new:
        print("derived NEW Critical/High:", *key)
    for key in sorted(k for k in dg - og if k[:2] in official_pairs):
        print("derived carried over at another package version:", *key)
    print(f"official fixable Critical/High resolved in derived: {len({k[:3] for k in of} - dg)} of {len(of)}")
    oc_, dc_ = components(oc.get("components", [])), components(dc.get("components", []))
    for k in sorted(set(oc_) | set(dc_)):
        if oc_.get(k) != dc_.get(k):
            print("component change:", *k, sorted(oc_.get(k, [])), "->", sorted(dc_.get(k, [])))
    return 1 if df or new else 0


if __name__ == "__main__":
    sys.exit(main())
