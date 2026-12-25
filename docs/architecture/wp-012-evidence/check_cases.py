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
   I  every subset of a pool of import rows, in every mode, for three actors (a scoped one is
      refused in every run): one report row per input row; preview and a failing atomic batch
      change nothing; otherwise exactly the "ok" rows become new managed, unauthorised assets
      and existing assets are untouched; the report never contains a submitted value.
   G  on import, a group the actor cannot see answers exactly like an absent group.
   G2 (DEC-064 I-3b/I-3c) every actor without organisation-wide view and manage is refused
      before parsing and lookup, with one answer for every input and mode, no event, no change.
   T  (F-080) every JSON tag variant beside a valid neighbour in every mode: accepted rows store
      exactly their members; refused rows leave nothing; the neighbour follows the mode.
   X  (I-5, F-082) a stored export (full or empty) is retrieved after any single membership,
      view or export change exactly when both permissions remain, view and export cover every
      anchor and every released group is still visible (computed independently); a refusal
      answers like a missing id and records nothing.
   A  no audit event contains a name (import property I).
   S  every cell of both CSV writers is spreadsheet-safe (DEC-063 I-6, hostile values).
4. Mutations: each weakened rule (24) must be detected by (1) or (3).
5. Determinism (F-085): the generated matrix is identical under two string hash seeds that
   demonstrably take effect, and the committed case-matrix.md equals it.

Usage (repository root):
  python3 -I -B docs/architecture/wp-012-evidence/check_cases.py
  python3 -I -B docs/architecture/wp-012-evidence/check_cases.py --markdown > .../case-matrix.md
