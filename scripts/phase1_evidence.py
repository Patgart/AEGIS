#!/usr/bin/env python3
"""Phase 1 evidence report (WP-007, Developer 1 part).

Reads a pytest JUnit XML report (``pytest --junitxml``) and the traceability map
in docs/quality/phase1-traceability.json and prints a Markdown table with a
pass/fail verdict per acceptance criterion for one revision.

A criterion is PASS only when every mapped backend test ran and passed. A mapped
test that is absent from the report or was skipped makes it INCOMPLETE (a skipped
PostgreSQL test is not evidence); any failure or error makes it FAIL. CI jobs in
the map are listed for the reader; their result is the job status on the same
revision, which this script does not see.

Usage:
    python3 scripts/phase1_evidence.py --junit backend/junit.xml \
        [--map docs/quality/phase1-traceability.json] [--revision SHA] [--strict]

--strict exits 1 unless every criterion with backend tests is PASS.
Standard library only, so it runs anywhere CI has a Python.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_PARAM = re.compile(r"\[.*\]$")


def load_results(junit: Path) -> dict[str, str]:
    """Map ``tests/x/test_y.py::test_name`` to passed|failed|skipped.

    Parametrized cases collapse onto their function: failed beats skipped beats
    passed, so one failing case fails the function.
    """
    rank = {"passed": 0, "skipped": 1, "failed": 2}
    results: dict[str, str] = {}
    for case in ET.parse(junit).getroot().iter("testcase"):  # noqa: S314
        classname = case.get("classname", "")
        name = _PARAM.sub("", case.get("name", ""))
        # pytest writes classname as the dotted module path, plus the class for
        # tests inside classes; the map only names module-level functions.
        key = classname.replace(".", "/") + ".py::" + name
        if case.find("failure") is not None or case.find("error") is not None:
            outcome = "failed"
        elif case.find("skipped") is not None:
            outcome = "skipped"
        else:
            outcome = "passed"
        if rank[outcome] >= rank.get(results.get(key, "passed"), 0):
            results[key] = outcome
    return results


def verdict(tests: list[str], results: dict[str, str]) -> tuple[str, dict[str, int]]:
    counts = {"passed": 0, "failed": 0, "skipped": 0, "missing": 0}
    for test in tests:
        counts[results.get(test, "missing")] += 1
    if not tests:
        return "n/a (CI job / browser evidence)", counts
    if counts["failed"]:
        return "FAIL", counts
    if counts["skipped"] or counts["missing"]:
        return "INCOMPLETE", counts
    return "PASS", counts


def render(mapping: dict, results: dict[str, str], revision: str) -> tuple[str, bool]:
    lines = [
        f"## {mapping.get('title', 'Phase 1 backend evidence')} ({revision})",
        "",
        "| Criterion | Verdict | Passed | Failed | Skipped | Missing | CI jobs |",
        "|---|---|---|---|---|---|---|",
    ]
    problems: list[str] = []
    ok = True
    for key, entry in mapping["criteria"].items():
        tests = entry.get("backend_tests", [])
        result, c = verdict(tests, results)
        if tests and result != "PASS":
            ok = False
            problems += [
                f"- {key}: `{t}` {results.get(t, 'missing')}"
                for t in tests
                if results.get(t, "missing") != "passed"
            ]
        jobs = ", ".join(entry.get("ci_jobs", [])) or "-"
        lines.append(
            f"| {key} {entry['title']} | **{result}** | {c['passed']} | "
            f"{c['failed']} | {c['skipped']} | {c['missing']} | {jobs} |"
        )
    if problems:
        lines += ["", "### Not passing", "", *problems]
    notes = [f"- {k}: {e['note']}" for k, e in mapping["criteria"].items() if e.get("note")]
    if notes:
        lines += ["", "### Notes", "", *notes]
    return "\n".join(lines) + "\n", ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--map", type=Path, default=ROOT / "docs/quality/phase1-traceability.json")
    parser.add_argument("--revision", default="working tree")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    mapping = json.loads(args.map.read_text(encoding="utf-8"))
    report, ok = render(mapping, load_results(args.junit), args.revision)
    sys.stdout.write(report)
    return 0 if ok or not args.strict else 1


if __name__ == "__main__":
    sys.exit(main())
