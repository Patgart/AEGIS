# SPDX-License-Identifier: AGPL-3.0-only
"""WP-012 case matrix check (PO-006, DEV-080). Offline, deterministic, standard library only.

1. Every hand-written case equals the reference model's outcome (inventory_model.py on the
   WP-011 model); a refused or preview import changes nothing.
2. Traceability: AST-002, AST-015 and the anchor SEC-006 (plus AST-014 and SEC-013 for "no
   expansion of active scope") are each covered by cases.
3. Properties, exhaustively over the synthetic world:
   V  every actor x filter combination: results only visible assets; count = len(results);
      facets only visible groups; export rows only visible and export-covered assets with
      visible groups only; an invisible group filters like an absent one; nothing changes state.
   H  missing versus hidden: searching the exact name of a hidden asset and of an absent name,
      and reading the detail of a hidden and a missing id, answer alike for every actor.
   I  every subset of a pool of import rows, in every mode, for three actors: one report row per
      input row; preview and a failing atomic batch change nothing; otherwise exactly the "ok"
      rows become new managed, unauthorised assets and existing assets are untouched; the
      report never contains a submitted value.
   G  on import, a group the actor cannot see answers exactly like an absent group.
   S  every exported cell is spreadsheet-safe.
4. Mutations: each weakened rule must be detected by (1) or (3).
5. Determinism: the generated matrix is identical under two string hash seeds, and the
   committed case-matrix.md equals it.

Usage (repository root):
  python3 -I -B docs/architecture/wp-012-evidence/check_cases.py
  python3 -I -B docs/architecture/wp-012-evidence/check_cases.py --markdown > .../case-matrix.md
"""

from __future__ import annotations

import itertools
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import inventory_cases as c
import inventory_model as im
from inventory_model import am  # the WP-011 model (inventory_model adds its directory)

HERE = Path(__file__).resolve().parent

REQUIRED = ("AST-002", "AST-015", "SEC-006", "AST-014", "SEC-013")
VIEW_ACTORS = ("admin", "org_manager", "mgr_a", "mgr_b", "mgr_ab", "view_a", "mgr_a_view_b")
IMPORT_ACTORS = ("admin", "mgr_a", "mgr_a_view_b")
MUTATIONS = (
    ("no_size_limit", "file size limit not enforced"),
    ("no_row_limit", "row limit not enforced"),
    ("ignore_unknown_column", "unknown columns and fields silently dropped"),
    ("leak_group", "an existing invisible group answers differently from an absent one"),
    ("leak_hidden_name", "a hidden existing name answers like a visible one"),
    ("no_mixed_confirmation", "mixed-script rows registered without confirmation"),
    ("no_in_file_check", "repeated identities in one file not detected"),
    ("preview_writes", "preview applies rows"),
    ("atomic_partial", "atomic mode applies the valid rows of a failing batch"),
    ("import_authorises", "import sets assessment authorisation"),
    ("echo_value", "the report echoes the submitted name"),
    ("search_hidden", "search includes hidden assets"),
    ("list_frozen", "archived and excluded in the default result"),
    ("count_all", "counts include hidden assets"),
    ("facet_all_groups", "facets list invisible groups"),
    ("group_filter_any", "filter by an invisible group reveals membership"),
    ("export_without_permission", "export without reports.export"),
    ("export_all_groups", "export lists invisible groups of shared assets"),
    ("no_formula_escape", "formula-like cells exported unchanged"),
)
POOL = (
    ("p1.example", "GA", "web", ""),
    ("P1.EXAMPLE.", "GA", "web", ""),  # same identity, same attributes
    ("p1.example", "GA", "mail", ""),  # same identity, other attributes
    ("a.example", "GA", "", "critical"),  # existing visible to GA holders
    ("b.example", "GA", "", ""),  # existing, hidden from GA-only actors
    ("p2.example", "GB", "", ""),  # group GB
    ("=evil(1).example", "GA", "", ""),  # formula text: invalid name
    ("p3.example", "GA", "Bad", ""),  # invalid tag
)
EVIL = ("evil",)
FILTERS = [
    dict(zip(("q", "group", "tag", "state"), v, strict=True))
    for v in itertools.product(
        (None, "example", "b.example", "zz"),
        (None, "GA", "GB", "GC", "GZ"),
        (None, "mail"),
        (None, "managed", "archived", "discovered", "excluded"),
    )
]