"""

from __future__ import annotations

import copy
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
IMPORT_ACTORS = ("admin", "org_manager", "mgr_a")
MUTATIONS = (
    ("no_size_limit", "file size limit not enforced"),
    ("no_row_limit", "row limit not enforced"),
    ("ignore_unknown_column", "unknown columns and fields silently dropped"),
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
    ("recursive_depth", "F-079: depth checked recursively after decoding (DEV-080)"),
    ("flatten_tags", "F-080: JSON tags joined and split (DEV-080)"),
    ("scoped_lookup", "I-3b: scoped importers looked up row by row (DEV-080/DEV-081 path)"),
    ("audit_content", "audit events carry names"),
    ("no_retrieval_recheck", "I-5: stored export retrieved without re-checking its anchors"),
    ("no_field_recheck", "F-082: only anchors re-checked, released groups not (DEV-081)"),
    ("no_lf_escape", "I-6: LF, leading spaces and full-width forms not escaped (DEV-080)"),
)
# Retired with DEC-064 (no importer has an invisible group or a hidden name, so the row rules
# they weaken are unreachable; the model keeps those rules as defence in depth):
RETIRED = (
    ("leak_group", "an existing invisible group answers differently from an absent one"),
    ("leak_hidden_name", "a hidden existing name answers like a visible one"),
)
SCOPED = ("mgr_a", "mgr_b", "mgr_ab", "mgr_a_view_b")
TAG_VARIANTS = (
    [],
    ["web"],
    ["web", "mail"],
    [f"t{i}" for i in range(16)],
    [f"t{i}" for i in range(17)],
    [""],
    ["blue green"],
    ["Web"],
    ["web", "web"],
    ["web", 1],
    "blue",
    "",
    None,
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


def _find(inv: im.Inventory, name: str) -> am.Asset | None:
    return inv.m._find("public", name)


def _stored(inv: im.Inventory, exp: dict) -> dict:
    """Actual stored tags and groups of the names the expectation lists; absent names."""
    out: dict = {}
    if "stored" in exp:
        out["stored"] = {n: sorted(a.tags) if (a := _find(inv, n)) else None for n in exp["stored"]}
    if "groups" in exp:
        out["groups"] = {
            n: sorted(a.groups) if (a := _find(inv, n)) else None for n in exp["groups"]
        }
    if "absent" in exp:
        out["absent"] = [n for n in exp["absent"] if _find(inv, n) is None]
    return out


def _matches(got: dict, exp: dict) -> bool:
    return all(got.get(k) == v for k, v in exp.items() if k != "report_excludes")


def _import(inv: im.Inventory, args: tuple, exp: dict, before: dict) -> tuple[bool, str]:
    fmt, data, actor, mode, confirm = args
    try:
        rep = inv.import_file(fmt, data, actor, mode, frozenset(confirm))
    except Exception as exc:  # F-079: an uncontrolled error is a failed case
        return False, f"uncontrolled {type(exc).__name__}"
    new = [a for i, a in inv.m.assets.items() if i not in before]
    got = dict(
        status=rep.status,
        error=rep.error,
        applied=rep.applied,
        rows=[(r.number, r.outcome, r.field) for r in rep.rows],
        nrows=len(rep.rows),
        changed=inv.m.snapshot() != before,
        authorised=sum(a.authorised for a in inv.m.assets.values()),
        states={a.state for a in new},
        events=inv.events,
        **_stored(inv, exp),
    )
    text = inv.report_csv(rep)
    ok = _matches(got, exp) and not any(x in text for x in exp.get("report_excludes", ()))
    return ok, str({k: got[k] for k in exp if k in got})


def _export_store(inv: im.Inventory, args: tuple, exp: dict) -> tuple[bool, str]:
    owner, filters, between, retriever, *asked = args
    xid = inv.create_export(owner, **filters)
    rows = list(inv.exports[xid].anchors)
    if between:
        c.SETUPS[between](inv)
    try:
        text = inv.retrieve_export(asked[0] if asked else xid, retriever)
        result = "ok" if text == inv.exports[xid].text else "changed"
    except am.RefusalError as exc:
        result = str(exc)
    got = dict(result=result, rows=rows, events=list(inv.events))
    names = [a.name for a in inv.m.assets.values()]
    if any(n in e for e in inv.events for n in names):
        return False, f"{got} (audit event holds a name)"
    return got == exp, str(got)


def _parsed_cells(text: str) -> list[list[str]]:
    import csv
    import io

    return list(csv.reader(io.StringIO(text, newline="")))


def run_case(case: dict, weaken: dict) -> tuple[bool, str]:
    saved = copy.deepcopy(am.ACTORS)  # setups may change permissions; restored per case
    try:
        return _run_case(case, weaken)
    finally:
        am.ACTORS.clear()
        am.ACTORS.update(saved)


def _run_case(case: dict, weaken: dict) -> tuple[bool, str]:
    inv = c.base(**weaken)
    if case.get("setup"):
        c.SETUPS[case["setup"]](inv)
    before = inv.m.snapshot()
    kind, *args = case["action"]
    exp = case["expect"]
    if kind == "import":
        return _import(inv, tuple(args), exp, before)
    if kind == "export_store":
        return _export_store(inv, tuple(args), exp)
    try:
        if kind == "register":
            actor, name, group = args
            got = inv.m.op_register(name, "public", actor, group).result
            return got == exp, str(got)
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
        elif kind == "export_parsed":
            rows = _parsed_cells(inv.export_csv(actor, **arg))
            col = rows[0].index("display")
            got = {
                inv.m.assets[r[0]].display: r[col]
                for r in rows[1:]
                if inv.m.assets[r[0]].name.startswith("h")
            }
        elif kind == "report_writer":
            report = im.ImportReport("preview", "preview")
            report.rows = [im.RowResult(k, v, v, v) for k, v in enumerate(arg, start=1)]
            got = [r[1] for r in _parsed_cells(inv.report_csv(report))[1:]]
        else:
            raise ValueError(kind)
    except am.RefusalError as exc:
        got = str(exc)
    if inv.m.snapshot() != before:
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
                if im.unsafe(cell):
                    bad.append(f"S {actor} {f}: unsafe cell {cell!r}")
    if inv.m.snapshot() != before:
        bad.append("V: a view operation changed state")
    return bad


def _cells(text: str) -> list[str]:
    import csv
    import io

    return [cell for row in csv.reader(io.StringIO(text, newline="")) for cell in row]


def check_formula(weaken: dict) -> list[str]:
    """S on both CSV writers: no cell a spreadsheet may evaluate; every cell round-trips."""
    bad = []
    for setup in ("formula_tags", "hostile_cells"):
        inv = c.base(**weaken)
        c.SETUPS[setup](inv)
        bad += [f"S export: unsafe {x!r}" for x in _cells(inv.export_csv("admin")) if im.unsafe(x)]
    report = im.ImportReport("preview", "preview")
    report.rows = [im.RowResult(k, v, v, v) for k, v in enumerate(c.HOSTILE_VALUES, start=1)]
    cells = _cells(c.base(**weaken).report_csv(report))
    bad += [f"S report: unsafe {x!r}" for x in cells if im.unsafe(x)]
    return bad


SCOPED_INPUTS = (
    ("csv", "hidden name", lambda g: c.csvb("name,group", f"b.example,{g}")),
    ("csv", "absent name", lambda g: c.csvb("name,group", f"zz-absent.example,{g}")),
    ("csv", "own visible name", lambda g: c.csvb("name,group", f"a.example,{g}")),
    ("csv", "invalid row", lambda g: c.csvb("name,group", f"bad..example,{g}")),
    ("csv", "header only", lambda g: c.csvb("name,group")),
    ("json", "hidden name", lambda g: c.jsonb([{"name": "b.example", "group": g}])),
    ("json", "absent name", lambda g: c.jsonb([{"name": "zz-absent.example", "group": g}])),
    ("json", "malformed", lambda g: b"{not json"),
)


def check_scoped_import(weaken: dict) -> list[str]:
    """G2 (DEC-064 I-3b/I-3c): every actor without organisation-wide view and manage gets one
    answer for every input and every mode (hidden, absent, own visible, invalid, empty or
    malformed): refused, no row results, no event, no change. Computed from the permission
    tables, not from the model's own org_wide()."""
    bad: list[str] = []
    for actor in sorted(set(VIEW_ACTORS) | set(SCOPED)):
        a = am.ACTORS[actor]
        if a.get("domains.view") == am.ORG and a.get("domains.manage") == am.ORG:
            continue
        manage = a.get("domains.manage")
        group = sorted(manage)[0] if isinstance(manage, set) else "GA"
        for fmt, what, make in SCOPED_INPUTS:
            for mode in im.MODES:
                inv = c.base(**weaken)
                snap = inv.m.snapshot()
                rep = inv.import_file(fmt, make(group), actor, mode)
                got = (rep.status, rep.error, len(rep.rows), rep.applied, list(inv.events))
                if got != ("refused", "permission-denied", 0, 0, []) or inv.m.snapshot() != snap:
                    bad.append(f"G2 {actor} {mode} {fmt} {what}: {got}")
    return bad


