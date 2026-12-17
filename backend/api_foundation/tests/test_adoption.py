# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-056 adoption evidence for the proposed runtime tuple, from uv.lock and the
installed distribution metadata. Prints the inventory; run with ``-s`` to see it."""

from __future__ import annotations

import tomllib
from importlib.metadata import distribution
from pathlib import Path
from typing import Any

LOCK = Path(__file__).resolve().parents[1] / "uv.lock"
PROPOSED = {"django": "6.1.4", "djangorestframework": "3.18.3", "drf-spectacular": "0.30.0"}
# Permissive licences compatible with distributing AEGIS under AGPL-3.0-only (DEC-026).
ALLOWED = {"BSD-3-Clause", "MIT", "BSD-3-Clause OR Apache-2.0", "BSD License"}


def runtime_closure() -> dict[str, str]:
    lock: dict[str, Any] = tomllib.loads(LOCK.read_text())
    packages = {p["name"]: p for p in lock["package"]}
    root = packages["aegis-api-foundation"]
    seen: dict[str, str] = {}
    todo = [d["name"] for d in root.get("dependencies", [])]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        package = packages[name]
        seen[name] = package["version"]
        for dep in package.get("dependencies", []):
            marker = dep.get("marker", "")
            if "win32" in marker or "python_full_version < '3.1" in marker:
                continue  # not installed on the supported Linux / CPython 3.14 target
            todo.append(dep["name"])
    return seen


def licence(name: str) -> str:
    meta = distribution(name).metadata
    expression = meta.get("License-Expression")
    if expression:
        return str(expression)
    text = (meta.get("License") or "").strip()
    if text in ("BSD-3-Clause", "MIT"):
        return text
    if text == "BSD 3-Clause OR Apache-2.0":
        return "BSD-3-Clause OR Apache-2.0"
    classifiers = [c for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return classifiers[-1].split("::")[-1].strip() if classifiers else "UNKNOWN"


def test_proposed_tuple_is_what_the_lock_pins() -> None:
    closure = runtime_closure()
    assert {k: closure[k] for k in PROPOSED} == PROPOSED


def test_runtime_closure_and_licences() -> None:
    closure = runtime_closure()
    print("\nRuntime closure (Linux, CPython 3.14):")
    for name in sorted(closure):
        version = distribution(name).version
        assert version == closure[name], name
        print(f"  {name}=={version}  {licence(name)}")
    assert {licence(name) for name in closure} <= ALLOWED
    assert set(closure) == {
        "asgiref",
        "attrs",
        "django",
        "djangorestframework",
        "drf-spectacular",
        "inflection",
        "jsonschema",
        "jsonschema-specifications",
        "pyyaml",
        "referencing",
        "rpds-py",
        "sqlparse",
        "uritemplate",
    }