def parse(fmt: str, data: bytes, inv: im.Inventory) -> list[im.Row]:
    return (im.parse_csv if fmt == "csv" else im.parse_json)(data, inv.w)


def run_case(case: dict, weaken: dict) -> tuple[bool, str]:
    inv = c.base(**weaken)
    if case.get("setup"):
        c.SETUPS[case["setup"]](inv)
    before = inv.m.snapshot()
    kind, *args = case["action"]
    exp = case["expect"]
    try:
        if kind == "import":
            fmt, data, actor, mode, confirm = args
            try:
                rows = parse(fmt, data, inv)
            except im.FileRefusedError as exc:
                got = dict(status="refused", error=str(exc), changed=inv.m.snapshot() != before)
                ok = all(got.get(k) == v for k, v in exp.items())
                return ok, str(got)
            rep = inv.import_rows(rows, actor, mode, frozenset(confirm))
            new = [a for i, a in inv.m.assets.items() if i not in before]
            got = dict(
                status=rep.status,
                applied=rep.applied,
                rows=[(r.number, r.outcome, r.field) for r in rep.rows],
                nrows=len(rep.rows),
                changed=inv.m.snapshot() != before,
                authorised=sum(a.authorised for a in inv.m.assets.values()),
                states={a.state for a in new},
            )
            text = inv.report_csv(rep)
            ok = all(got.get(k) == v for k, v in exp.items() if k != "report_excludes")
            ok = ok and not any(s in text for s in exp.get("report_excludes", ()))
            return ok, str({k: got[k] for k in exp if k in got})
        actor, arg = args
        if kind == "search":
            got = inv.search(actor, **arg)
        elif kind == "count":
            got = inv.count(actor, **arg)
        elif kind == "facets":
            got = inv.facets(actor, **arg)
        elif kind == "detail":
            got = inv.detail(actor, arg)
        elif kind == "export":
            got = [(r["id"], r["groups"]) for r in inv.export_rows(actor, **arg)]
        elif kind == "export_csv":
            text = inv.export_csv(actor, **arg)
            got = [s for s in exp if s in text]
            if exp and exp[0].startswith('"id"'):
                got = [text]
        else:
            raise ValueError(kind)
    except am.RefusalError as exc:
        got = str(exc)
    if inv.m.snapshot() != before and kind != "import" and not case.get("setup"):
        return False, f"{got} (state changed)"
    return got == exp, str(got)


def check_views(weaken: dict) -> list[str]:
    bad: list[str] = []
    inv = c.base(**weaken)
    before = inv.m.snapshot()
    for actor in VIEW_ACTORS:
        vis = {i for i in inv.m.assets if inv.m.visible(actor, i)}
        vgroups = inv.visible_groups(actor)
        for f in FILTERS:
            res = inv.search(actor, **f)
            if not set(res) <= vis:
                bad.append(f"V {actor} {f}: hidden asset in result {sorted(set(res) - vis)}")
            if inv.count(actor, **f) != len(res):
                bad.append(f"V {actor} {f}: count {inv.count(actor, **f)} != {len(res)}")
            if f["group"] is not None and f["group"] not in vgroups and res:
                bad.append(f"V {actor} {f}: invisible group filter returned {res}")
            fac = inv.facets(actor, **f)
            if not set(fac) <= vgroups:
                bad.append(
                    f"V {actor} {f}: facets name invisible groups {sorted(set(fac) - vgroups)}"
                )
            try:
                rows = inv.export_rows(actor, **f)
            except am.RefusalError:
                rows = []
            for r in rows:
                a = inv.m.assets[r["id"]]
                if (
                    r["id"] not in res
                    or not inv._export_covers(actor, a)
                    or im.EXPORT.get(actor) is None
                ):
                    bad.append(f"V {actor} {f}: export row {r['id']} not visible and covered")
                if not set(r["groups"].split()) <= vgroups:
                    bad.append(f"V {actor} {f}: export names invisible groups of {r['id']}")
            try:
                text = inv.export_csv(actor, **f)
            except am.RefusalError:
                text = ""
            for cell in _cells(text):
                if cell.startswith(im.FORMULA_PREFIX):
                    bad.append(f"S {actor} {f}: unsafe cell {cell!r}")
    if inv.m.snapshot() != before:
        bad.append("V: a view operation changed state")
    return bad


