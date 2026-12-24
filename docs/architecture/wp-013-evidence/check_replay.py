# SPDX-License-Identifier: AGPL-3.0-only
"""WP-013 replay check (PO-009; revision 2 PO-013). Offline, deterministic, standard library.

1. Fixtures: every replay fixture gives its hand-written aggregate state, reason and confidence;
   every result id equals the recorded golden value exactly (golden.json) and equals an
   independent SHA-256 re-derivation of the record; all eight CORE-001 states occur.
2. Finding sequences, replay cases and access cases give their hand-written outcome.
3. Properties:
   D  determinism: every permutation of each fixture's evidence, and a second evaluation, give
      byte-identical results; the dump is identical under two string hash seeds that really
      take effect (F-085).
   R  historical reproducibility: for every subset of a timeline of evidence and every as_of,
      evaluating with all evidence equals evaluating with only the evidence observed by as_of.
   I  isolation (F-083): adding any unreadable, later, unrelated or non-required record to any
      fixture changes no result.
   F  findings: for every sequence of up to three aggregates (repeats, reversed times, partial
      coverage included), the ledger equals an independent oracle: duplicates and results not
      later than the current one change nothing; FAIL/WARNING open; only a fully covered PASS
      resolves.
   P  replay: every aggregate replays to the identical record from its frozen references.
   C  canonical form: values outside the subset are refused, never coerced.
   A  access: for every actor and result, a hidden result answers like a missing one; evidence
      payloads appear exactly when evidence.view covers the asset; a redacted view shows no
      digest or input reference.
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
    ("first_invalid_reason", "F-083: the first invalid record's reason, by input order (DEV-082)"),
    ("invalid_any_query", "F-083: invalid records of other names are not isolated (DEV-082)"),
    ("favourable_partial", "F-084: PASS with incomplete coverage counts as PASS (DEV-082)"),
    ("historical_applies", "F-084: an older result changes the current state (DEV-082)"),
    ("unversioned_freshness", "A-2: freshness ignores the check version"),
    ("unfrozen_inputs", "A-8: results do not name their frozen inputs (DEV-082)"),
    ("live_context", "A-8: replay reads the current asset and policy"),
    ("redacted_digest", "A-7: the redacted view shows evidence digests (DEV-082)"),
    ("missing_evidence_crash", "A-7: evidence no longer retained breaks the view"),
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
    ("result_id_in_summary", "A-7b: the redacted view shows the result id (DEV-085)"),
    ("handle_from_digest", "A-7b: the handle is derived from the result id"),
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


def _results(weaken: dict | None = None) -> dict[str, dict]:
    a = am.Assessor(**(weaken or {}))
    out = {}
    for fx in rf.FIXTURES:
        res = run(fx, a)
        if not isinstance(res, tuple):
            out[fx["id"]] = res[-1]
    return out


def _at(fx_id: str, offset: int, a: am.Assessor) -> dict:
    fx = next(f for f in rf.FIXTURES if f["id"] == fx_id)
    return run(dict(fx, as_of=rf.T0 + offset), a)[-1]  # type: ignore[index]


def _oracle(seq: list[dict]) -> tuple[str | None, int]:
    """Independent of Assessor.apply: DEC-064 A-4/A-6 written out directly."""
    applied: set[str] = set()
    current = None
    findings: list[str] = []
    for r in seq:
        if r["id"] in applied:
            continue
        applied.add(r["id"])
        if current is not None and r["as_of"] <= current:
            continue
        current = r["as_of"]
        if r["state"] in ("FAIL", "WARNING"):
            if not findings or findings[-1] == "resolved":
                findings.append("open")
        elif r["state"] == "PASS" and r["covered"] == r["required"] and findings:
            findings[-1] = "resolved"
    return (findings[-1] if findings else None), len(findings)


def check_findings(weaken: dict) -> tuple[list[str], int]:
    bad: list[str] = []
    a = am.Assessor(**weaken)
    for seq in rf.FINDING_SEQUENCES:
        ledger = am.Ledger()
        for fx_id, offset in seq["steps"]:
            a.apply(ledger, _at(fx_id, offset, a))
        t = ledger.tracks.get(("A1", "dmarc.policy"))
        f = ledger.finding("A1", "dmarc.policy")
        got = (f.status if f else None, len(t.findings) if t else 0, bool(f and f.unverified))
        if got != seq["expect"]:
            bad.append(f"{seq['id']}: finding {got}, expected {seq['expect']}")
    # property F: one representative per (state, reason, coverage) at two evaluation times,
    # every sequence of up to three (repeats give duplicates, the times give reversals)
    reps: dict[tuple, str] = {}
    for fid, r in _results().items():
        if r["check"] == "dmarc.policy" and r["asset"] == "A1":
            reps.setdefault((r["state"], r["reason"], r["covered"] == r["required"]), fid)
    pool = [_at(fid, off, a) for fid in sorted(reps.values()) for off in (0, 60)]
    n = 0
    for k in range(1, 4):
        for seq in itertools.product(pool, repeat=k):
            n += 1
            ledger = am.Ledger()
            for r in seq:
                a.apply(ledger, r)
                a.apply(ledger, dict(r, perspective="r1"))  # never applies
            t = ledger.tracks.get(("A1", "dmarc.policy"))
            f = ledger.finding("A1", "dmarc.policy")
            got = (f.status if f else None, len(t.findings) if t else 0)
            want = _oracle(list(seq))
            if got != want:
                states = [(r["state"], r["as_of"] - rf.T0) for r in seq]
                bad.append(f"F {states}: ledger {got}, oracle {want}")
    return bad, n


def check_replays(weaken: dict) -> list[str]:
    bad: list[str] = []
    store = {e.id: e for fx in rf.FIXTURES for e in fx["evidence"]}
    for case in rf.REPLAYS:
        saved = {k: dict(v) for k, v in am.ASSETS.items()}
        try:
            a = am.Assessor(**weaken)
            fx = next(f for f in rf.FIXTURES if f["id"] == case["fixture"])
            res = run(fx, a)
            r = res[-1] if case["change"] != "perspective" else res[0]  # type: ignore[index]
            local = dict(store)
            if case["change"] == "reclassify_A3":
                am.ASSETS["A3"]["classes"] = {"sending"}
            elif case["change"] == "later_evidence":
                later = am.ev("r1", rf.T0 + 600, "nxdomain")
                local[later.id] = later
            elif case["change"] == "drop_evidence":
                del local[r["evidence"][0]]  # type: ignore[index]
            try:
                again = a.replay(r, local)  # type: ignore[arg-type]
                outcome = "identical" if again == r else "different"
            except am.ContractError:
                outcome = "contract-error"
            fresh = run(dict(fx, policy=None), am.Assessor(**weaken))
            idx = 0 if case["change"] == "perspective" else -1
            differs = not isinstance(fresh, tuple) and fresh[idx] != r
            got = (outcome, differs)
            if got != case["expect"]:
                bad.append(f"{case['id']}: {got}, expected {case['expect']}")
        finally:
            for k, v in saved.items():
                am.ASSETS[k] = v
    # property P: every aggregate replays to itself from its frozen references
    a = am.Assessor(**weaken)
    for fx in rf.FIXTURES:
        res = run(fx, a)
        if isinstance(res, tuple):
            continue
        try:
            if a.replay(res[-1], store) != res[-1]:
                bad.append(f"P {fx['id']}: replay differs")
        except am.ContractError as exc:
            bad.append(f"P {fx['id']}: replay refused {exc}")
    return bad


NOISE = (
    am.Evidence(None),
    am.Evidence(b"{"),
    am.Evidence(b'{"query":"_dmarc.a.example","perspective":"r1","observed_at":1.0}'),
    am.ev("r1", rf.T0 + 1, payload=rf.NONE),  # later than as_of
    am.ev("r2", rf.T0 - 5, "nxdomain", query="_dmarc.b.example"),  # another name
    am.ev("r3", rf.T0 - 5, "nxdomain"),  # a perspective the policy does not require
    rf.bad("r1", rf.T0 + 1, payload="x"),  # malformed and later
    rf.bad("r2", rf.T0 - 5, query="_dmarc.c.example", payload="x"),  # malformed, another name
)


def check_isolation(weaken: dict) -> list[str]:
    bad: list[str] = []
    a = am.Assessor(**weaken)
    for fx in rf.FIXTURES:
        ref = run(fx, a)
        for k, noise in enumerate(NOISE):
            if run(dict(fx, evidence=[*fx["evidence"], noise]), a) != ref:
                bad.append(f"I {fx['id']}: noise record {k} changed the result")
    return bad


CANONICAL_REFUSED = (1.5, {1, 2}, (1, 2), {1: "x"}, 2**53, float("nan"), "\ud800", [[[]]] * 1)


def check_canonical() -> list[str]:
    bad: list[str] = []
    for v in CANONICAL_REFUSED[:-1]:
        try:
            am.canonical({"v": v})
            bad.append(f"C {v!r}: accepted")
        except am.ContractError:
            pass
    deep: object = "x"
    for _ in range(17):
        deep = [deep]
    try:
        am.canonical(deep)
        bad.append("C depth 17: accepted")
    except am.ContractError:
        pass
    if (
        am.canonical({"b": [1, True, None], "a": "\u00e9"})
        != '{"a":"\u00e9","b":[1,true,null]}'.encode()
    ):
        bad.append("C: canonical form differs from the expected bytes")
    return bad


def _view_kind(v: object) -> str:
    if isinstance(v, str):
        return v
    shown = v["evidence"]  # type: ignore[index]
    if shown and all(e.get("status") == "unavailable" for e in shown):
        return "unavailable"
    valid = [e for e in shown if e.get("status") != "invalid"]
    return "payload" if valid and all("payload" in e for e in valid) else "redacted"


def _confirmable(view: dict, guess: list[str]) -> bool:
    """A viewer without evidence.view rebuilds the record from guessable inputs (default policy,
    the public asset context, one evidence record with a guessed payload) and compares the id."""
    if "id" not in view:
        return False  # A-7b: only an opaque handle to compare against
    e = am.ev("r1", rf.T0 - 60, payload=guess)
    body = {k: v for k, v in view.items() if k not in ("evidence", "id", "handle")}
    body["evidence"] = [e.id]
    body["inputs"] = {
        "policy": am.digest(am.Policy().frozen()),
        "asset_context": am.digest(am.asset_context(view["asset"])),
        "evidence": [e.id],
    }
    return am.digest(body) == view["id"]


def _digest_parts(r: dict) -> list[str]:
    """Every canonical digest a result carries (its id, evidence and frozen inputs), as hex."""
    found = [r["id"], *r["evidence"]]
    for v in (r.get("inputs") or {}).values():
        found += v if isinstance(v, list) else [v]
    return [d.split(":")[1] for d in found if isinstance(d, str) and d.startswith("sha256:")]


def _derived_ids(view: dict, r: dict, a: am.Assessor) -> str:
    """A-7b restricted-view check: no digest (or any 8-hex-character piece of one) in the view;
    the handle is stable in this installation, depends on nothing in the result (a fresh
    installation issues the same first handle for any result) and is not a global identifier
    (another installation's history gives the same result another handle)."""
    text = repr(view)
    for h in _digest_parts(r):
        if any(h[i : i + 8] in text for i in range(0, len(h) - 7, 4)):
            return "derived id in view"
    if a.handle(r["id"]) != view["handle"]:
        return "handle not stable"
    other_id = "sha256:" + "0" * 64
    first_here, first_other = am.Assessor(**a.w), am.Assessor(**a.w)
    if first_here.handle(r["id"]) != first_other.handle(other_id):
        return "handle depends on the result"
    later = am.Assessor(**a.w)
    later.handle(other_id)
    if later.handle(r["id"]) == first_here.handle(r["id"]):
        return "handle shared across installations"
    return ""


def check_access(weaken: dict) -> list[str]:
    bad: list[str] = []
    a = am.Assessor(**weaken)
    results = _results()
    store = {e.id: e for fx in rf.FIXTURES for e in fx["evidence"]}
    for case in rf.ACCESS:
        saved = {k: dict(v) for k, v in am.ASSETS.items()}
        try:
            r = results.get(case["fixture"]) if case["fixture"] else None
            local = dict(store)
            if case.get("move"):
                am.ASSETS[case["move"][0]]["groups"] = case["move"][1]
            if case.get("drop"):
                for d in r["evidence"]:  # type: ignore[index]
                    local.pop(d, None)
            try:
                v = a.view(case["actor"], r, local)
                got = _view_kind(v)
                if case["expect"] in ("confirmable", "not-confirmable") and isinstance(v, dict):
                    got = "confirmable" if _confirmable(v, rf.REJECT) else "not-confirmable"
                if case["expect"] == "no-derived-ids" and isinstance(v, dict):
                    got = _derived_ids(v, r, a) or "no-derived-ids"
            except Exception as exc:  # a crash is a failed case
                got = f"crash {type(exc).__name__}"
            if got != case["expect"]:
                bad.append(f"{case['id']}: {got}, expected {case['expect']}")
        finally:
            for k, val in saved.items():
                am.ASSETS[k] = val
    # property A
    for actor, scope in am.ACTORS.items():
        missing = a.view(actor, None, store)
        for fid, r in results.items():
            groups = am.ASSETS[r["asset"]]["groups"]
            v = a.view(actor, r, store)
            visible = am._covers(scope.get("findings.view"), groups)
            if not visible and v != missing:
                bad.append(f"A {actor} {fid}: hidden {v!r} != missing {missing!r}")
            readable = visible and any(e.get("status") != "invalid" for e in v["evidence"])
            if readable:
                payload = am._covers(scope.get("evidence.view"), groups)
                if (_view_kind(v) == "payload") != payload:
                    bad.append(f"A {actor} {fid}: payload shown={not payload}")
                if not payload and ("inputs" in v or any("digest" in e for e in v["evidence"])):
                    bad.append(f"A {actor} {fid}: redacted view shows a digest")
                if not payload and ("id" in v or _derived_ids(v, r, a)):
                    bad.append(f"A {actor} {fid}: redacted view carries a payload-derived id")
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
                known = [e for e in subset if e.record()["observed_at"] <= t]  # type: ignore[index]
                then = a.evaluate("dmarc.policy", "1.0.0", "A1", known, t)
                if full != then:
                    bad.append(f"R as_of {t - rf.T0:+}: later evidence changed a past result")
    return bad, n


def evaluate(weaken: dict, golden: dict) -> tuple[list[str], dict]:
    f, seen = check_fixtures(weaken, golden)
    h, n = check_history(weaken)
    fs, nf = check_findings(weaken)
    failures = (
        f
        + fs
        + check_replays(weaken)
        + check_isolation(weaken)
        + check_access(weaken)
        + check_determinism(weaken)
        + check_canonical()
        + h
    )
    return failures, {"states": seen, "history": n, "sequences": nf}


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
        evs = "; ".join(_describe(e) for e in fx["evidence"])
        pol = f", policy {fx['policy'].frozen()}" if fx["policy"] else ""
        lines.append(
            f"| {fx['id']} | {', '.join(fx['req'])} | {fx['desc']} | {fx['check']} "
            f"({fx['version']}), {fx['asset']}, T0{pol} | {evs or '(none)'} | "
            f"{' / '.join(str(x) for x in fx['expect'])} |"
        )
    lines += ["", "| ID | Requirements | Finding sequence | Expected |", "|---|---|---|---|"]
    for s in rf.FINDING_SEQUENCES:
        lines.append(
            f"| {s['id']} | {', '.join(s['req'])} | {s['desc']} "
            f"({', '.join(f'{i} at T0{o:+}' for i, o in s['steps'])}) | {s['expect']} |"
        )
    lines += ["", "| ID | Requirements | Replay | Expected |", "|---|---|---|---|"]
    for r in rf.REPLAYS:
        lines.append(
            f"| {r['id']} | {', '.join(r['req'])} | {r['desc']} ({r['fixture']}) | {r['expect']} |"
        )
    lines += ["", "| ID | Requirements | Access | Expected |", "|---|---|---|---|"]
    for c in rf.ACCESS:
        lines.append(
            f"| {c['id']} | {', '.join(c['req'])} | {c['desc']} ({c['actor']}, "
            f"{c['fixture'] or 'missing id'}) | {c['expect']} |"
        )
    lines += ["", "## Traceability", "", "| Requirement | Fixtures and cases |", "|---|---|"]
    allc = rf.FIXTURES + rf.FINDING_SEQUENCES + rf.REPLAYS + rf.ACCESS
    for req in REQUIRED:
        ids = [x["id"] for x in allc if req in x["req"]]
        lines.append(f"| {req} | {len(ids)}: {', '.join(ids)} |")
    return "\n".join(lines) + "\n"


def _describe(e: am.Evidence) -> str:
    r = e.record()
    if r is None:
        return "unreadable"
    reason = am.validate_evidence(e)
    t = r["observed_at"] - rf.T0
    status = r.get("status") if reason is None else reason
    where = "" if r["query"] == "_dmarc.a.example" else f" {r['query']}"
    return f"{r['perspective']} {status} t{t:+}{where}"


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
    print(
        f"finding sequences: {len(rf.FINDING_SEQUENCES)}, replay cases: {len(rf.REPLAYS)}, "
        f"access cases: {len(rf.ACCESS)}"
    )
    missing = set(am.STATES) - stats["states"]
    print(
        f"states produced: {len(stats['states'])}/8{' missing ' + str(missing) if missing else ''}"
    )
    print(
        f"properties: determinism over every evidence permutation, {stats['history']} "
        f"historical evaluations, isolation of {len(NOISE)} noise records per fixture, "
        f"{stats['sequences']} finding sequences against an oracle, replay of every aggregate, "
        f"canonical refusals, access for {len(am.ACTORS)} actors: {len(failures)} failures"
    )
    for f in failures[:20]:
        print("FAIL", f)
    ok = not failures and not missing
    for req in REQUIRED:
        n = sum(
            req in x["req"] for x in rf.FIXTURES + rf.FINDING_SEQUENCES + rf.REPLAYS + rf.ACCESS
        )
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
    seeded, seen = seed_control()
    print(f"seed control effective: {seeded} ({seen})")
    outs = {run_seeded(seed, "--dump") for seed in ("0", "1")}
    same = seeded and len(outs) == 1 and json.loads(outs.pop()) == golden
    committed = HERE / "replay-matrix.md"
    current = committed.exists() and committed.read_text(encoding="utf-8") == matrix()
    print(f"determinism: result ids identical under hash seeds 0 and 1 and equal golden: {same}")
    print(f"committed replay-matrix.md current: {current}")
    ok = ok and same and current
    print(f"WP-013 replay check: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    # F-085: output is UTF-8 whatever the console or locale default (cp1252 on Windows)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.exit(main(sys.argv))
