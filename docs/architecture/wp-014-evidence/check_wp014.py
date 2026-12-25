# SPDX-License-Identifier: AGPL-3.0-only
"""WP-014 offline matrix check (COORD-20261223-PO-014, DEV-086; corrected for
COORD-20261224-PO-002, DEV-087). Standard library only.

Runs the hand-written cases, the properties below and every mutation (counterexample), checks
that every requirement is traced, that the matrix is identical under two string hash seeds and
that the committed case-matrix.md is current.

Properties:
- PP1 no weakening: every sequence of up to three policy operations from 17 (5,219 sequences),
  including a malformed restriction and a confirmed loosening:
  after every operation no effective value of any domain, check and setting is weaker than the
  effective restriction, and the effective value and source equal an independent oracle.
- PP2 refusals change nothing: every refused policy operation in PP1 leaves the stored state
  unchanged.
- SG1 bounded stop: six stop conditions (kill switch, revocation, domain disabled, check
  disabled by policy, window end, asset leaving managed) at every time 0..14, for four step
  profiles (one with an overrunning final step), two jobs and one worker: no step starts at or
  after the condition, queued work stops at the condition's tick, running work ends at most
  STEP_BOUND after it, no result is committed at or after the condition (D-9), no stopped job
  yields a result, and the two jobs never overlap.
- SG4 capacity (F-087): every ordered triple of five step profiles (overrunning, long, short,
  multi-step) with one or two workers, without a stop and with a kill switch at seven times:
  at every instant at most `workers` steps run (half-open occupancy), no step lasts longer than
  STEP_BOUND, an overrunning step ends exactly at its deadline and its job stops there with
  ERROR, every stop is audited at most STEP_BOUND after the kill, and nothing completes at or
  after it.
- SG2 destinations: every ordered pair of 19 fixture addresses as the answer of an authorised
  target with an own CIDR grant, as a rebinding sequence, and with a reported peer that differs:
  allowed exactly when every answer is a public stand-in or inside the own grant; pinned to the
  validated address; a different peer is refused. The same internal address for another target
  is refused.
- SG3 discovery: discovery from an authorised target, then jobs and authorisation attempts on
  every discovered name: never authorised, never assessed.
"""

from __future__ import annotations

import copy
import itertools
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import policy_model as pm  # noqa: E402
import scope_model as sm  # noqa: E402
import wp014_cases as c  # noqa: E402

REQUIRED = ("CORE-002", "CORE-003", "CORE-008", "CORE-009", "AST-011", "SEC-005", "SEC-013")
MUTATIONS = {**pm.MUTATIONS, **sm.MUTATIONS}
PROPERTY_REQ = {
    "PP1": "CORE-002 CORE-003 AST-011",
    "PP2": "CORE-003 AST-011",
    "SG1": "CORE-008 SEC-013",
    "SG2": "CORE-009 SEC-005",
    "SG3": "CORE-009 SEC-013",
    "SG4": "CORE-008 SEC-013",
}

# -- PP1 / PP2 -------------------------------------------------------------------------------

POLICY_OPS: list[tuple[str, str, tuple]] = [
    ("assign org strict", "assign", ("org_admin", pm.ORG, "aegis.strict")),
    ("assign GA weekly", "assign", ("org_admin", "GA", "weekly")),
    ("assign GB strict", "assign", ("org_admin", "GB", "aegis.strict")),
    (
        "override a spf interval 604800",
        "override",
        ("mgr_a", "a.example", "spf.record", "interval", 604800),
    ),
    (
        "override c dmarc severity low",
        "override",
        ("mgr_a", "c.example", "dmarc.policy", "severity", "low"),
    ),
    (
        "override c dmarc disabled",
        "override",
        ("mgr_a", "c.example", "dmarc.policy", "enabled", False),
    ),
    ("override a spf disabled", "override", ("mgr_a", "a.example", "spf.record", "enabled", False)),
    ("restrict spf max 86400", "restrict", ("org_admin", "spf.record", "max_interval", 86400)),
    ("restrict spf max removed", "restrict", ("org_admin", "spf.record", "max_interval", None)),
    (
        "restrict spf max removed, confirmed",
        "restrict",
        ("org_admin", "spf.record", "max_interval", None, True),
    ),
    (
        "restrict spf max -1 (malformed)",
        "restrict",
        ("org_admin", "spf.record", "max_interval", -1),
    ),
    (
        "restrict dmarc min critical",
        "restrict",
        ("org_admin", "dmarc.policy", "min_severity", "critical"),
    ),
    ("restrict dmarc min low", "restrict", ("org_admin", "dmarc.policy", "min_severity", "low")),
    ("restrict spf mandatory", "restrict", ("org_admin", "spf.record", "mandatory", True)),
    ("primary c GA", "set_primary", ("org_admin", "c.example", "GA")),
    (
        "save weekly v2 spf disabled",
        "save_policy",
        ("org_admin", "weekly", {"spf.record": {"enabled": False}}),
    ),
    ("move c out of GA", "move", ("c.example", "GA", False)),
]


