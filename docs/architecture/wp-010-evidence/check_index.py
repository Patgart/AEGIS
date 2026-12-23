# SPDX-License-Identifier: AGPL-3.0-only
"""WP-010 evidence index check (COORD-20261222-PO-023, DEV-070; F-074 correction PO-025, DEV-074).

Offline, standard library.

1. Coverage: every required identifier has a **substantive row** in the index, not merely a
   mention. Required are every v0.1 acceptance criterion in project/ACCEPTANCE_CRITERIA.md
   (rows whose milestone column is v0.1), every scenario of the v0.1 gate row, the WP-010
   anchors (NFR-001, NFR-005, SEC-009, TGT-001, TGT-006, DEC-050) and REL-001 to REL-008 of
   project/DEFINITION_OF_DONE.md. A substantive row is a Markdown table row whose first cell
   starts with the identifier, alone or in a leading "ID / ID" list (for example
   "NFR-005 / SC-19 (core only) ..."), and whose other cells are all non-empty. A scenario
   that carries a qualifier in the gate row ("19 (core only)") must carry the same qualifier in
   its row's first cell.
2. Links: every relative Markdown link in the given documents resolves to a file in the
   repository, and every #fragment to a heading of the target (GitHub heading slugs).

Parser limits (deliberate, documented for the PO):
- The gate row is the single table row starting "| v0.1 | WP-010 |"; its scenario list is the
  first "SC-" run: two-digit numbers separated by commas, each optionally followed by one
  parenthesised qualifier, ending at the first token that is neither. Ranges ("SC-01 to 03")
  and a second "SC-" run in the same cell are not read; the check fails if the run is empty.
- Criteria rows are read only in the "| AC-XXX-NNN | ... | v0.1 |" shape; REL items only as
  "**REL-NNN:**". A change of those shapes makes the check fail (no criteria read) rather than
  pass silently.
- Index rows are single-line table rows; a row split across lines or a list item does not count.
- Links: inline Markdown links only (no reference-style links, no HTML anchors); external
  (scheme) links are not checked offline; heading slugs follow GitHub's rules for ASCII text.

Usage (repository root):
  python3 -I -B docs/architecture/wp-010-evidence/check_index.py [DOC...]
  python3 -I -B docs/architecture/wp-010-evidence/check_index.py --self-test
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
ID = r"[A-Z]+(?:-[A-Z]+)*-\d+"
SCENARIO_RUN = re.compile(r"SC-(\d{2}(?:\s*\([^)]*\))?(?:\s*,\s*\d{2}(?:\s*\([^)]*\))?)*)")
SCENARIO_ITEM = re.compile(r"(\d{2})(?:\s*\(([^)]*)\))?")
LEADING_IDS = re.compile(rf"^({ID}(?:\s*/\s*{ID})*)")

Required = list[tuple[str, str | None]]  # (identifier, qualifier)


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


def gate_scenarios(ac_text: str) -> Required:
    gates = re.findall(r"^\| v0\.1 \| WP-010 \| ([^|]+)\|", ac_text, re.M)
    if len(gates) != 1:
        raise SystemExit(f"expected one v0.1 WP-010 gate row, found {len(gates)}")
    run = SCENARIO_RUN.search(gates[0])
    if run is None:
        raise SystemExit("no scenario list in the v0.1 gate row")
    out: Required = []
    for number, qualifier in SCENARIO_ITEM.findall(run.group(1)):
        out.append((f"SC-{number}", qualifier.strip() or None))
    return out


def required_ids(ac_text: str, dod_text: str) -> Required:
    ids = re.findall(r"^\| (AC-[A-Z]+-\d+) \| [^|]+ \| v0\.1 \|", ac_text, re.M)
    rel = re.findall(r"\*\*(REL-\d{3}):\*\*", dod_text)
    if not ids or not rel:
        raise SystemExit("could not read the v0.1 criteria or the REL items")
    plain = [(i, None) for i in ids]
    return plain + gate_scenarios(ac_text) + [(a, None) for a in ANCHORS] + [(r, None) for r in rel]


def rows(index_text: str) -> list[list[str]]:
    out = []
    for line in index_text.splitlines():
        if line.startswith("| ") and line.rstrip().endswith("|"):
            out.append([c.strip() for c in line.strip()[1:-1].split("|")])
    return out


def row_problem(index_text: str, ident: str, qualifier: str | None) -> str | None:
    """None when a substantive row exists, else the reason."""
    mentioned = re.search(rf"\b{re.escape(ident)}\b", index_text) is not None
    for cells in rows(index_text):
        lead = LEADING_IDS.match(cells[0])
        if lead is None or ident not in re.split(r"\s*/\s*", lead.group(1)):
            continue
        if len(cells) < 3 or any(not c for c in cells[1:]):
            return f"{ident}: row has empty cells"
        if qualifier and f"({qualifier})" not in cells[0]:
            return f"{ident}: row lacks the gate qualifier ({qualifier})"
        return None
    return f"{ident}: {'mentioned only, no row' if mentioned else 'not named'}"


def coverage(index_text: str, required: Required) -> list[str]:
    found = (row_problem(index_text, i, q) for i, q in required)
    return [p for p in found if p]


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


def sources() -> tuple[str, str, str]:
    read = lambda p: (ROOT / p).read_text(encoding="utf-8")  # noqa: E731
    return (
        read("project/ACCEPTANCE_CRITERIA.md"),
        read("project/DEFINITION_OF_DONE.md"),
        INDEX.read_text(encoding="utf-8"),
    )


def drop_row(text: str, ident: str) -> str:
    keep = [ln for ln in text.splitlines() if not re.match(rf"\| (?:{ID} / )*{ident}\b", ln)]
    return "\n".join(keep) + "\n"


def self_test() -> int:
    """Mutations of the real index and gate row; each must change the outcome as stated."""
    ac, dod, index = sources()
    req = required_ids(ac, dod)
    scenarios = gate_scenarios(ac)
    cases = [
        ("unmodified index passes", index, ac, []),
        ("delete only the SC-22 row", drop_row(index, "SC-22"), ac, ["SC-22: "]),
        ("delete only the SC-01 row", drop_row(index, "SC-01"), ac, ["SC-01: mentioned only"]),
        ("delete the AC-ADM-020 row", drop_row(index, "AC-ADM-020"), ac, ["AC-ADM-020: "]),
        ("delete the REL-008 row", drop_row(index, "REL-008"), ac, ["REL-008: "]),
        (
            "drop the SC-19 qualifier from its row",
            index.replace("SC-19 (core only)", "SC-19", 1),
            ac,
            ["SC-19: row lacks the gate qualifier (core only)"],
        ),
        (
            "empty the evidence cell of the SC-22 row",
            re.sub(r"(\| SC-22 [^|]*\| P \|)[^|]*\|", r"\1 |", index, count=1),
            ac,
            ["SC-22: row has empty cells"],
        ),
        (
            "gate row gains SC-23 that the index lacks",
            index,
            ac.replace("19 (core only), 22.", "19 (core only), 22, 23.", 1),
            ["SC-23: not named"],
        ),
    ]
    ok = True
    print(
        f"gate scenarios derived: {', '.join(i + (f' ({q})' if q else '') for i, q in scenarios)}"
    )
    if [i for i, _ in scenarios] != ["SC-01", "SC-02", "SC-16", "SC-18", "SC-19", "SC-22"]:
        print("FAIL derived scenarios differ from SC-01/02/16/18/19/22")
        ok = False
    for name, text, ac_text, expected in cases:
        got = coverage(text, required_ids(ac_text, dod) if ac_text is not ac else req)
        good = len(got) == len(expected) and all(
            g.startswith(e) for g, e in zip(got, expected, strict=True)
        )
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: {got or 'no gap'}")
    print(f"self-test: {'PASS' if ok else 'FAIL'} ({len(cases)} cases)")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return self_test()
    docs = [Path(a).resolve() for a in argv[1:]] or [INDEX]
    ac, dod, index = sources()
    required = required_ids(ac, dod)
    missing = coverage(index, required)
    print(f"coverage: {len(required) - len(missing)}/{len(required)} required rows present")
    print(
        f"gate scenarios: {', '.join(i + (f' ({q})' if q else '') for i, q in gate_scenarios(ac))}"
    )
    for m in missing:
        print(f"MISSING {m}")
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
