# SPDX-License-Identifier: AGPL-3.0-only
"""WP-011 case matrix check (PO-026, DEV-075). Offline, standard library only.

1. Every case's hand-written expectation equals the reference model's outcome; every setup
   operation succeeds; a refusal leaves the model unchanged and emits no audit event.
2. Traceability: each WP-011 requirement (AST-001, 006, 007, 008, 014), the anchor SEC-013 and
   the related AST-009/AST-010 hooks are covered by at least one case.
3. Exhaustive authorisation property: from a managed and a discovered start, every sequence of
   up to DEPTH operations drawn from all lifecycle transitions, attribute changes, discovery,
   registration and observation (two actors each) is explored; no operation other than
   "authorise" ever raises assessment authorisation, and an authorised asset is always managed.
4. Mutations: each weakened rule of the model must be detected by (1) or, when no case
   detects it, by (3).

Usage (repository root):
  python3 -I -B docs/architecture/wp-011-evidence/check_cases.py
  python3 -I -B docs/architecture/wp-011-evidence/check_cases.py --markdown > .../case-matrix.md
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from asset_model import ACTORS, STATES, Model, Result, run
from cases import CASES, DISC, REG_A

REQUIRED = ("AST-001", "AST-006", "AST-007", "AST-008", "AST-014", "SEC-013", "AST-009", "AST-010")
DEPTH = 4
MUTATIONS = (
    ("adopt_authorises", "adopting or restoring an asset sets authorisation"),
    ("keep_authorisation", "leaving 'managed' keeps authorisation"),
    ("group_authorise", "group-scoped holders may authorise"),
    ("rediscover_resets", "rediscovery lifts an exclusion"),
    ("register_overrides_state", "registration silently adopts, restores or un-excludes"),
    ("fold_sharp_s", "IDNA 2003 folding (ß -> ss) merges distinct names"),
    ("keep_root_dot", "trailing root dot makes a second identity"),
    ("no_strip", "outer whitespace is part of the name"),
    ("drop_invisible", "invisible characters are mapped away"),
    ("allow_hyphen34", "hyphens in positions 3-4 accepted"),
    ("ignore_namespace", "namespace not part of the identity key"),
    ("scoped_registration", "group managers register directly (DEC-063 path; refused by DEC-064)"),
    ("membership_without_target_authority", "membership added without authority over the group"),
    ("tag_grants_view", "a tag grants visibility"),
    ("responsible_grants_view", "a responsible person gains visibility"),
    ("suggested_applies", "suggested classifications drive applicability"),
    ("ignore_conflicts", "conflicting classifications confirmed"),
    ("merge_perspectives", "observations of different perspectives merged"),
    ("no_mixed_confirmation", "mixed-script registration without confirmation (W-3)"),
    ("token_authorise", "a service token may authorise (W-6)"),
    ("stale_authorise", "authorisation without a fresh second factor (W-6)"),
    ("list_frozen", "archived and excluded shown in the default list (W-9)"),
    ("leak_missing", "a missing id answers differently from a hidden one (F-078)"),
    ("forbid_hidden", "a hidden asset answers permission-denied, a missing one not-found (F-078)"),
)
# F-078: every actor-facing operation on an existing asset, with A1 replaced by the id under test
ACTOR_OPS = (
    ("transition", "{id}", "managed", "{actor}"),
    ("transition", "{id}", "archived", "{actor}"),
    ("transition", "{id}", "excluded", "{actor}"),
    ("transition", "{id}", "discovered", "{actor}"),
    ("authorise", "{id}", "{actor}"),
    ("group_add", "{id}", "GA", "{actor}"),
    ("group_add", "{id}", "GB", "{actor}"),
    ("group_remove", "{id}", "GC", "{actor}"),
    ("tag", "{id}", "pci", "{actor}"),
    ("assign", "{id}", "p_resp", "technical", "{actor}"),
    ("unassign", "{id}", "p_resp", "technical", "{actor}"),
    ("criticality", "{id}", "high", "{actor}"),
    ("confirm", "{id}", "sending", "{actor}"),
    ("dismiss", "{id}", "web", "{actor}"),
)
# The asset that exists but is hidden from group actors: in group GC (no group actor covers GC),
# or ungrouped (discovered, and excluded after discovery), in every lifecycle state.
HIDDEN_SETUPS = {
    "managed": [("register", "h.example", "public", "admin", "GC")],
    "third-party": [
        ("register", "h.example", "public", "admin", "GC"),
        ("transition", "A1", "third-party", "admin"),
    ],
    "archived": [
        ("register", "h.example", "public", "admin", "GC"),
        ("transition", "A1", "archived", "admin"),
    ],
    "discovered": [("discover", "h.example", "public", "fixture")],
    "excluded": [
        ("discover", "h.example", "public", "fixture"),
        ("transition", "A1", "excluded", "admin"),
    ],
}


def _answer(model: Model, op: tuple) -> tuple:
    before = model.snapshot()
    try:
        res, changed = run(model, op)
    except Exception as exc:  # a crash is an answer that differs
        return ("crash", type(exc).__name__), True
    return (res.result, res.asset, res.event, res.warnings, res.name), changed or (
        model.snapshot() != before
    )


def missing_vs_hidden(**weaken: bool) -> tuple[int, list[str]]:
    """F-078 pairwise property: for every actor, every actor-facing operation and every state of
    an asset the actor cannot see, the answer equals the answer for an id that does not exist;
    neither changes the model or emits an event, and neither names an asset."""
    pairs, bad = 0, []
    for state, setup in HIDDEN_SETUPS.items():
        for actor in ACTORS:
            for template in ACTOR_OPS:
                hidden, missing = Model(**weaken), Model(**weaken)
                for op in setup:
                    run(hidden, op)
                    run(missing, op)
                if hidden.visible(actor, "A1"):
                    continue
                fill = {"{actor}": actor}
                op_h = tuple(fill.get(x, "A1" if x == "{id}" else x) for x in template)
                op_m = tuple(fill.get(x, "A7" if x == "{id}" else x) for x in template)
                (ans_h, ch_h), (ans_m, ch_m) = _answer(hidden, op_h), _answer(missing, op_m)
                pairs += 1
                where = f"{template[0]} by {actor} on a hidden {state} asset"
                if ans_h != ans_m:
                    bad.append(f"{where}: {ans_h} differs from missing {ans_m}")
                if ch_h or ch_m:
                    bad.append(f"{where}: state changed")
                if ans_h[0] != "crash" and (ans_h[1] is not None or ans_h[2] is not None):
                    bad.append(f"{where}: names an asset or emits an event {ans_h}")
                if ans_h[0] != "crash" and ans_h[0] not in ("not-found", "permission-denied"):
                    bad.append(f"{where}: answer {ans_h[0]}")
    return pairs, bad


# DEC-064 I-3b/I-3c: names in every relation to a scoped actor (absent, hidden or visible in each
# state, invalid, mixed script) and every group argument
REG_NAMES = ("u.example", "h.example", "not a name", "p\u0430ypal.example")
REG_SETUPS = {"absent": []} | {
    f"{state} in {g}": [("register", "h.example", "public", "admin", g), *rest]
    for g in ("GA", "GB", "GC")
    for state, rest in (
        ("managed", []),
        ("archived", [("transition", "A1", "archived", "admin")]),
        ("excluded", [("transition", "A1", "excluded", "admin")]),
    )
}


def scoped_registration_uniform(**weaken: bool) -> tuple[int, list[str]]:
    """Every actor without organisation-wide view and manage gets one answer for every
    registration request, before any input check or lookup, with no change and no event."""
    n, bad = 0, []
    scoped = [
        a
        for a, p in ACTORS.items()
        if p.get("domains.manage") is not None
        and (p.get("domains.manage") != "org" or p.get("domains.view") != "org")
    ]
    for actor in scoped:
        for where, setup in REG_SETUPS.items():
            for raw in REG_NAMES:
                for group in (None, "GA", "GB", "GC"):
                    m = Model(**weaken)
                    for op in setup:
                        run(m, op)
                    ans, changed = _answer(m, ("register", raw, "public", actor, group, True))
                    n += 1
                    if ans[0] != "permission-denied" or ans[1:3] != (None, None) or changed:
                        bad.append(f"{actor} registers {raw!r} ({where}, group {group}): {ans}")
    return n, bad


def outcome(model: Model, res: Result, case: dict) -> dict:
    of = case["expect"].get("of") or res.asset or "A1"
    a = model.assets.get(of)
    out = {
        "result": res.result,
        "asset": res.asset,
        "event": res.event,
        "name": res.name,
        "warnings": list(res.warnings),
        "count": len(model.assets),
    }
    if a is not None:
        out |= {
            "state": a.state,
            "authorised": a.authorised,
            "applicable": model.applicable(of),
            "responsible": model.responsible(of),
            "observations": {k: list(v) for k, v in a.observations.items()},
            "visible": {act: model.visible(act, of) for act in case["expect"].get("visible", {})},
        }
    if "list" in case["expect"]:
        out["list"] = {
            k: model.listing(k.split("+")[0], include_frozen=k.endswith("+frozen"))
            for k in case["expect"]["list"]
        }
    return out


def check_case(case: dict, **weaken: bool) -> list[str]:
    model = Model(case.get("profile", "v0.2"), **weaken)
    for op in case["setup"]:
        res, _ = run(model, op)
        if res.result not in ("ok", "known"):
            return [f"{case['id']}: setup {op} gave {res.result}"]
    before = {k: v.authorised for k, v in model.assets.items()}
    res, changed = run(model, case["op"])
    got = outcome(model, res, case)
    problems = []
    for key, want in case["expect"].items():
        if key == "of":
            continue
        if got.get(key, "<absent>") != want:
            problems.append(f"{case['id']}: {key} expected {want!r}, got {got.get(key)!r}")
    if res.event is None and changed and case["op"][0] != "discover":
        problems.append(f"{case['id']}: state changed without an audit event")
    if case["op"][0] != "authorise":
        for k, was in before.items():
            if model.assets[k].authorised and not was:
                problems.append(f"{case['id']}: {case['op'][0]} raised authorisation of {k}")
    return problems


def _safe_case(case: dict, flag: str) -> list[str]:
    try:
        return check_case(case, **{flag: True})
    except Exception as exc:  # a crash under a mutation is a detection
        return [f"{case['id']}: crashed with {type(exc).__name__}"]


def operations() -> list[tuple]:
    ops: list[tuple] = []
    for actor in ("admin", "mgr_a"):
        ops += [("transition", "A1", s, actor) for s in STATES]
        ops += [
            ("group_add", "A1", "GB", actor),
            ("group_remove", "A1", "GA", actor),
            ("tag", "A1", "pci", actor),
            ("assign", "A1", "p_resp", "technical", actor),
            ("confirm", "A1", "external", actor),
            ("confirm", "A1", "internal", actor),
            ("criticality", "A1", "critical", actor),
        ]
    ops += [
        ("authorise", "A1", "admin"),
        ("authorise", "A1", "auth_a"),
        ("suggest", "A1", "sending", "heuristic"),
        ("observe", "A1", "resolver-1", "192.0.2.10"),
        ("discover", "a.example", "public", "fixture"),
        ("discover", "found.example", "public", "fixture"),
        ("register", "a.example", "public", "admin"),
        ("register", "found.example", "public", "admin"),
    ]
    return ops


def _canon(obj: object) -> str:
    """Order-independent text of a snapshot (set order varies with string hash randomisation,
    which made the state count of DEV-075 vary between runs)."""
    if isinstance(obj, dict):
        return "{" + ",".join(f"{k!r}:{_canon(v)}" for k, v in sorted(obj.items(), key=repr)) + "}"
    if isinstance(obj, (set, frozenset)):
        return "{" + ",".join(sorted(_canon(v) for v in obj)) + "}"
    if isinstance(obj, (list, tuple)):
        return "[" + ",".join(_canon(v) for v in obj) + "]"
    return repr(obj)


def explore(**weaken: bool) -> tuple[int, int, list[str]]:
    """Breadth-first over operation sequences; -> (states, edges, violations)."""
    ops = operations()
    starts = []
    for start in (REG_A, DISC):
        m = Model(**weaken)
        run(m, start)
        starts.append(m)
    frontier, seen, edges, bad = starts, set(), 0, []
    for _ in range(DEPTH):
        nxt = []
        for m in frontier:
            key = _canon(m.snapshot())
            if key in seen:
                continue
            seen.add(key)
            for op in ops:
                child = Model(**weaken)
                child.assets = m.snapshot_assets()
                child.accounts = dict(m.accounts)
                before = {k: v.authorised for k, v in child.assets.items()}
                run(child, op)
                edges += 1
                for k, a in child.assets.items():
                    if a.authorised and not before.get(k, False) and op[0] != "authorise":
                        bad.append(f"{op} raised authorisation of {k}")
                    if a.authorised and a.state != "managed":
                        bad.append(f"{op}: {k} authorised while {a.state}")
                nxt.append(child)
        frontier = nxt
    return len(seen), edges, bad


def markdown() -> str:
    lines = [
        "<!-- SPDX-License-Identifier: AGPL-3.0-only -->",
        "# WP-011 synthetic case matrix (generated by check_cases.py --markdown)",
        "",
        "Hand-written expectations in [cases.py](cases.py), checked against the reference model",
        "[asset_model.py](asset_model.py). Synthetic names under reserved example domains only.",
        "",
        "| Case | Requirements | Title | Setup | Operation | Expected |",
        "|---|---|---|---|---|---|",
    ]
    for c in CASES:
        setup = "; ".join(" ".join(map(str, op)) for op in c["setup"]) or "—"
        op = " ".join(str(x) for x in c["op"]).replace("|", "\\|")
        exp = ", ".join(f"{k}={v}" for k, v in c["expect"].items()).replace("|", "\\|")
        lines.append(
            f"| {c['id']} | {', '.join(c['req'])} | {c['title']} | {setup} | {op} | {exp} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if argv[1:] == ["--markdown"]:
        sys.stdout.write(markdown())
        return 0
    ok = True
    problems = [p for c in CASES for p in check_case(c)]
    print(
        f"cases: {len(CASES) - len({p.split(':')[0] for p in problems})}/{len(CASES)} as expected"
    )
    for p in problems:
        print(f"FAIL {p}")
    ok &= not problems
    ids = [c["id"] for c in CASES]
    if len(set(ids)) != len(ids):
        print("FAIL duplicate case ids")
        ok = False
    covered = {r for c in CASES for r in c["req"]}
    for req in REQUIRED:
        n = sum(req in c["req"] for c in CASES)
        print(f"trace {req}: {n} cases")
        ok &= n > 0
    states, edges, bad = explore()
    print(f"authorisation property: {states} states, {edges} operations, {len(bad)} violations")
    ok &= not bad
    pairs, nf = missing_vs_hidden()
    print(f"missing-versus-hidden property: {pairs} pairs, {len(nf)} violations")
    for p in nf[:5]:
        print(f"FAIL {p}")
    ok &= pairs > 0 and not nf
    n_reg, reg_bad = scoped_registration_uniform()
    print(f"scoped-registration property: {n_reg} requests, {len(reg_bad)} violations")
    for p in reg_bad[:5]:
        print(f"FAIL {p}")
    ok &= n_reg > 0 and not reg_bad
    if not covered >= set(REQUIRED):
        ok = False
    detected = 0
    for flag, text in MUTATIONS:
        case_fail = [p for c in CASES for p in _safe_case(c, flag)]
        prop = [] if case_fail else explore(**{flag: True})[2]
        if not case_fail and not prop:
            prop = missing_vs_hidden(**{flag: True})[1]
        if not case_fail and not prop:
            prop = scoped_registration_uniform(**{flag: True})[1]
        hit = bool(case_fail or prop)
        detected += hit
        first = (case_fail or prop or ["not detected"])[0]
        print(f"{'DETECTED' if hit else 'MISSED  '} mutation {flag} ({text}): {first}")
    print(f"mutations: {detected}/{len(MUTATIONS)} detected")
    for flag in ("adopt_authorises", "keep_authorisation"):  # the property alone, too
        _, _, prop = explore(**{flag: True})
        print(f"property alone on {flag}: {len(prop)} violations ({prop[0] if prop else '-'})")
        ok &= bool(prop)
    _, reg = scoped_registration_uniform(scoped_registration=True)
    print(
        f"scoped-registration alone on scoped_registration: {len(reg)} violations "
        f"({reg[0] if reg else '-'})"
    )
    ok &= bool(reg)
    for flag in ("leak_missing", "forbid_hidden"):  # the F-078 property alone, too
        _, nf = missing_vs_hidden(**{flag: True})
        print(
            f"missing-versus-hidden alone on {flag}: {len(nf)} violations ({nf[0] if nf else '-'})"
        )
        ok &= bool(nf)
    ok &= detected == len(MUTATIONS)
    print(f"WP-011 case matrix check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