def _policy_start(weaken: dict) -> pm.PolicyStore:
    p = pm.PolicyStore(weaken=dict(weaken))
    p.save_policy("org_admin", "weekly", {"spf.record": {"interval": 604800, "severity": "low"}})
    return p


def oracle_restriction(p: pm.PolicyStore, check: str) -> dict[str, object]:
    plat, org = pm.PLATFORM_RESTRICTIONS[check], p.org_restrictions.get(check, {})
    mand = bool(plat["mandatory"]) or bool(org.get("mandatory", False))
    ivs = [v for v in (plat["max_interval"], org.get("max_interval")) if v is not None]
    sevs = [v for v in (plat["min_severity"], org.get("min_severity")) if v is not None]
    return {
        "mandatory": mand,
        "max_interval": min(ivs) if ivs else None,
        "min_severity": max(sevs, key=pm.sev_rank) if sevs else None,
    }


def oracle_effective(p: pm.PolicyStore, d: str, check: str, s: str) -> tuple[object, str]:
    def values(name: str) -> tuple[dict, str]:
        if name in pm.BUILTIN:
            return pm.BUILTIN[name], f"{name}@1"
        return p.custom[name][-1], f"{name}@{len(p.custom[name])}"

    stack = [("platform", *values(pm.PLATFORM_DEFAULT))]
    if pm.ORG in p.assignments:
        stack.append(("organisation", *values(p.assignments[pm.ORG])))
    prim = p.primary.get(d)
    if prim is not None and d in p.groups[prim]:
        g = prim if prim in p.assignments else None
    else:
        cands = [x for x in pm.GROUPS if d in p.groups[x] and x in p.assignments]
        g = cands[0] if len(cands) == 1 else None
    if g:
        vals, ver = values(p.assignments[g])
        stack.append((f"group:{g}", vals, ver))
    value, source = None, ""
    for layer, vals, ver in stack:
        if s in vals.get(check, {}):
            value, source = vals[check][s], f"{layer}:{ver}"
    if s in p.overrides.get(d, {}).get(check, {}):
        value, source = p.overrides[d][check][s], f"domain:{d}"
    r = oracle_restriction(p, check)
    if s == "enabled" and r["mandatory"] and value is False:
        return True, "restriction"
    if s == "interval" and r["max_interval"] is not None and int(value) > int(r["max_interval"]):
        return r["max_interval"], "restriction"
    floor = r["min_severity"]
    if s == "severity" and floor is not None and pm.sev_rank(value) < pm.sev_rank(floor):
        return r["min_severity"], "restriction"
    return value, source


def _weaker(p: pm.PolicyStore, check: str, s: str, value: object) -> bool:
    r = oracle_restriction(p, check)
    if s == "enabled":
        return bool(r["mandatory"]) and value is False
    if s == "interval":
        return r["max_interval"] is not None and int(value) > int(r["max_interval"])
    return r["min_severity"] is not None and pm.sev_rank(value) < pm.sev_rank(r["min_severity"])


def _stored(p: pm.PolicyStore) -> str:
    return repr(
        (
            sorted((g, sorted(m)) for g, m in p.groups.items()),
            sorted(p.primary.items()),
            sorted((k, repr(v)) for k, v in p.custom.items()),
            sorted(p.assignments.items()),
            repr(
                sorted(
                    (d, sorted((ch, sorted(v.items())) for ch, v in o.items()))
                    for d, o in p.overrides.items()
                )
            ),
            repr(sorted((ch, sorted(v.items())) for ch, v in p.org_restrictions.items())),
        )
    )


