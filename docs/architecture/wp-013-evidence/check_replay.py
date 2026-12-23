# SPDX-License-Identifier: AGPL-3.0-only
"""WP-013 replay check (PO-009). Offline, deterministic, standard library only.

1. Fixtures: every replay fixture gives its hand-written aggregate state, reason and confidence;
   every result id equals the recorded golden value exactly (golden.json) and equals an
   independent SHA-256 re-derivation of the record; all eight CORE-001 states occur.
2. Finding sequences and access cases give their hand-written outcome.
3. Properties:
   D  determinism: every permutation of each fixture's evidence, and a second evaluation, give
      byte-identical results; the dump is identical under two string hash seeds.
   R  historical reproducibility: for every subset of a timeline of evidence and every as_of,
      evaluating with all evidence equals evaluating with only the evidence observed by as_of.
   F  findings: for every sequence of up to three results, a finding is resolved exactly when an
      open finding meets PASS; ERROR, UNKNOWN, SKIPPED, NOT_APPLICABLE and INFO never resolve.
   A  access: for every actor and result, a hidden result answers like a missing one; evidence
      payloads appear exactly when evidence.view covers the asset.
4. Counterexamples: each weakened rule must be detected by (1)-(3).

Usage (repository root):
  python3 -I -B docs/architecture/wp-013-evidence/check_replay.py
  python3 -I -B docs/architecture/wp-013-evidence/check_replay.py --markdown > .../replay-matrix.md
  python3 -I -B docs/architecture/wp-013-evidence/check_replay.py --record   (rewrites golden.json)
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import assessment_model as am
import replay_fixtures as rf

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden.json"
REQUIRED = ("CORE-001", "CORE-010", "NFR-017", "NFR-020")
MUTATIONS = (
    ("wallclock_in_digest", "the wall clock enters the result"),
    ("order_in_digest", "evidence order enters the result"),
    ("order_dependent", "first evidence instead of the latest per perspective"),
    ("future_evidence", "evidence observed after as_of is used"),
    ("stale_as_current", "stale evidence treated as current"),
    ("missing_as_fail", "missing evidence reported as FAIL"),
    ("merge_perspectives", "any PASS perspective wins over a conflict"),
    ("accept_unsupported", "an unsupported evidence contract version is read"),
    ("resolve_on_error", "an execution failure resolves a finding"),
    ("resolve_on_unknown", "UNKNOWN resolves a finding"),
    ("hidden_leak", "a hidden result answers differently from a missing one"),
    ("redaction_leak", "evidence payloads shown without evidence.view"),
)


def run(fx: dict, a: am.Assessor) -> list[dict] | tuple[str, str]:
    try:
        return a.evaluate(
            fx["check"], fx["version"], fx["asset"], list(fx["evidence"]), fx["as_of"], fx["policy"]
        )
    except am.ContractError as exc:
        return ("contract-error", str(exc))


def independent_id(record: dict) -> str:
    """Re-derives a result id without the model's canonical(): the record minus its id, JSON
    with sorted keys and compact separators, UTF-8, SHA-256."""
    body = {k: v for k, v in record.items() if k != "id"}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def dump(weaken: dict) -> dict:
    a = am.Assessor(**weaken)
    out = {}
    for fx in rf.FIXTURES:
        res = run(fx, a)
        out[fx["id"]] = list(res) if isinstance(res, tuple) else [r["id"] for r in res]
    return out


def check_fixtures(weaken: dict, golden: dict) -> tuple[list[str], set[str]]:
    bad: list[str] = []
    seen: set[str] = set()
    a = am.Assessor(**weaken)
    for fx in rf.FIXTURES:
        res = run(fx, a)
        if isinstance(res, tuple):
            got = (res[0], res[1], None)
            ids = list(res)
        else:
            agg = res[-1]
            got = (agg["state"], agg["reason"], agg["confidence"])
            ids = [r["id"] for r in res]
            seen |= {r["state"] for r in res}
            for r in res:
                if r["id"] != independent_id(r):
                    bad.append(f"{fx['id']}: id is not the SHA-256 of the canonical record")
        if got != fx["expect"]:
            bad.append(f"{fx['id']}: got {got}, expected {fx['expect']}")
        if golden and golden.get(fx["id"]) != ids:
            bad.append(f"{fx['id']}: result ids differ from golden.json")
    return bad, seen


def _results() -> dict[str, dict]:
    a = am.Assessor()
    out = {}
    for fx in rf.FIXTURES:
        res = run(fx, a)
        if not isinstance(res, tuple):
            out[fx["id"]] = res[-1]
    return out


def check_findings(weaken: dict) -> list[str]:
    bad: list[str] = []
    a = am.Assessor(**weaken)
    results = _results()
    for seq in rf.FINDING_SEQUENCES:
        findings: dict = {}
        for fid in seq["states"]:
            a.apply(findings, results[fid])
        got = next(iter(findings.values())).status if findings else None
        if got != seq["expect"]:
            bad.append(f"{seq['id']}: finding {got}, expected {seq['expect']}")
    # property F: every sequence of up to three results against an independent oracle
    pool = list(results.values())
    for n in range(1, 4):
        for seq in itertools.product(pool, repeat=n):
            findings = {}
            status = None
            for r in seq:
                r2 = dict(r, asset="A1", check="dmarc.policy")
                a.apply(findings, r2)
                if r["state"] in ("FAIL", "WARNING"):
                    status = "open"
                elif r["state"] == "PASS" and status == "open":
                    status = "resolved"
            got = findings[("A1", "dmarc.policy")].status if findings else None
            if got != status:
                states = [r["state"] for r in seq]
                bad.append(f"F {states}: finding {got}, expected {status}")
    return bad


def _view_kind(v: object) -> str:
    if isinstance(v, str):
        return v
    shown = v["evidence"]  # type: ignore[index]
    return "payload" if shown and all("payload" in e for e in shown) else "redacted"


def check_access(weaken: dict) -> list[str]:
    bad: list[str] = []
    a = am.Assessor(**weaken)
    results = _results()
    store = {e.id: e for fx in rf.FIXTURES for e in fx["evidence"]}
    for case in rf.ACCESS:
        r = results.get(case["fixture"]) if case["fixture"] else None
        got = _view_kind(a.view(case["actor"], r, store))
        if got != case["expect"]:
            bad.append(f"{case['id']}: {got}, expected {case['expect']}")
    # property A
    for actor, scope in am.ACTORS.items():
        missing = a.view(actor, None, store)
        for fid, r in results.items():
            groups = am.ASSETS[r["asset"]]["groups"]
            v = a.view(actor, r, store)
            visible = am._covers(scope.get("findings.view"), groups)
            if not visible and v != missing:
                bad.append(f"A {actor} {fid}: hidden {v!r} != missing {missing!r}")
            if visible and r["evidence"]:
                payload = am._covers(scope.get("evidence.view"), groups)
                if (_view_kind(v) == "payload") != payload:
                    bad.append(f"A {actor} {fid}: payload shown={not payload}")
    return bad


def check_determinism(weaken: dict) -> list[str]:
    bad: list[str] = []
    for fx in rf.FIXTURES:
        a = am.Assessor(**weaken)
        ref = run(fx, a)
        if run(fx, a) != ref:
            bad.append(f"D {fx['id']}: second evaluation differs")
        for perm in itertools.permutations(fx["evidence"]):
            if run(dict(fx, evidence=list(perm)), a) != ref:
                bad.append(f"D {fx['id']}: evidence order changes the result")
                break
    return bad


TIMELINE = (
    am.ev("r1", rf.T0 - 7200, payload=rf.NONE),
    am.ev("r1", rf.T0 - 3600, payload=rf.REJECT),
    am.ev("r2", rf.T0 - 1800, "servfail"),
    am.ev("r2", rf.T0 + 1800, payload=rf.REJECT),
    am.ev("r1", rf.T0 + 3600, "nxdomain"),
)
AS_OF = tuple(rf.T0 + d for d in (-7200, -3600, -1, 0, 1800, 3600, 3600 + am.MAX_AGE + 1))


def check_history(weaken: dict) -> tuple[list[str], int]:
    bad: list[str] = []
    a = am.Assessor(**weaken)
    n = 0
    for k in range(len(TIMELINE) + 1):
        for subset in itertools.combinations(TIMELINE, k):
            for t in AS_OF:
                n += 1
                full = a.evaluate("dmarc.policy", "1.0.0", "A1", list(subset), t)
                known = [e for e in subset if e.get("observed_at") <= t]
                then = a.evaluate("dmarc.policy", "1.0.0", "A1", known, t)
                if full != then:
                    bad.append(f"R as_of {t - rf.T0:+}: later evidence changed a past result")
    return bad, n


def evaluate(weaken: dict, golden: dict) -> tuple[list[str], dict]:
    f, seen = check_fixtures(weaken, golden)
    h, n = check_history(weaken)
    failures = f + check_findings(weaken) + check_access(weaken) + check_determinism(weaken) + h
    return failures, {"states": seen, "history": n}


def matrix() -> str:
    lines = [
        "<!-- SPDX-License-Identifier: AGPL-3.0-only -->",
        "# WP-013 replay matrix (generated)",
        "",
        "Generated by `check_replay.py --markdown` from `replay_fixtures.py`; expectations are",
        "hand-written, result ids are compared exactly with `golden.json`. Synthetic data only.",
        "",
        "| ID | Requirements | Fixture | Check (version), asset, as_of | Evidence | Expected |",
        "|---|---|---|---|---|---|",
    ]
    for fx in rf.FIXTURES:
        evs = "; ".join(
            f"{e.get('perspective')} {e.get('status')} t{e.get('observed_at') - rf.T0:+}"
            if isinstance(e.get("observed_at"), int)
            else f"{e.get('perspective')} malformed"
            for e in fx["evidence"]
        )
        pol = f", policy {fx['policy']}" if fx["policy"] else ""
        lines.append(
            f"| {fx['id']} | {', '.join(fx['req'])} | {fx['desc']} | {fx['check']} "
            f"({fx['version']}), {fx['asset']}, T0{pol} | {evs or '(none)'} | "
            f"{' / '.join(str(x) for x in fx['expect'])} |"
        )
    lines += ["", "| ID | Requirements | Finding sequence | Expected |", "|---|---|---|---|"]
    for s in rf.FINDING_SEQUENCES:
        lines.append(
            f"| {s['id']} | {', '.join(s['req'])} | {s['desc']} ({', '.join(s['states'])}) | "
            f"{s['expect']} |"
        )
    lines += ["", "| ID | Requirements | Access | Expected |", "|---|---|---|---|"]
    for c in rf.ACCESS:
        lines.append(
            f"| {c['id']} | {', '.join(c['req'])} | {c['desc']} ({c['actor']}, "
            f"{c['fixture'] or 'missing id'}) | {c['expect']} |"
        )
    lines += ["", "## Traceability", "", "| Requirement | Fixtures and cases |", "|---|---|"]
    allc = rf.FIXTURES + rf.FINDING_SEQUENCES + rf.ACCESS
    for req in REQUIRED:
        ids = [x["id"] for x in allc if req in x["req"]]
        lines.append(f"| {req} | {len(ids)}: {', '.join(ids)} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if argv[1:] == ["--markdown"]:
        sys.stdout.write(matrix())
        return 0
    if argv[1:] == ["--dump"]:
        sys.stdout.write(json.dumps(dump({}), sort_keys=True, indent=1) + "\n")
        return 0
    if argv[1:] == ["--record"]:
        GOLDEN.write_text(json.dumps(dump({}), sort_keys=True, indent=1) + "\n", encoding="utf-8")
        print(f"recorded {GOLDEN.name}")
        return 0
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    failures, stats = evaluate({}, golden)
    nf = sum(f.startswith("RF-") for f in failures)
    print(f"fixtures: {len(rf.FIXTURES) - nf}/{len(rf.FIXTURES)} as expected, result ids equal")
    print(f"golden.json and an independent SHA-256 re-derivation ({len(golden)} fixtures)")
    print(f"finding sequences: {len(rf.FINDING_SEQUENCES)}, access cases: {len(rf.ACCESS)}")
    missing = set(am.STATES) - stats["states"]
    print(
        f"states produced: {len(stats['states'])}/8{' missing ' + str(missing) if missing else ''}"
    )
    print(
        f"properties: determinism over every evidence permutation, {stats['history']} "
        f"historical replays, finding sequences up to length 3, access for {len(am.ACTORS)} "
        f"actors: {len(failures)} failures in total"
    )
    for f in failures[:20]:
        print("FAIL", f)
    ok = not failures and not missing
    for req in REQUIRED:
        n = sum(req in x["req"] for x in rf.FIXTURES + rf.FINDING_SEQUENCES + rf.ACCESS)
        print(f"trace {req}: {n}")
        ok = ok and n > 0
    caught = 0
    for flag, what in MUTATIONS:
        found, _ = evaluate({flag: True}, golden)
        print(
            f"{'PASS' if found else 'FAIL'} counterexample {flag} ({what}): {len(found)} detections"
        )
        caught += bool(found)
    print(f"counterexamples: {caught}/{len(MUTATIONS)} detected")
    ok = ok and caught == len(MUTATIONS)
    outs = set()
    for seed in ("0", "1"):
        out = subprocess.run(  # noqa: S603  (this script, fixed arguments)
            [sys.executable, "-I", "-B", str(Path(__file__)), "--dump"],
            env=dict(os.environ, PYTHONHASHSEED=seed),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        outs.add(out)
    same = len(outs) == 1 and json.loads(outs.pop()) == golden
    committed = HERE / "replay-matrix.md"
    current = committed.exists() and committed.read_text(encoding="utf-8") == matrix()
    print(f"determinism: result ids identical under hash seeds 0 and 1 and equal golden: {same}")
    print(f"committed replay-matrix.md current: {current}")
    ok = ok and same and current
    print(f"WP-013 replay check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
