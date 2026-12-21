# SPDX-License-Identifier: AGPL-3.0-only
"""Evaluate the WP-005 synthetic permission matrix against the reference model.

Usage (from this directory, any Python >= 3.11, standard library only):

    python3 -I check_matrix.py            # check, print a summary, exit 1 on any failure
    python3 -I check_matrix.py --write    # also regenerate permission-matrix.md

Checks:
1. every scenario's hand-written expectation equals the reference model's answer;
2. every validation change is refused or accepted as expected;
3. traceability: each requirement has positive and negative scenarios; every path kind
   (list, detail, search, export, aggregate, job, evidence, ui) has both; both disjoint groups
   are denied in both directions; unauthorised, revoked and expired principals appear;
   membership, binding, role and token changes are covered;
4. mutation controls: weakened rules (any-of instead of all-of visibility, group-scoped global
   permissions, no capability check, cached authorisation) must each break at least one
   scenario, so the matrix is able to detect them.

These are design checks of the proposal. They execute no product code: every scenario is a
PLANNED test until WP-005 implementation (label in the generated matrix).
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import permission_model as m  # noqa: E402
from scenarios import CHANGES, SCENARIOS, Scenario, base_world  # noqa: E402

REQUIREMENTS = ("ADM-004", "ADM-005", "SEC-006", "SEC-007")
PATHS = ("list", "detail", "search", "export", "aggregate", "job", "evidence", "ui")
OUT = Path(__file__).resolve().parent / "permission-matrix.md"


def run_scenario(s: Scenario) -> tuple[int, frozenset[str] | None]:
    world = base_world()
    for _, step in s.setup:
        step(world)
    return m.decide(world, s.principal, s.action, s.target)


def run_change(change: object) -> bool:
    world = base_world()
    try:
        change.run(world)  # type: ignore[attr-defined]
    except m.Refused:
        return True
    return False


def evaluate() -> list[str]:
    failures = []
    for s in SCENARIOS:
        status, ids = run_scenario(s)
        if status != s.status or (s.ids is not None and ids != s.ids):
            failures.append(f"{s.id}: expected {s.status} {sorted(s.ids or [])}, got {status} {sorted(ids or [])}")
    for c in CHANGES:
        if run_change(c) != c.refused:
            failures.append(f"{c.id}: expected refused={c.refused}")
    return failures


def positive(s: Scenario) -> bool:
    return s.status == 200


def traceability() -> list[str]:
    problems = []
    for req in REQUIREMENTS:
        mine = [s for s in SCENARIOS if req in s.refs]
        changes = [c for c in CHANGES if req in c.refs]
        if not any(positive(s) for s in mine) and not any(not c.refused for c in changes):
            problems.append(f"{req}: no positive scenario")
        if not any(not positive(s) for s in mine) and not any(c.refused for c in changes):
            problems.append(f"{req}: no negative scenario")
    for path in PATHS:
        mine = [s for s in SCENARIOS if s.path == path]
        if not any(positive(s) for s in mine):
            problems.append(f"path {path}: no positive scenario")
        if not any(not positive(s) or (s.ids is not None) for s in mine) or not any(
            s.status in (401, 403, 404) for s in mine
        ):
            problems.append(f"path {path}: no negative scenario")
    world = base_world()
    a_objects = {o for o, (_, anchors) in world.objects.items() if anchors and anchors <= world.groups["G-A"]}
    b_objects = {o for o, (_, anchors) in world.objects.items() if anchors and anchors <= world.groups["G-B"]}
    if not any(s.principal == "AN-A" and s.target in b_objects and s.status == 404 for s in SCENARIOS):
        problems.append("no G-A principal denied a G-B object")
    if not any(s.principal == "AN-B" and s.target in a_objects and s.status == 404 for s in SCENARIOS):
        problems.append("no G-B principal denied a G-A object")
    for who in ("NOROLE", "INACTIVE", "SA-REVOKED", "SA-EXPIRED", None):
        if not any(s.principal == who for s in SCENARIOS):
            problems.append(f"principal {who} not covered")
    kinds = " ".join(name for s in SCENARIOS for name, _ in s.setup)
    for word in ("move", "remove", "revoke", "deactivate", "finding_reader"):
        if word not in kinds:
            problems.append(f"no change scenario for {word}")
    return problems


# --- mutation controls -------------------------------------------------------------------------


@contextmanager
def patched(name: str, value: object) -> Iterator[None]:
    old = getattr(m, name)
    setattr(m, name, value)
    try:
        yield
    finally:
        setattr(m, name, old)


def any_of_visibility(cover: object, anchors: frozenset[str]) -> bool:
    if cover == m.ORG:
        return True
    return bool(anchors & cover)  # type: ignore[operator]


def group_global(world: m.World, p: m.Principal, permission: str) -> object:
    domains: set[str] = set()
    for b in m.granting(world, p, permission):
        if b.scope == m.ORG:
            return m.ORG
        if permission in m.GLOBAL:
            return m.ORG  # weakened R4: a group binding grants a global permission
        for g in b.scope:
            domains |= world.groups.get(g, set())
    return domains


def no_capability(world: m.World, p: m.Principal, permission: str) -> list[m.Binding]:
    return p.bindings or [m.Binding("platform_administrator", frozenset())]


MUTATIONS: dict[str, Callable[[], object]] = {
    "visibility any-of instead of all-of": lambda: patched("visible", any_of_visibility),
    "global permission through group scope": lambda: patched("covered", group_global),
    "no capability check (403) before lookup": lambda: patched("granting", no_capability),
}


def cached_authorisation_failures() -> int:
    """Weakened R9: answers computed from the world before the setup changes."""
    broken = 0
    for s in SCENARIOS:
        if not s.setup:
            continue
        stale = m.decide(base_world(), s.principal, s.action, s.target)
        if stale[0] != s.status or (s.ids is not None and stale[1] != s.ids):
            broken += 1
    return broken


def mutation_controls() -> list[str]:
    results = []
    for name, ctx in MUTATIONS.items():
        with ctx():  # type: ignore[attr-defined]
            caught = len(evaluate())
        results.append(f"{'PASS' if caught else 'FAIL'} mutation caught: {name} ({caught} scenarios)")
    cached = cached_authorisation_failures()
    results.append(f"{'PASS' if cached else 'FAIL'} mutation caught: cached authorisation ({cached} scenarios)")
    return results


# --- report ------------------------------------------------------------------------------------


def render() -> str:
    lines = [
        "# WP-005 synthetic permission matrix (generated)",
        "",
        "Generated by `check_matrix.py --write` from `scenarios.py`; do not edit by hand.",
        "**Status of every row: PLANNED test, not executed against product code.** The",
        "expectations were checked against the reference model `permission_model.py` only.",
        "",
        "Groups: `G-A` = {D-A1, D-A2}, `G-B` = {D-B1} (disjoint); `D-U` ungrouped.",
        "Status 401 = not authenticated, 403 = permission-denied, 404 = not-found (out of scope",
        "or missing). For collection paths the visible ids are listed.",
        "",
        "## Built-in roles (registry proposal)",
        "",
        "`S` = scoped permission, `G` = global (organisation-scope bindings only), "
        "`SA` = allowed for service accounts.",
        "",
        "| Permission | Kind | " + " | ".join(m.BUILTIN_ROLES) + " |",
        "|---|---|" + "---|" * len(m.BUILTIN_ROLES),
        *[
            f"| `{perm}` | {'G' if perm in m.GLOBAL else 'S'}"
            f"{', SA' if perm in m.SERVICE_ACCOUNT_PERMISSIONS else ''} | "
            + " | ".join("x" if perm in perms else "" for perms in m.BUILTIN_ROLES.values())
            + " |"
            for perm in sorted(m.ALL)
        ],
        "",
        "## Scenarios",
        "",
        "| ID | Requirements | Path | Principal | Action | Target / scope | Setup | Expected | Visible ids | Note |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in SCENARIOS:
        setup = "; ".join(name for name, _ in s.setup) or "—"
        ids = ", ".join(sorted(s.ids)) if s.ids is not None else "—"
        lines.append(
            f"| {s.id} | {', '.join(s.refs)} | {s.path} | {s.principal or '(none)'} | "
            f"`{s.action}` | {s.target or '(global)'} | {setup} | {s.status} | {ids} | {s.note} |"
        )
    lines += [
        "",
        "## Traceability (generated)",
        "",
        "| Requirement | Positive (expected 200 / change accepted) | Negative (401/403/404 / change refused) |",
        "|---|---|---|",
    ]
    for req in REQUIREMENTS:
        pos = [s.id for s in SCENARIOS if req in s.refs and positive(s)]
        pos += [c.id for c in CHANGES if req in c.refs and not c.refused]
        neg = [s.id for s in SCENARIOS if req in s.refs and not positive(s)]
        neg += [c.id for c in CHANGES if req in c.refs and c.refused]
        lines.append(f"| {req} | {', '.join(pos)} | {', '.join(neg)} |")
    lines += [
        "",
        "## Validation of changes (refused = the change is rejected before it is stored)",
        "",
        "| ID | Requirements | Actor | Change | Expected |",
        "|---|---|---|---|---|",
    ]
    for c in CHANGES:
        lines.append(
            f"| {c.id} | {', '.join(c.refs)} | {c.actor} | {c.description} | "
            f"{'refused' if c.refused else 'accepted'} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    failures = evaluate()
    problems = traceability()
    mutations = mutation_controls()
    total = len(SCENARIOS) + len(CHANGES)
    print(f"scenarios: {len(SCENARIOS)}, validation changes: {len(CHANGES)}")
    for f in failures:
        print("FAIL", f)
    for p in problems:
        print("FAIL traceability:", p)
    print(f"expectations vs reference model: {total - len(failures)}/{total} agree")
    print(f"traceability: {'PASS' if not problems else 'FAIL'}")
    for line in mutations:
        print(line)
    ok = not failures and not problems and all(line.startswith("PASS") for line in mutations)
    if "--write" in sys.argv:
        OUT.write_text(render())
        print(f"wrote {OUT.name}")
    elif OUT.exists() and OUT.read_text() != render():
        print("FAIL permission-matrix.md is stale (run with --write)")
        ok = False
    print(f"WP-005 permission matrix check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