def _cells(text: str) -> list[str]:
    import csv
    import io

    return [cell for row in csv.reader(io.StringIO(text, newline="")) for cell in row]


def check_formula(weaken: dict) -> list[str]:
    inv = c.base(**weaken)
    c.SETUPS["formula_tags"](inv)
    unsafe = [x for x in _cells(inv.export_csv("admin")) if x.startswith(im.FORMULA_PREFIX)]
    return [f"S: unsafe exported cell {x!r}" for x in unsafe]


def check_hidden(weaken: dict) -> list[str]:
    bad: list[str] = []
    inv = c.base(**weaken)
    for actor in VIEW_ACTORS:
        vis = {i for i in inv.m.assets if inv.m.visible(actor, i)}
        names = [inv.m.assets[i].name for i in vis]
        absent_search = inv.search(actor, q="zz-absent.example")
        absent_detail = inv.detail(actor, "A99")
        for ident, a in inv.m.assets.items():
            if ident in vis or any(a.name in n for n in names):
                continue
            if inv.search(actor, q=a.name) != absent_search:
                bad.append(f"H {actor}: search for hidden {a.name} differs from an absent name")
            if inv.detail(actor, ident) != absent_detail:
                bad.append(f"H {actor}: detail of hidden {ident} differs from a missing id")
    return bad


def check_groups(weaken: dict) -> list[str]:
    """G: on import, every group the actor cannot see answers exactly like an absent group."""
    bad: list[str] = []
    for actor in VIEW_ACTORS:
        vis = c.base(**weaken).visible_groups(actor)
        outcome = {}
        for group in (*sorted(am.GROUPS), "GZ"):
            inv = c.base(**weaken)
            rows = parse("csv", c.csvb("name,group", f"g1.example,{group}"), inv)
            rep = inv.import_rows(rows, actor, "preview")
            outcome[group] = [(r.outcome, r.field) for r in rep.rows]
        for group in am.GROUPS:
            if group not in vis and outcome[group] != outcome["GZ"]:
                bad.append(
                    f"G {actor}: invisible {group} {outcome[group]} != absent {outcome['GZ']}"
                )
    return bad


def _csv_rows(rows: tuple) -> bytes:
    return c.csvb("name,group,tags,criticality", *(",".join(r) for r in rows))


def check_imports(weaken: dict) -> tuple[list[str], int]:
    bad: list[str] = []
    runs = 0
    for k in range(len(POOL) + 1):
        for subset in itertools.combinations(POOL, k):
            data = _csv_rows(subset)
            for actor in IMPORT_ACTORS:
                for mode in im.MODES:
                    runs += 1
                    inv = c.base(**weaken)
                    before = inv.m.snapshot_assets()
                    snap = inv.m.snapshot()
                    try:
                        rows = parse("csv", data, inv)
                    except im.FileRefusedError as exc:
                        bad.append(f"I {actor} {mode} {subset}: file refused {exc}")
                        continue
                    rep = inv.import_rows(rows, actor, mode)
                    tag = f"I {actor} {mode} {[r[0] for r in subset]}"
                    if len(rep.rows) != len(subset):
                        bad.append(f"{tag}: {len(rep.rows)} report rows for {len(subset)}")
                    errors = [r for r in rep.rows if r.outcome not in im.ERRORS_INFO]
                    oks = [r for r in rep.rows if r.outcome == "ok"]
                    unchanged = mode == "preview" or (mode == "atomic" and errors)
                    if unchanged and inv.m.snapshot() != snap:
                        bad.append(f"{tag}: state changed")
                    if not unchanged:
                        new = [i for i in inv.m.assets if i not in before]
                        if len(new) != len(oks) or rep.applied != len(oks):
                            bad.append(f"{tag}: {len(new)} new assets for {len(oks)} ok rows")
                        for i in new:
                            a = inv.m.assets[i]
                            if a.state != "managed" or a.authorised:
                                bad.append(f"{tag}: new {i} {a.state} authorised={a.authorised}")
                    for i, a in before.items():
                        if vars(inv.m.assets[i]) != vars(a):
                            bad.append(f"{tag}: existing {i} changed")
                    if any(e in inv.report_csv(rep) for e in EVIL):
                        bad.append(f"{tag}: report echoes a submitted value")
    return bad, runs