def check_policy_sequences(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for length in range(1, 4):
        for seq in itertools.product(range(len(POLICY_OPS)), repeat=length):
            n += 1
            p = _policy_start(weaken)
            for i in seq:
                label, op, args = POLICY_OPS[i]
                before = _stored(p)
                r = getattr(p, op)(*copy.deepcopy(args))
                if r not in (None, "ok") and _stored(p) != before:
                    failures.append(f"PP2 {label} refused ({r}) but changed state")
            for d in pm.DOMAINS:
                res = p.resolve(d)["checks"]
                for check in pm.CHECKS:
                    for s in pm.SETTINGS:
                        e = res[check][s]
                        if _weaker(p, check, s, e["value"]):
                            failures.append(f"PP1 weaker {d} {check} {s} after {seq}")
                        want = oracle_effective(p, d, check, s)
                        got = (
                            e["value"],
                            e["source"].split(":")[0]
                            if e["source"].startswith("restriction")
                            else e["source"],
                        )
                        if (want[0], want[1]) != got:
                            failures.append(
                                f"PP1 oracle {d} {check} {s} {got} != {want} after {seq}"
                            )
    return failures, n


# -- SG1 -------------------------------------------------------------------------------------

STOPS = {
    "kill switch": lambda te: ([(te, "set_kill", ("org_admin", True))], ((0, 100),)),
    "revocation": lambda te: ([(te, "revoke", ("org_admin", "www.a.example"))], ((0, 100),)),
    "domain disabled": lambda te: (
        [(te, "enable_domain", ("mgr_a", "a.example", False))],
        ((0, 100),),
    ),
    "check disabled": lambda te: ([(te, "policy_off", ())], ((0, 100),)),
    "window end": lambda te: ([], ((0, te),) if te > 0 else ((50, 100),)),
    "asset leaves managed": lambda te: (
        [(te, "asset_transition", ("www.a.example", "archived"))],
        ((0, 100),),
    ),
}
PROFILES = ((3, 3, 3), (2, 5, 10), (10, 1), (4, 12))


def check_bounded_stop(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for (name, make), te, prof in itertools.product(STOPS.items(), range(15), PROFILES):
        n += 1
        world = c._world(weaken)
        events, windows = make(te)
        world.authorise("org_admin", "www.a.example", ("active",), windows)
        world.policy_off = lambda w=world: w.policy.override(  # type: ignore[attr-defined]
            "org_admin", "a.example", "web.tls", "enabled", False
        )
        jobs = [c._job("J1", durations=prof), c._job("J2", durations=prof)]
        sm.run(world, jobs, events, horizon=80)
        stops = {e[1]: e[3] for e in world.events if e[0] == "assessment.stopped"}
        for j in jobs:
            tag = f"SG1 {name} te={te} {prof} {j.id}"
            if any(start >= te for start, _, _ in j.executed):
                failures.append(f"{tag}: step started at or after the stop")
            if j.status == "done" and sum(prof) > te and j.executed[-1][0] >= te:
                failures.append(f"{tag}: completed after the stop")
            if j.status not in ("done", "stopped"):
                failures.append(f"{tag}: left {j.status}")
            if j.status == "stopped":
                end = j.executed[-1][1] if j.executed else stops.get(j.id, 0)
                if end > te + sm.STEP_BOUND or stops.get(j.id, 10**6) > te + sm.STEP_BOUND:
                    failures.append(f"{tag}: stopped after the bound")
                if not j.executed and j.id in stops and stops[j.id] != te and stops[j.id] > te:
                    failures.append(f"{tag}: queued job stopped late at {stops[j.id]}")
                if sm.outcome(j) == "result":
                    failures.append(f"{tag}: stopped job yields a result")
            if j.status == "done" and j.executed and j.executed[0][0] >= te:
                failures.append(f"{tag}: ran entirely after the stop")
            if j.status == "done" and j.executed[-1][1] >= te:
                failures.append(f"{tag}: result committed at or after the stop")
        if _overlap([iv for j in jobs for iv in j.executed]) > 1:
            failures.append(f"SG1 {name} te={te} {prof}: steps overlap on one worker")
        if [e for e in world.events if e[0] == "assessment.stopped"] and not [
            e for e in world.events if e[0] == "assessment.refused"
        ]:
            failures.append(f"SG1 {name} te={te} {prof}: stop without refusal audit")
    return failures, n


def _overlap(intervals: list[tuple[int, int, str]]) -> int:
    """Largest number of half-open [start, end) intervals running at one instant."""
    points = sorted(
        [(s, 1) for s, e, _ in intervals if e > s] + [(e, -1) for s, e, _ in intervals if e > s]
    )
    best = cur = 0
    for _, d in points:  # ends sort before starts at the same instant (-1 < 1)
        cur += d
        best = max(best, cur)
    return best


# -- SG4 -------------------------------------------------------------------------------------

CAPACITY_PROFILES = ((11,), (5,), (3, 12), (1, 1, 1), (10,))
KILLS = (None, 0, 2, 5, 9, 10, 11, 13)


def check_capacity(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for workers, kill, profs in itertools.product(
        (1, 2), KILLS, itertools.product(CAPACITY_PROFILES, repeat=3)
    ):
        n += 1
        world = c._world(weaken)
        world.authorise("org_admin", "www.a.example", ("active",), ((0, 100),))
        jobs = [c._job(f"J{i}", durations=d) for i, d in enumerate(profs)]
        events = [] if kill is None else [(kill, "set_kill", ("org_admin", True))]
        sm.run(world, jobs, events, horizon=80, workers=workers)
        tag = f"SG4 w={workers} kill={kill} {profs}"
        if _overlap([iv for j in jobs for iv in j.executed]) > workers:
            failures.append(f"{tag}: more than {workers} steps at once")
        stops = {e[1]: e[3] for e in world.events if e[0] == "assessment.stopped"}
        done = {e[1]: e[2] for e in world.events if e[0] == "assessment.completed"}
        for j in jobs:
            for (s, e, _), d in zip(j.executed, [d for _, _, d in j.steps], strict=False):
                if e - s > sm.STEP_BOUND:
                    failures.append(f"{tag} {j.id}: step longer than the bound")
                if d > sm.STEP_BOUND and (e != s + sm.STEP_BOUND or j.reason != "deadline"):
                    failures.append(f"{tag} {j.id}: overrun not stopped at its deadline")
                if d > sm.STEP_BOUND and stops.get(j.id) != e:
                    failures.append(f"{tag} {j.id}: deadline stop not at the step end")
            if j.status not in ("done", "stopped"):
                failures.append(f"{tag} {j.id}: left {j.status}")
            if j.status == "stopped" and j.id in done:
                failures.append(f"{tag} {j.id}: stopped job also completed")
            if kill is not None:
                if j.id in done and done[j.id] >= kill:
                    failures.append(f"{tag} {j.id}: completed at or after the kill")
                if j.id in stops and stops[j.id] > kill + sm.STEP_BOUND:
                    failures.append(f"{tag} {j.id}: stop audited after the bound")
    return failures, n


# -- SG2 -------------------------------------------------------------------------------------

POOL = [
    c.PUB,
    "203.0.113.11",
    c.PUB6,
    "10.20.30.5",
    "10.20.30.200",
    *(a for _, a, _ in c.SENSITIVE),
    "198.51.100.7",
    "10.20.31.5",
]
GRANT = "10.20.30.0/24"


def _expected_allowed(addr: str) -> bool:
    import ipaddress

    a = ipaddress.ip_address(addr)
    return any(a in n for n in sm.SIMULATED_PUBLIC) or (
        a.version == 4 and a in ipaddress.ip_network(GRANT)
    )


def check_destinations(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    for x, y in itertools.product(POOL, repeat=2):
        n += 3
        allowed = _expected_allowed(x) and _expected_allowed(y)
        j = c._dest(weaken, [[x, y]], (GRANT,))
        if (j.status == "done") != allowed:
            failures.append(f"SG2 answer {x},{y}: {j.status} {j.reason}")
        j = c._dest(
            weaken,
            [[x], [y]],
            (GRANT,),
            steps=[("connect", "www.a.example", 3), ("connect", "www.a.example", 3)],
        )
        if _expected_allowed(x) and _expected_allowed(y):
            if j.status != "done":
                failures.append(f"SG2 rebinding {x}->{y}: {j.status} {j.reason}")
        elif _expected_allowed(x) and j.status == "done":
            failures.append(f"SG2 rebinding {x}->{y}: second resolution not validated")
        if _expected_allowed(x) and x != y:
            j = c._dest(weaken, [[x]], (GRANT,), peers={("www.a.example", x): y})
            if j.reason != "destination-mismatch":
                failures.append(f"SG2 peer {x} reported {y}: {j.status} {j.reason}")
    for addr in ("10.20.30.5", "10.20.30.200"):
        n += 1
        world = c._world(weaken, {"www.a.example": [[c.PUB]], "b.example": [[addr]]})
        world.enable_domain("org_admin", "b.example", True)
        world.policy.override("org_admin", "b.example", "web.tls", "enabled", True)
        world.authorise("org_admin", "www.a.example", ("active",), ((0, 60),), (GRANT,))
        world.authorise("org_admin", "b.example", ("active",), ((0, 60),))
        j = sm.Job("J2", "b.example", "web.tls", [("connect", "b.example", 3)])
        sm.run(world, [j], [], horizon=20)
        if j.status == "done":
            failures.append(f"SG2 other target {addr}: grant of www.a.example applied")
    return failures, n


# -- SG3 -------------------------------------------------------------------------------------


def check_discovery(weaken: dict) -> tuple[list[str], int]:
    failures: list[str] = []
    n = 0
    names = ["new.a.example", "mail.a.example", "x.www.a.example", "b2.b.example"]
    for k in range(1, len(names) + 1):
        for subset in itertools.combinations(names, k):
            n += 1
            world = c._world(weaken, {nm: [[c.PUB]] for nm in names} | {"www.a.example": [[c.PUB]]})
            world.enable_domain("org_admin", "b.example", True)
            world.authorise("org_admin", "www.a.example", ("active", "discovery"), ((0, 60),))
            explicit = set(world.auths)
            world.discover("www.a.example", list(subset))
            if set(world.auths) - explicit:
                failures.append(f"SG3 {subset}: discovery added authorisation")
            for nm in subset:
                if world.authorise("org_admin", nm, ("active",), ((0, 60),)) != "not-managed":
                    failures.append(f"SG3 {nm}: discovered name authorised")
                j = sm.Job("D-" + nm, nm, "web.tls", [("connect", nm, 2)])
                sm.run(world, [j], [], horizon=10)
                if j.executed:
                    failures.append(f"SG3 {nm}: discovered name assessed")
    return failures, n


# -- evaluation, matrix ----------------------------------------------------------------------


def run_cases(weaken: dict) -> dict[str, str]:
    out = {}
    for x in c.CASES:
        try:
            out[x["id"]] = x["fn"](weaken)
        except Exception as exc:  # a mutation may break a case; that counts as a detection
            out[x["id"]] = f"error {type(exc).__name__}"
    return out


PROPERTIES = {
    "PP1/PP2": check_policy_sequences,
    "SG1": check_bounded_stop,
    "SG2": check_destinations,
    "SG3": check_discovery,
    "SG4": check_capacity,
}


def evaluate(weaken: dict) -> tuple[list[str], list[str], dict[str, int]]:
    observed = run_cases(weaken)
    case_fail = [x["id"] for x in c.CASES if observed[x["id"]] != x["expect"]]
    prop_fail: list[str] = []
    counts: dict[str, int] = {}
    for name, fn in PROPERTIES.items():
        f, n = fn(weaken)
        prop_fail += f
        counts[name] = n
    return case_fail, prop_fail, counts


def mutation_table() -> list[tuple[str, str, list[str], int]]:
    rows = []
    for flag, what in MUTATIONS.items():
        cf, pf, _ = evaluate({flag: True})
        rows.append((flag, what, cf, len(pf)))
    return rows


def matrix(rows: list[tuple[str, str, list[str], int]] | None = None) -> str:
    rows = rows if rows is not None else mutation_table()
    observed = run_cases({})
    lines = [
        "<!-- SPDX-License-Identifier: AGPL-3.0-only -->",
        "# WP-014 case matrix (generated by check_wp014.py --markdown; do not edit)",
        "",
        "Synthetic, offline: no traffic, no real data. Kinds: positive, negative, conflict.",
        "",
        "| ID | Requirements | Kind | Case | Expected | Observed |",
        "|---|---|---|---|---|---|",
    ]
    for x in c.CASES:
        ok = "as expected" if observed[x["id"]] == x["expect"] else f"DIFFERS: {observed[x['id']]}"
        req = " ".join(x["req"])
        lines.append(f"| {x['id']} | {req} | {x['kind']} | {x['title']} | `{x['expect']}` | {ok} |")
    lines += [
        "",
        "## Requirement trace",
        "",
        "| Requirement | Positive | Negative | Conflict | Properties | Counterexamples |",
        "|---|---|---|---|---|---|",
    ]
    detected_by_req: dict[str, set[str]] = {r: set() for r in REQUIRED}
    for flag, _, cf, _pv in rows:
        for x in c.CASES:
            if x["id"] in cf:
                for r in x["req"]:
                    detected_by_req.setdefault(r, set()).add(flag)
    for r in REQUIRED:
        k = {
            kind: sum(r in x["req"] and x["kind"] == kind for x in c.CASES)
            for kind in ("positive", "negative", "conflict")
        }
        props = " ".join(p for p, req in PROPERTY_REQ.items() if r in req.split())
        n_det = len(detected_by_req[r])
        lines.append(
            f"| {r} | {k['positive']} | {k['negative']} | {k['conflict']} | {props} | {n_det} |"
        )
    lines += [
        "",
        "## Counterexamples (mutations)",
        "",
        "| Switch | Weakened rule | Cases that fail | Property violations |",
        "|---|---|---|---|",
    ]
    for flag, what, cf, pv in rows:
        lines.append(f"| `{flag}` | {what} | {', '.join(cf) or '-'} | {pv} |")
    return "\n".join(lines) + "\n"


def run_seeded(seed: str, *args: str) -> str:
    """F-085 pattern: a child whose string hash seed really is `seed`, without user site,
    PYTHONPATH or startup file, writing UTF-8."""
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
    a, b, d = (run_seeded(s, "--hash-probe").strip() for s in ("0", "0", "1"))
    return a == b != d and a.startswith("hash_randomization=0 "), f"seed 0: {a}; seed 1: {d}"


def main(argv: list[str]) -> int:
    if argv[1:] == ["--hash-probe"]:
        print(f"hash_randomization={sys.flags.hash_randomization} hash={hash('aegis-wp014')}")
        return 0
    if argv[1:] == ["--markdown"]:
        sys.stdout.write(matrix())
        return 0
    cf, pf, counts = evaluate({})
    print(f"cases: {len(c.CASES) - len(cf)}/{len(c.CASES)} as expected")
    for i in cf:
        print("FAIL case", i)
    print(
        f"properties: PP1/PP2 {counts['PP1/PP2']} policy sequences, SG1 {counts['SG1']} stop "
        f"schedules, SG2 {counts['SG2']} destination runs, SG3 {counts['SG3']} discovery sets, "
        f"SG4 {counts['SG4']} capacity schedules: {len(pf)} violations"
    )
    for f in pf[:10]:
        print("FAIL", f)
    ok = not cf and not pf
    for r in REQUIRED:
        k = {
            kind: sum(r in x["req"] and x["kind"] == kind for x in c.CASES)
            for kind in ("positive", "negative", "conflict")
        }
        pos, neg, con = k["positive"], k["negative"], k["conflict"]
        print(f"trace {r}: {pos} positive, {neg} negative, {con} conflict")
        ok = ok and sum(k.values()) > 0
    rows = mutation_table()
    caught = 0
    for flag, what, mcf, pv in rows:
        found = bool(mcf) or pv > 0
        caught += found
        verdict = "PASS" if found else "FAIL"
        print(f"{verdict} mutation {flag} ({what}): {len(mcf)} cases, {pv} property violations")
    print(f"mutations: {caught}/{len(rows)} detected")
    ok = ok and caught == len(rows)
    seeded, seen = seed_control()
    print(f"seed control effective: {seeded} ({seen})")
    current_matrix = matrix(rows)
    outs = {run_seeded(s, "--markdown") for s in ("0", "1")}
    same = seeded and outs == {current_matrix}
    path = HERE / "case-matrix.md"
    committed = path.read_text(encoding="utf-8") if path.exists() else ""
    print(
        f"determinism: matrix identical under hash seeds 0 and 1: {same}; "
        f"committed case-matrix.md current: {committed == current_matrix}"
    )
    ok = ok and same and committed == current_matrix
    print(f"WP-014 policy and scope check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    raise SystemExit(main(sys.argv))
