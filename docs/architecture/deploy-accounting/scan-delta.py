#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Compare the section 90 policy-scan matches of two deploy job logs (evidence helper, DEV-095).

Usage: scan-delta.py <before-job-log> <after-job-log> [--min Medium]

Reads GitHub job logs (`gh api repos/<repo>/actions/jobs/<id>/logs`), groups every policy-scan
line (severity, advisory, package, version, type, fix state, disposition) by the report it belongs
to (the `<name>.grype.json` named by the preceding suite command), and prints the matches at or
above the given severity that were added or removed per report. Log chunks may start with a byte
order mark, which is removed before the timestamp prefix is stripped.
"""

import argparse
import collections
import re

LEVELS = ["Negligible", "Unknown", "Low", "Medium", "High", "Critical"]
MATCH = re.compile(
    r"^(Negligible|Low|Medium|High|Critical|Unknown)\s+(\S+)\s+(\S+) (\S+) type=(\S+) fix=(\S+) disposition=(\S+)"
)
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z ")


def matches(path: str) -> dict[str, set[tuple[str, ...]]]:
    out: dict[str, set[tuple[str, ...]]] = collections.defaultdict(set)
    report = "(before any report)"
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = STAMP.sub("", raw.lstrip("\ufeff").rstrip("\n"), count=1).lstrip(
                "\ufeff"
            )
            if line.startswith("--- [") and "$ " in line:
                m = re.search(r"([\w.-]+)\.grype\.json", line)
                if m:
                    report = m.group(1)
                continue
            m = MATCH.match(line)
            if m:
                out[report].add(m.groups())
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--min", default="Medium", choices=LEVELS)
    a = p.parse_args()
    floor = LEVELS.index(a.min)
    before, after = matches(a.before), matches(a.after)
    for report in sorted(set(before) | set(after)):
        keep = {
            m
            for m in after.get(report, set()) | before.get(report, set())
            if LEVELS.index(m[0]) >= floor
        }
        added = sorted(m for m in keep if m not in before.get(report, set()))
        removed = sorted(m for m in keep if m not in after.get(report, set()))
        print(
            f"== {report}: {len(before.get(report, ()))} -> {len(after.get(report, ()))} matches; +{len(added)} -{len(removed)} at {a.min} or above"
        )
        for sign, rows in (("+", added), ("-", removed)):
            for sev, adv, pkg, ver, typ, fix, disp in rows:
                print(
                    f"  {sign} {sev:8} {adv:18} {pkg} {ver} type={typ} fix={fix} disposition={disp}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
