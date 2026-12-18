# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-056 evidence for the approved placement (PO-003, PO-004): DRF in the runtime
closure, drf-spectacular in the development group only. Run with ``-s`` for the inventory."""

from __future__ import annotations

import tomllib
from importlib.metadata import distribution
from pathlib import Path

from apidev.closure import ALLOWED, GENERATOR_ONLY, RUNTIME, closure, licence

APPROVED_RUNTIME = {"django": "6.1.4", "djangorestframework": "3.18.3"}
APPROVED_DEV = {"drf-spectacular": "0.30.0"}
BACKEND = Path(__file__).resolve().parents[2]


def test_runtime_closure_is_the_approved_tuple() -> None:
    runtime = closure()
    assert set(runtime) == RUNTIME
    assert {k: runtime[k] for k in APPROVED_RUNTIME} == APPROVED_RUNTIME
    assert not set(runtime) & GENERATOR_ONLY


def test_generator_is_in_the_dev_group_only() -> None:
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text())
    assert not any(d.startswith("drf-spectacular") for d in project["project"]["dependencies"])
    assert "drf-spectacular==0.30.0" in project["dependency-groups"]["dev"]
    generator = closure(start=("drf-spectacular",))
    assert set(generator) - RUNTIME == GENERATOR_ONLY
    assert {k: generator[k] for k in APPROVED_DEV} == APPROVED_DEV
    assert set(closure(groups=("dev",))) >= GENERATOR_ONLY


def test_closures_and_licences() -> None:
    locked = closure(groups=("dev",))
    for title, names in (("Runtime", RUNTIME), ("Generator-only (dev group)", GENERATOR_ONLY)):
        print(f"\n{title} closure (Linux, CPython 3.14):")
        for name in sorted(names):
            assert distribution(name).version == locked[name], name
            print(f"  {name}=={locked[name]}  {licence(name)}")
    for name in RUNTIME:
        assert licence(name) in ALLOWED, name