def matrix() -> str:
    lines = [
        "<!-- SPDX-License-Identifier: AGPL-3.0-only -->",
        "# WP-012 synthetic case matrix (generated)",
        "",
        "Generated by `check_cases.py --markdown` from `inventory_cases.py`; every expectation is",
        "hand-written and checked against `inventory_model.py`. Synthetic data only.",
        "",
        "| ID | Requirements | Case | Action | Expected |",
        "|---|---|---|---|---|",
    ]
    for case in c.CASES:
        kind, *args = case["action"]
        if kind == "import":
            fmt, data, actor, mode, confirm = args
            act = f"import {fmt} ({len(data)} bytes) as {actor}, {mode}"
            if confirm:
                act += f", confirmed {', '.join(confirm)}"
        else:
            act = f"{kind} as {args[0]} {args[1] if args[1] != {} else ''}".strip()
        if case.get("setup"):
            act += f" (setup {case['setup']})"
        exp = case["expect"]
        if isinstance(exp, dict):
            exp_s = "; ".join(f"{k}={v}" for k, v in exp.items())
        else:
            exp_s = repr(exp)
        exp_s = exp_s.replace("|", "\\|").replace("\t", "\\t").replace("\r\n", "\\r\\n")
        act = act.replace("|", "\\|")
        lines.append(
            f"| {case['id']} | {', '.join(case['req'])} | {case['desc']} | {act} | {exp_s} |"
        )
    lines += ["", "## Traceability", "", "| Requirement | Cases |", "|---|---|"]
    for req in REQUIRED:
        ids = [x["id"] for x in c.CASES if req in x["req"]]
        lines.append(f"| {req} | {len(ids)}: {', '.join(ids)} |")
    return "\n".join(lines) + "\n"


def evaluate(weaken: dict) -> tuple[list[str], dict]:
    failures = []
    for case in c.CASES:
        ok, got = run_case(case, weaken)
        if not ok:
            failures.append(f"case {case['id']}: got {got}")
    i, runs = check_imports(weaken)
    failures += (
        check_views(weaken)
        + check_hidden(weaken)
        + check_groups(weaken)
        + check_formula(weaken)
        + i
    )
    stats = dict(views=len(VIEW_ACTORS) * len(FILTERS), import_runs=runs)
    return failures, stats


def main(argv: list[str]) -> int:
    if argv[1:] == ["--markdown"]:
        sys.stdout.write(matrix())
        return 0
    ok = True
    failures, stats = evaluate({})
    print(
        f"cases: {len(c.CASES) - sum(f.startswith('case') for f in failures)}/{len(c.CASES)}"
        " as expected"
    )
    print(
        f"properties: {stats['views']} actor x filter views, hidden-versus-missing and "
        f"invisible-versus-absent groups for {len(VIEW_ACTORS)} actors, "
        f"{stats['import_runs']} import runs "
        f"({2 ** len(POOL)} row subsets x {len(im.MODES)} modes x {len(IMPORT_ACTORS)} actors): "
        f"{len([f for f in failures if not f.startswith('case')])} violations"
    )
    for f in failures[:20]:
        print("FAIL", f)
    ok = not failures
    for req in REQUIRED:
        n = sum(req in x["req"] for x in c.CASES)
        print(f"trace {req}: {n} cases")
        ok = ok and n > 0
    caught = 0
    for flag, what in MUTATIONS:
        found, _ = evaluate({flag: True})
        by_case = sum(f.startswith("case") for f in found)
        print(
            f"{'PASS' if found else 'FAIL'} mutation {flag} ({what}): "
            f"{by_case} cases, {len(found) - by_case} property violations"
        )
        caught += bool(found)
    print(f"mutations: {caught}/{len(MUTATIONS)} detected")
    ok = ok and caught == len(MUTATIONS)
    outs = set()
    for seed in ("0", "1"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        out = subprocess.run(  # noqa: S603  (this script, fixed arguments)
            [sys.executable, "-I", "-B", str(Path(__file__)), "--markdown"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        outs.add(out)
    same = len(outs) == 1
    committed = (
        (HERE / "case-matrix.md").read_text(encoding="utf-8")
        if (HERE / "case-matrix.md").exists()
        else ""
    )
    current = committed == matrix()
    print(
        f"determinism: matrix identical under hash seeds 0 and 1: {same}; "
        f"committed case-matrix.md current: {current}"
    )
    ok = ok and same and current
    print(f"WP-012 case matrix check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
