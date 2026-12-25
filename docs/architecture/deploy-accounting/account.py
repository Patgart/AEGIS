# SPDX-License-Identifier: AGPL-3.0-only
"""Per-check accounting of a deployment-suite job log (COORD-20261222-PO-001: "account for
deployment failures separately"; the cause is not assumed).

Usage: python3 -I -B account.py <job log> <job id> <run id> <revision> >> <record.md>

Reads the GitHub Actions job log of ``deploy.yml`` (``gh api .../actions/jobs/<id>/logs``),
counts every recorded expectation per section (ok, mismatch, info), lists every mismatch
with its command reduced to the tool and its arguments' file names, and for every vulnerability
gate (``check-scan.py``) in a failing check prints the gate's own summary line and the
Critical/High matches it reported without an in-scope disposition or with a fix available.
Standard library only; explicit UTF-8.
"""

from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")
COMMAND = re.compile(r"^--- \[[^\]]+\] \$ (.*)$")
STATUS = re.compile(r"^--- exit=(\S+) expected=(\S+) (ok|MISMATCH|info)\b")
SECTION = re.compile(r"^### (\d\d-[a-z0-9-]+) ")
GROUP = re.compile(r"^##\[group\](\d\d-[a-z0-9-]+)\.log$")


def short(command: str) -> str:
    command = re.sub(r"/home/runner/work/[^ ]*/", "", command)
    return command[:240]


def main() -> int:
    log, job, run, revision = sys.argv[1:5]
    # GitHub log chunks can start with a byte order mark before the timestamp (DEV-094, DEV-097):
    # strip it first, or that line keeps its timestamp and its status is not counted.
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    lines = [STAMP.sub("", line.lstrip("\ufeff")) for line in text.splitlines()]
    counts: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    mismatches: list[tuple[str, str, str, list[str]]] = []
    section = None
    command = ""
    output: list[str] = []
    in_group = False
    for line in lines:
        group = GROUP.match(line)
        if group:
            section, in_group, output = group.group(1), True, []
            continue
        if line.startswith("##[endgroup]"):
            in_group = False
            continue
        if not in_group:
            continue
        head = SECTION.match(line)
        if head:
            section = head.group(1)
            continue
        started = COMMAND.match(line)
        if started:
            command, output = started.group(1), []
            continue
        status = STATUS.match(line)
        if status and section:
            exit_code, expected, verdict = status.groups()
            counts[section][verdict] += 1
            if verdict == "MISMATCH":
                mismatches.append((section, f"exit={exit_code} expected{expected}", short(command), output))
            output = []
            continue
        output.append(line)
    print(f"\n## Job {job} (run {run}, revision `{revision}`)\n")
    print("| Section | ok | mismatch | info |")
    print("|---|---|---|---|")
    for name in sorted(counts):
        c = counts[name]
        print(f"| {name} | {c['ok']} | {c['MISMATCH']} | {c['info']} |")
    total = collections.Counter()
    for c in counts.values():
        total.update(c)
    print(f"| **total** | {total['ok']} | {total['MISMATCH']} | {total['info']} |")
    print(f"\nMismatches: {len(mismatches)}\n")
    for name, result, command, out in mismatches:
        print(f"- `{name}` {result}: `{command}`")
        for line in out:
            if line.startswith(("artifact:", "grype db:", "fixable Critical/High")) or "matches in the raw report" in line:
                print(f"  - {line}")
        gated = [l for l in out if re.match(r"^(Critical|High)\s", l) and ("disposition=MISSING" in l or "fix=fixed" in l)]
        if gated:
            print(f"  - Critical/High lines failing the gate: {len(gated)}; first 5:")
            for line in gated[:5]:
                print(f"    - `{' '.join(line.split())}`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