def check_tags(weaken: dict) -> list[str]:
    """T (F-080): every JSON tag variant beside a valid neighbour, in every mode: an accepted
    row stores exactly its members (same count, nothing split, dropped or merged); a refused
    row leaves no asset; the neighbour is applied exactly when the mode allows."""
    bad: list[str] = []
    for k, variant in enumerate(TAG_VARIANTS):
        row: dict = {"name": f"t{k}.example"}
        if variant is not None:
            row["tags"] = variant
        data = c.jsonb([row, {"name": "nb.example", "tags": ["web"]}])
        for mode in im.MODES:
            inv = c.base(**weaken)
            try:
                rows = parse("json", data, inv)
            except im.FileRefusedError as exc:
                bad.append(f"T {variant!r} {mode}: file refused {exc}")
                continue
            rep = inv.import_rows(rows, "admin", mode)
            first = rep.rows[0].outcome
            a = _find(inv, f"t{k}.example")
            nb = _find(inv, "nb.example")
            members = variant if isinstance(variant, list) else []
            valid = variant is None or (
                isinstance(variant, list)
                and len(variant) <= im.MAX_TAGS
                and len(set(map(str, variant))) == len(variant)
                and all(isinstance(t, str) and im.TAG_RE.fullmatch(t) for t in variant)
            )
            if valid != (first == "ok"):
                bad.append(f"T {variant!r} {mode}: outcome {first}")
            writes = mode == "valid-only" or (mode == "atomic" and valid)
            if a is not None and (not valid or not writes):
                bad.append(f"T {variant!r} {mode}: refused or unwritten row left an asset")
            if valid and writes and (a is None or sorted(a.tags) != sorted(members)):
                bad.append(f"T {variant!r} {mode}: stored {a and sorted(a.tags)} != {members}")
            if (nb is not None) != writes:
                bad.append(f"T {variant!r} {mode}: neighbour applied={nb is not None}")
    return bad


