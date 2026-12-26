# SPDX-License-Identifier: AGPL-3.0-only
"""Per-case mapping of a grouped deployment run to an ungrouped baseline (F-100, PO-013 item 1).

Usage: python3 -I -B group-map.py <baseline account.md> <group account.md>... > <table.md>

Each input is the output of ``account.py`` for one job (the baseline: one ungrouped job; the
groups: the core, identity and scan jobs of the same platform). Every baseline section must
appear in exactly one group, except the prologue and teardown sections that every group runs
(00, 10, 15, 20, 99). For each section the table shows the baseline counts and the counts of the
group that ran it, and the difference; prologue and teardown sections are shown per group.
Exit status 1 if a baseline section is missing, runs in two groups, or a group has a section the
baseline does not have. Counts may differ where the change under test adds or removes cases; the
table shows those differences, it does not hide them. Standard library only; explicit UTF-8.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROW = re.compile(r"^\| (\d\d-[a-z0-9-]+) \| (\d+) \| (\d+) \| (\d+) \|$")
SHARED = ("00-", "10-", "15-", "20-", "99-")


def table(path: str) -> dict[str, tuple[int, int, int]]:
    rows = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        m = ROW.match(line.strip())
        if m:
            rows[m[1]] = (int(m[2]), int(m[3]), int(m[4]))
    if not rows:
        raise SystemExit(f"{path}: no section rows")
    return rows


def main() -> int:
    base, groups = table(sys.argv[1]), {Path(p).stem: table(p) for p in sys.argv[2:]}
    problems = []
    print("| Section | Baseline ok / mismatch / info | Group | Group ok / mismatch / info | Δ ok |")
    print("|---|---|---|---|---|")
    for section in sorted(set(base) | {s for g in groups.values() for s in g}):
        owners = [name for name, rows in groups.items() if section in rows]
        b = base.get(section)
        if b is None:
            problems.append(f"{section}: not in the baseline (groups {owners})")
        if section.startswith(SHARED):
            if len(owners) != len(groups):
                problems.append(f"{section}: shared section missing from a group ({owners})")
        elif len(owners) != 1:
            problems.append(f"{section}: in {len(owners)} groups ({owners}), expected exactly one")
        for name in owners:
            g = groups[name][section]
            delta = "" if b is None else f"{g[0] - b[0]:+d}"
            shown = "-" if b is None else " / ".join(map(str, b))
            print(f"| {section} | {shown} | {name} | {' / '.join(map(str, g))} | {delta} |")
        if not owners:
            print(f"| {section} | {' / '.join(map(str, b))} | **none** | - | - |")
    totals = [sum(r[i] for s, r in g.items() if not s.startswith(SHARED)) for g in groups.values() for i in range(3)]
    own = [sum(totals[i::3]) for i in range(3)]
    shared = [sum(r[i] for s, r in base.items() if s.startswith(SHARED)) for i in range(3)]
    print()
    print(f"Group-owned sections: {own[0]} ok / {own[1]} mismatch / {own[2]} info; "
          f"baseline without shared sections: "
          f"{sum(r[0] for s, r in base.items() if not s.startswith(SHARED))} / "
          f"{sum(r[1] for s, r in base.items() if not s.startswith(SHARED))} / "
          f"{sum(r[2] for s, r in base.items() if not s.startswith(SHARED))}; "
          f"shared sections in the baseline: {shared[0]} / {shared[1]} / {shared[2]} (run once per group).")
    for p in problems:
        print(f"PROBLEM: {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
