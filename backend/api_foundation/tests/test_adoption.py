# SPDX-License-Identifier: AGPL-3.0-only
"""DEC-056 evidence for the approved placement (PO-003): DRF in the runtime candidate,
drf-spectacular in the development/CI ``schema`` group only. Run with ``-s`` to see the
inventory."""

from __future__ import annotations

from importlib.metadata import distribution

from harness.closure import ALLOWED, RUNTIME, SCHEMA_ONLY, closure, licence

APPROVED_RUNTIME = {"django": "6.1.4", "djangorestframework": "3.18.3"}
APPROVED_SCHEMA = {"drf-spectacular": "0.30.0"}


def test_runtime_candidate_is_the_approved_tuple() -> None:
    runtime = closure()
    assert set(runtime) == RUNTIME
    assert {k: runtime[k] for k in APPROVED_RUNTIME} == APPROVED_RUNTIME
    assert "drf-spectacular" not in runtime


def test_schema_group_adds_only_the_generator_closure() -> None:
    runtime, with_schema = closure(), closure(groups=("schema",))
    assert set(with_schema) - set(runtime) == SCHEMA_ONLY
    assert {k: with_schema[k] for k in APPROVED_SCHEMA} == APPROVED_SCHEMA


def test_closures_and_licences() -> None:
    for title, names in (("Runtime", RUNTIME), ("Schema group (dev/CI only)", SCHEMA_ONLY)):
        print(f"\n{title} closure (Linux, CPython 3.14):")
        locked = closure(groups=("schema",))
        for name in sorted(names):
            assert distribution(name).version == locked[name], name
            print(f"  {name}=={locked[name]}  {licence(name)}")
            assert licence(name) in ALLOWED, name