def _changes(probe: im.Inventory, actor: str) -> list[tuple[str, object]]:
    """Every single change after creation: one group membership removed, or the actor's view
    narrowed to each proper subset of its groups (None = complete loss), or export withdrawn."""
    out: list[tuple[str, object]] = [
        ("member", (ident, g)) for ident, x in probe.m.assets.items() for g in sorted(x.groups)
    ]
    view = am.ACTORS[actor].get("domains.view")
    groups = sorted(am.GROUPS) if view == am.ORG else sorted(view or ())
    for k in range(len(groups)):
        for sub in itertools.combinations(groups, k):
            out.append(("view", set(sub) if sub else None))
    out.append(("export", None))
    out.append(("none", None))
    return out


def check_export_recheck(weaken: dict) -> list[str]:
    """X (I-5, F-082): for every actor with export, a stored export of everything it may export
    (and an empty one) is retrieved after each single change exactly when the export and view
    permissions remain, view and export still cover every anchor, and every released group is
    still visible (computed here independently from the permission tables)."""
    bad: list[str] = []
    probe = c.base(**weaken)
    for actor in VIEW_ACTORS:
        if probe.export.get(actor) is None:
            continue
        for filters in ({}, {"tag": "zz"}):
            for kind, arg in _changes(probe, actor):
                saved = copy.deepcopy(am.ACTORS)
                try:
                    inv = c.base(**weaken)
                    xid = inv.create_export(actor, **filters)
                    x = inv.exports[xid]
                    released = [g for _i, gs in x.released for g in gs]
                    if kind == "member":
                        ident, group = arg  # type: ignore[misc]
                        inv.m.assets[ident].groups.discard(group)
                    elif kind == "view":
                        am.ACTORS[actor]["domains.view"] = arg
                    elif kind == "export":
                        inv.export[actor] = None
                    view = am.ACTORS[actor].get("domains.view")
                    export = inv.export.get(actor)

                    def covered(scope: object, a: am.Asset) -> bool:
                        return scope == am.ORG or (
                            isinstance(scope, set) and bool(a.groups & scope)
                        )

                    seen = set(am.GROUPS) if view == am.ORG else set(view or ())
                    expect = (
                        view is not None
                        and export is not None
                        and all(
                            covered(view, inv.m.assets[i]) and covered(export, inv.m.assets[i])
                            for i in x.anchors
                        )
                        and set(released) <= seen
                    )
                    try:
                        inv.retrieve_export(xid, actor)
                        got = True
                    except am.RefusalError:
                        got = False
                    if got != expect:
                        bad.append(
                            f"X {actor} {filters} {kind} {arg}: retrieved={got}, expected {expect}"
                        )
                    if not got:  # hidden versus missing: a stale export answers like X99
                        try:
                            inv.retrieve_export("X99", actor)
                        except am.RefusalError as exc:
                            missing = str(exc)
                        try:
                            inv.retrieve_export(xid, actor)
                        except am.RefusalError as exc:
                            if str(exc) != missing:
                                bad.append(f"X {actor} {kind} {arg}: stale {exc} != {missing}")
                        if any(e.startswith("export.retrieved") for e in inv.events):
                            bad.append(f"X {actor} {kind} {arg}: refusal recorded {inv.events}")
                finally:
                    am.ACTORS.clear()
                    am.ACTORS.update(saved)
    return bad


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
                    rep = inv.import_file("csv", data, actor, mode)
                    tag = f"I {actor} {mode} {[r[0] for r in subset]}"
                    if not inv.org_wide(actor):
                        if rep.rows or rep.status != "refused" or inv.m.snapshot() != snap:
                            bad.append(f"{tag}: scoped importer not refused before lookup")
                        continue
                    if rep.status == "refused":
                        bad.append(f"{tag}: file refused {rep.error}")
                        continue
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
                    names = [r[0].lower().rstrip(".") for r in subset] + [
                        a.name for a in inv.m.assets.values()
                    ]
                    if any(n in e for e in inv.events for n in names):
                        bad.append(f"{tag}: an audit event holds a name")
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
        visible = {9: "\\t", 10: "\\n", 13: "\\r", 0x3000: "\\u3000", 124: "\\|"}
        exp_s = exp_s.translate(visible)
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
        + check_scoped_import(weaken)
        + check_tags(weaken)
        + check_export_recheck(weaken)
        + check_formula(weaken)
        + i
    )
    stats = dict(views=len(VIEW_ACTORS) * len(FILTERS), import_runs=runs)
    return failures, stats


