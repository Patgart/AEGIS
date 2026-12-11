"""WP-007/WP-008: every test named in the traceability maps exists.

Keeps the acceptance map honest when tests are renamed or removed.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
QUALITY = BACKEND.parent / "docs" / "quality"
MAP = QUALITY / "phase1-traceability.json"
MAPS = (MAP, QUALITY / "wp008-traceability.json")


def _test_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.startswith("test_")
    }


def test_every_mapped_test_exists() -> None:
    missing = []
    for path_map in MAPS:
        missing += _missing(json.loads(path_map.read_text(encoding="utf-8"))["criteria"])
    assert missing == []


def _missing(criteria: dict[str, dict[str, list[str]]]) -> list[str]:
    missing = []
    for criterion, entry in criteria.items():
        for test_id in entry["backend_tests"]:
            file, _, name = test_id.partition("::")
            path = BACKEND / file
            if not path.is_file() or name not in _test_functions(path):
                missing.append(f"{criterion}: {test_id}")
    return missing


def test_phase1_criteria_are_all_mapped() -> None:
    criteria = json.loads(MAP.read_text(encoding="utf-8"))["criteria"]
    for ac in ("AC-01", "AC-02", "AC-03", "AC-04", "AC-05"):
        entry = criteria[ac]
        assert entry["backend_tests"] or entry["ci_jobs"], ac


def test_wp008_criteria_are_all_mapped() -> None:
    criteria = json.loads(MAPS[1].read_text(encoding="utf-8"))["criteria"]
    for key in ("AC-06", "AC-07", "AC-09 (WP-008)", "WP-008 isolation"):
        assert criteria[key]["backend_tests"], key
