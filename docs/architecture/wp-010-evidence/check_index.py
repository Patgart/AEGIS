# SPDX-License-Identifier: AGPL-3.0-only
"""WP-010 evidence index check (COORD-20261222-PO-023, DEV-070). Offline, standard library.

1. Coverage: every v0.1 acceptance criterion in project/ACCEPTANCE_CRITERIA.md (rows whose
   milestone column is v0.1), every scenario named in the v0.1 gate row, the WP-010 anchors
   (NFR-001, NFR-005, SEC-009, TGT-001, TGT-006, DEC-050) and REL-001 to REL-008 of
   project/DEFINITION_OF_DONE.md are named in the index.
2. Links: every relative Markdown link in the given documents resolves to a file in the
   repository, and every #fragment to a heading of the target (GitHub heading slugs).

Usage (repository root): python3 -I -B docs/architecture/wp-010-evidence/check_index.py [DOC...]
Default document: docs/architecture/WP-010-foundation-evidence-index.md. Exit 1 on any gap.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INDEX = ROOT / "docs/architecture/WP-010-foundation-evidence-index.md"
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
ANCHORS = ("NFR-001", "NFR-005", "SEC-009", "TGT-001", "TGT-006", "DEC-050")


def slug(heading: str) -> str:
    text = heading.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)  # GitHub drops punctuation except - and _
    return text.replace(" ", "-")


def headings(path: Path) -> set[str]:
    found: dict[str, int] = {}
    out = set()
    in_code = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if in_code or not line.startswith("#"):
            continue
        base = slug(line.lstrip("#"))
        n = found.get(base, 0)
        found[base] = n + 1
        out.add(base if n == 0 else f"{base}-{n}")
    return out


def required_ids() -> list[str]:
    ac = (ROOT / "project/ACCEPTANCE_CRITERIA.md").read_text(encoding="utf-8")
    ids = re.findall(r"^\| (AC-[A-Z]+-\d+) \| [^|]+ \| v0\.1 \|", ac, re.M)
    gate = re.search(r"^\| v0\.1 \| WP-010 \| ([^|]+)\|", ac, re.M)
    if not ids or gate is None:
        raise SystemExit("could not read the v0.1 criteria or gate row")
    scenarios = []
    for part in re.findall(r"SC-[\d, ]+", gate.group(1)):
        scenarios += [f"SC-{n.strip()}" for n in part[3:].split(",") if n.strip()]
    dod = (ROOT / "project/DEFINITION_OF_DONE.md").read_text(encoding="utf-8")
    rel = re.findall(r"\*\*(REL-\d{3}):\*\*", dod)
    return ids + scenarios + list(ANCHORS) + rel


def check_links(doc: Path) -> list[str]:
    problems = []
    text = doc.read_text(encoding="utf-8")
    for target in LINK.findall(text):
        if re.match(r"[a-z]+:", target):
            continue  # external links are not checked offline
        path, _, frag = target.partition("#")
        dest = (doc.parent / path).resolve() if path else doc
        if not dest.exists():
            problems.append(f"{doc.name}: missing {target}")
            continue
        if frag and dest.suffix == ".md" and frag not in headings(dest):
            problems.append(f"{doc.name}: no heading #{frag} in {path or doc.name}")
    return problems


def main(argv: list[str]) -> int:
    docs = [Path(a).resolve() for a in argv[1:]] or [INDEX]
    index_text = INDEX.read_text(encoding="utf-8")
    missing = [i for i in required_ids() if not re.search(rf"\b{re.escape(i)}\b", index_text)]
    ids = required_ids()
    print(f"coverage: {len(ids) - len(missing)}/{len(ids)} required identifiers named")
    for i in missing:
        print(f"MISSING {i}")
    problems = []
    for doc in docs:
        found = check_links(doc)
        links = len(LINK.findall(doc.read_text(encoding="utf-8")))
        print(f"links: {doc.relative_to(ROOT)}: {links} links, {len(found)} problems")
        problems += found
    for p in problems:
        print(f"BROKEN {p}")
    ok = not missing and not problems
    print(f"WP-010 index check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