def run_seeded(seed: str, *args: str) -> str:
    """F-085: run this script in a child whose string hash seed really is `seed`. `-I` would
    ignore PYTHONHASHSEED, so the child gets `-s -B` and an environment that holds only the seed
    and the output encoding (plus SYSTEMROOT, which Windows needs): no PYTHONPATH, PYTHONHOME,
    PYTHONSTARTUP or user site directory can add an import path, and sys.path[0] is this
    script's own directory, which the script inserts itself. The child writes UTF-8."""
    env = {"PYTHONHASHSEED": seed, "PYTHONIOENCODING": "utf-8"}
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return subprocess.run(  # noqa: S603  (this script, fixed arguments)
        [sys.executable, "-s", "-B", str(Path(__file__)), *args],
        env=env,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")


def seed_control() -> tuple[bool, str]:
    """Shows that the seed takes effect: seed 0 twice gives one string hash with hash
    randomisation off; seed 1 gives another."""
    a, b, c = (run_seeded(s, "--hash-probe").strip() for s in ("0", "0", "1"))
    ok = a == b != c and a.startswith("hash_randomization=0 ")
    return ok, f"seed 0: {a}; seed 0 again: {b}; seed 1: {c}"


def main(argv: list[str]) -> int:
    if argv[1:] == ["--hash-probe"]:
        print(f"hash_randomization={sys.flags.hash_randomization} hash={hash('aegis-f085')}")
        return 0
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
        f"({2 ** len(POOL)} row subsets x {len(im.MODES)} modes x {len(IMPORT_ACTORS)} actors), "
        f"uniform refusal of every scoped importer ({len(SCOPED_INPUTS)} inputs x "
        f"{len(im.MODES)} modes), {len(TAG_VARIANTS)} JSON tag variants x {len(im.MODES)} modes, "
        f"stored-export snapshot re-check after every single membership, view or export "
        f"change, both CSV writers: "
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
    seeded, seen = seed_control()
    print(f"seed control effective: {seeded} ({seen})")
    outs = {run_seeded(seed, "--markdown") for seed in ("0", "1")}
    same = seeded and len(outs) == 1 and outs == {matrix()}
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
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
