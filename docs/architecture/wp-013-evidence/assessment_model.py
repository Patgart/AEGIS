# SPDX-License-Identifier: AGPL-3.0-only
"""WP-013 reference model: versioned assessment results and evidence (CORE-001, CORE-010,
NFR-017, NFR-020). Offline design aid for COORD-20261223-PO-009 (DEV-082), revision 2 for
COORD-20261223-PO-013 (DEV-085: F-083, F-084, DEC-064 A-1 to A-8). Standard library only.

Not product code: no schema, API, dependency, DNS query, network or real data. Assets are the
synthetic WP-011 identities A1..A4 under reserved example names; evidence is hand-written.

Rules (numbered as in WP-013-assessment-evidence-design.md section 4):
- C0 canonical form (A-5): sorted keys, compact separators, UTF-8, SHA-256, over a strictly
  validated bounded subset: objects with string keys, arrays, strings, integers within
  +/-(2^53 - 1), booleans and null, depth <= 16. Floats, sets, tuples, non-string keys and any
  other type are refused (ContractError); nothing is coerced.
- C1 contract: every result is a record of contract "aegis.assessment.v2" with check id and
  version, asset id, perspective, state (one of the eight CORE-001 states), reason, confidence,
  the evaluation time "as_of" (an input, never the wall clock), the digests of the evidence it
  used, and its frozen inputs; the id is the SHA-256 of its canonical form. Results are never
  changed after creation.
- C2 evidence: received bytes; the digest is the SHA-256 of those bytes. A record is
  *attributable* when it decodes as strict JSON (UTF-8, no floats, no duplicate keys, at most
  16 KiB) to an object whose query and perspective are strings and whose observed_at is an
  integer. Only attributable records of this check's query and kind, from a required
  perspective, observed at or before as_of, are inputs (F-083: later, unrelated and unreadable
  records are isolated). An input with another contract version is "evidence-unsupported";
  one failing the schema, or not in canonical form, is "evidence-malformed".
- C3 selection: per required perspective, the records with the latest observed_at. If any of
  them is invalid the perspective is UNKNOWN with the most severe reason (malformed before
  unsupported), whatever the order (F-083). Valid records that disagree are UNKNOWN
  "observation-conflict".
- C4 state rules per check version (section 4.2); freshness (max_age) belongs to the check
  version (A-2), 24 h is only the model default. Missing, stale, unsupported and malformed
  evidence give UNKNOWN; an execution failure (SERVFAIL, timeout) gives ERROR; never PASS/FAIL.
- C5 aggregate (A-1, A-3, A-4): one result per required perspective plus one aggregate, whose
  perspective name "aggregate" is reserved. Required perspectives come from the policy and are
  recorded with the covered ones, separately from confidence. Usable states (PASS, FAIL,
  WARNING, INFO) that differ give UNKNOWN "perspective-conflict", low. An adverse or
  informational state is preserved; PASS needs every required perspective, otherwise UNKNOWN
  "coverage-incomplete". No usable state: ERROR when any perspective failed to execute, else
  UNKNOWN with the most severe reason.
- C6 findings (A-4, A-6): only aggregates apply. A result whose as_of is not later than the
  last applied one for the asset and check (historical) or whose id was applied before
  (duplicate) changes nothing and is only noted. FAIL and WARNING open or keep a finding; only
  a current, fully covered aggregate PASS resolves it; a later FAIL opens a new finding and the
  resolved one is kept. An open finding without a usable result for UNVERIFIED_AFTER is
  flagged unverified, still open.
- C7 access and redaction (A-7): a result is readable with findings.view over its asset, checked
  at every view; a hidden and a missing result answer alike (not-found). Evidence payloads need
  evidence.view, otherwise a summary shows kind, perspective and time only (no digest, which
  would let a viewer confirm a guessed payload). Evidence no longer retained is shown as
  "unavailable". DEC-065 A-7b (DEV-087): a viewer without evidence.view gets an opaque,
  installation-local handle instead of the result id; the handle is issued in order of first
  view and derived from nothing in the result, so it confirms no guessed payload. Canonical
  digests appear only in replay and in views of actors with evidence.view (who also get the
  handle, for links).
- C8 replay (A-8): a result is replayed from its frozen input references (policy, asset context,
  evidence, check version, as_of); an unknown reference or contract is refused.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

CONTRACT = "aegis.assessment.v2"
EVIDENCE_CONTRACT = "aegis.evidence.dns.v1"
STATES = ("PASS", "FAIL", "WARNING", "INFO", "UNKNOWN", "ERROR", "NOT_APPLICABLE", "SKIPPED")
USABLE = ("PASS", "FAIL", "WARNING", "INFO")
CONFIDENCE = ("high", "medium", "low", "none")
OBS_STATUS = ("ok", "nxdomain", "nodata", "servfail", "timeout")
EXEC_FAILURES = ("servfail", "timeout")
DAY = 86_400
MAX_AGE = DAY  # model default only (A-2): each check version carries its own
UNVERIFIED_AFTER = 7 * DAY
MAX_EVIDENCE_BYTES = 16_384
MAX_INT = 2**53 - 1
AGGREGATE = "aggregate"  # reserved perspective name (A-1)
ORG = "org"
# UNKNOWN reasons, most severe first (C3, C5): fixed, so the input order never matters
UNKNOWN_ORDER = (
    "evidence-malformed",
    "evidence-unsupported",
    "observation-conflict",
    "evidence-stale",
    "evidence-missing",
)

# synthetic WP-011 identities (A-label names under reserved domains)
ASSETS: dict[str, dict] = {
    "A1": {"name": "a.example", "groups": {"GA"}, "classes": {"sending"}, "authorised": True},
    "A2": {"name": "b.example", "groups": {"GB"}, "classes": {"sending"}, "authorised": False},
    "A3": {
        "name": "parked.example",
        "groups": {"GA"},
        "classes": {"non-mail/parked"},
        "authorised": False,
    },
    "A4": {"name": "c.example", "groups": {"GA"}, "classes": set(), "authorised": False},
}
ACTORS: dict[str, dict[str, object]] = {
    "admin": {"findings.view": ORG, "evidence.view": ORG},
    "mgr_a": {"findings.view": {"GA"}, "evidence.view": {"GA"}},
    "view_a": {"findings.view": {"GA"}},  # results without evidence payloads
    "mgr_b": {"findings.view": {"GB"}, "evidence.view": {"GB"}},
    "nobody": {},
}
# (check id, version) -> evidence kind, query prefix, passive?, max_age (A-2: versioned)
CHECKS: dict[tuple[str, str], tuple[str, str, bool, int]] = {
    ("dmarc.policy", "1.0.0"): ("txt", "_dmarc.", True, DAY),
    ("dmarc.policy", "1.1.0"): ("txt", "_dmarc.", True, 3_600),  # same rule, 1 h freshness
    ("dmarc.reporting", "1.0.0"): ("txt", "_dmarc.", True, DAY),
    ("mx.present", "1.0.0"): ("mx", "", True, DAY),
    ("smtp.starttls", "1.0.0"): ("probe", "", False, DAY),  # active: needs authorisation
}


class ContractError(Exception):
    """A request the contract cannot express: unknown check or version, a value outside the
    canonical subset, an unknown input reference."""


def canonical(value: object) -> bytes:
    """C0: canonical JSON of a strictly validated subset; refuses instead of coercing."""

    def check(v: object, depth: int) -> None:
        if depth > 16:
            raise ContractError("non-canonical:depth")
        if v is None or isinstance(v, (bool, str)):
            return
        if isinstance(v, int):
            if abs(v) > MAX_INT:
                raise ContractError("non-canonical:integer-range")
            return
        if isinstance(v, list):
            for x in v:
                check(x, depth + 1)
            return
        if isinstance(v, dict):
            for k, x in v.items():
                if not isinstance(k, str):
                    raise ContractError("non-canonical:key")
                check(x, depth + 1)
            return
        raise ContractError(f"non-canonical:{type(v).__name__}")

    check(value, 0)
    try:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:  # a lone surrogate
        raise ContractError("non-canonical:string") from exc


def digest(value: object) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def _no_float(text: str) -> object:
    raise ValueError(f"float or constant {text!r}")


def _pairs(items: list[tuple[str, object]]) -> dict:
    keys = [k for k, _v in items]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate key")
    return dict(items)


def strict_json(data: object) -> object:
    """-> the decoded value, or raises ValueError: bytes only, bounded, strict UTF-8, no floats
    or NaN, no duplicate keys."""
    if not isinstance(data, bytes) or len(data) > MAX_EVIDENCE_BYTES:
        raise ValueError("not bounded bytes")
    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_pairs,
            parse_float=_no_float,
            parse_constant=_no_float,
        )
    except (UnicodeDecodeError, RecursionError) as exc:
        raise ValueError(str(exc)) from exc


@dataclass(frozen=True)
class Evidence:
    data: object  # the received bytes; anything else is unreadable, never an error (F-083)

    @property
    def id(self) -> str:
        raw = self.data if isinstance(self.data, bytes) else b""
        return "sha256:" + hashlib.sha256(raw).hexdigest()

    def record(self) -> dict | None:
        """The decoded record when it is attributable (C2), else None. Never raises."""
        try:
            v = strict_json(self.data)
        except ValueError:
            return None
        if not isinstance(v, dict):
            return None
        t = v.get("observed_at")
        if not (isinstance(v.get("query"), str) and isinstance(v.get("perspective"), str)):
            return None
        if not isinstance(t, int) or isinstance(t, bool):
            return None
        return v


def validate_evidence(e: Evidence, accept_unsupported: bool = False) -> str | None:
    """None if usable, else the UNKNOWN reason. Only called for attributable records; reads a
    field only after checking that the record is an object (F-083)."""
    r = e.record()
    if r is None:
        return "evidence-malformed"
    if r.get("contract") != EVIDENCE_CONTRACT and not accept_unsupported:
        return "evidence-unsupported"
    keys = {"contract", "kind", "query", "perspective", "observed_at", "source", "status"}
    if set(r) != keys | {"payload"}:
        return "evidence-malformed"
    if not all(isinstance(r[k], str) for k in ("kind", "source")):
        return "evidence-malformed"
    if r["status"] not in OBS_STATUS or not isinstance(r["payload"], list):
        return "evidence-malformed"
    if len(r["payload"]) > 64 or not all(
        isinstance(x, str) and len(x) <= 4096 for x in r["payload"]
    ):
        return "evidence-malformed"
    if r["perspective"] == AGGREGATE:
        return "evidence-malformed"
    try:
        if canonical(r) != e.data:  # no implicit coercion: only the canonical encoding is read
            return "evidence-malformed"
    except ContractError:  # an integer or depth outside the canonical subset
        return "evidence-malformed"
    return None


@dataclass(frozen=True)
class Policy:
    disabled: frozenset[str] = frozenset()
    kill_switch: bool = False
    perspectives: tuple[str, ...] = ("r1", "r2")  # required perspectives (A-1)

    def frozen(self) -> dict:
        return {
            "disabled": sorted(self.disabled),
            "kill_switch": self.kill_switch,
            "perspectives": sorted(self.perspectives),
        }


def asset_context(asset: str) -> dict:
    """The part of the asset an evaluation reads, frozen into the result (A-8)."""
    a = ASSETS[asset]
    return {
        "asset": asset,
        "name": a["name"],
        "classes": sorted(a["classes"]),
        "authorised": a["authorised"],
    }


@dataclass
class Finding:
    asset: str
    check: str
    status: str = "open"  # open, resolved
    opened_by: str = ""
    last_result: str = ""
    unverified: bool = False
    history: list[str] = field(default_factory=list)


@dataclass
class Track:
    """Per asset and check: the current aggregate and every finding, resolved ones kept."""

    current_as_of: int | None = None
    current_result: str = ""
    last_usable_as_of: int | None = None
    findings: list[Finding] = field(default_factory=list)
    applied: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)


class Ledger:
    def __init__(self) -> None:
        self.tracks: dict[tuple[str, str], Track] = {}

    def finding(self, asset: str, check: str) -> Finding | None:
        t = self.tracks.get((asset, check))
        return t.findings[-1] if t and t.findings else None


class Assessor:
    """Weakening flags exist only for the counterexample (mutation) check."""

    def __init__(self, **weaken: bool) -> None:
        self.w = weaken
        self.inputs: dict[str, object] = {}  # frozen policies and asset contexts by digest
        self.handles: dict[str, str] = {}  # A-7b: result id -> opaque handle (this installation)

    def handle(self, rid: str) -> str:
        """A-7b: an opaque handle, issued in order of first use, independent of the payload."""
        if rid not in self.handles:
            if self.w.get("handle_from_digest"):  # a derived id, kept as a counterexample
                self.handles[rid] = "res-" + rid.split(":")[1][:12]
            else:
                self.handles[rid] = f"res-{len(self.handles) + 1:06d}"
        return self.handles[rid]

    # ---- C2/C3 selection ------------------------------------------------------------------
    def _select(
        self, evidence: list[Evidence], kind: str, query: str, as_of: int, required: tuple
    ) -> tuple[dict, list[str]]:
        """-> ({perspective: ("ok", [Evidence]) or (reason, [Evidence])}, considered digests)."""
        latest: dict[str, list[tuple[Evidence, str | None]]] = {}
        considered: list[str] = []
        for e in evidence:
            if not isinstance(e, Evidence):
                raise ContractError("evidence-reference")
            r = e.record()
            if r is None:
                continue  # unreadable: cannot belong to this query or time (F-083)
            unrelated = r["query"] != query or r["perspective"] not in required
            if unrelated and not self.w.get("invalid_any_query"):
                continue
            if r["observed_at"] > as_of and not self.w.get("future_evidence"):
                continue
            reason = validate_evidence(e, bool(self.w.get("accept_unsupported")))
            if isinstance(r.get("kind"), str) and r["kind"] != kind:
                continue  # another kind of observation of the same name
            considered.append(e.id)
            p = r["perspective"]
            cur = latest.get(p)
            t = r["observed_at"]
            if self.w.get("order_dependent"):
                latest.setdefault(p, [(e, reason)])
                continue
            if cur is None or t > cur[0][0].record()["observed_at"]:  # type: ignore[index]
                latest[p] = [(e, reason)]
            elif t == cur[0][0].record()["observed_at"]:  # type: ignore[index]
                cur.append((e, reason))
        out: dict = {}
        for p, items in latest.items():
            items = sorted(items, key=lambda x: x[0].id)
            reasons = [r for _e, r in items if r is not None]
            if reasons:
                if self.w.get("first_invalid_reason"):  # DEV-082 behaviour: input order
                    reason = next(r for e, r in latest[p] if r is not None)
                else:
                    reason = min(reasons, key=UNKNOWN_ORDER.index)
                out[p] = (reason, [e for e, r in items if r is not None])
            else:
                out[p] = ("ok", [e for e, _r in items])
        return out, sorted(set(considered))

    # ---- C4 state rules -------------------------------------------------------------------
    def _rule(self, check: str, r: dict) -> tuple[str, str]:
        status, payload = r["status"], r["payload"]
        if status in EXEC_FAILURES:
            return "ERROR", "execution-failed"
        if check in ("dmarc.policy", "dmarc.reporting"):
            records = [x for x in payload if x.lower().startswith("v=dmarc1")]
            if status in ("nxdomain", "nodata") or not records:
                return (
                    ("FAIL", "dmarc-missing") if check == "dmarc.policy" else ("INFO", "no-record")
                )
            if len(records) > 1:
                return (
                    ("FAIL", "dmarc-multiple") if check == "dmarc.policy" else ("INFO", "no-record")
                )
            tags = dict(t.strip().split("=", 1) for t in records[0].split(";") if "=" in t)
            tags = {k.strip().lower(): v.strip().lower() for k, v in tags.items()}
            if check == "dmarc.reporting":
                return "INFO", "rua-configured" if "rua" in tags else "rua-absent"
            p = tags.get("p")
            if p in ("reject", "quarantine"):
                return "PASS", f"policy-{p}"
            if p == "none":
                return "WARNING", "policy-none"
            return "FAIL", "dmarc-invalid"
        if check == "mx.present":
            if status in ("nxdomain", "nodata") or not payload:
                return "FAIL", "mx-missing"
            return "PASS", "mx-present"
        raise ContractError(check)

    # ---- evaluation -----------------------------------------------------------------------
    def evaluate(
        self,
        check: str,
        version: str,
        asset: str,
        evidence: list[Evidence],
        as_of: int,
        policy: Policy | None = None,
        context: dict | None = None,
    ) -> list[dict]:
        """-> per-perspective results (sorted) followed by the aggregate result."""
        if (check, version) not in CHECKS:
            known = any(c == check for c, _v in CHECKS)
            raise ContractError(
                f"unsupported-check-version:{check}:{version}"
                if known
                else f"unknown-check:{check}"
            )
        kind, prefix, passive, max_age = CHECKS[(check, version)]
        if self.w.get("unversioned_freshness"):
            max_age = MAX_AGE
        if not isinstance(as_of, int) or isinstance(as_of, bool) or abs(as_of) > MAX_INT:
            raise ContractError("as_of")
        policy = policy or Policy()
        required = tuple(sorted(set(policy.perspectives)))
        if not required or AGGREGATE in required:
            raise ContractError("perspectives")  # A-1: the aggregate identity is reserved
        ctx = context if context is not None else asset_context(asset)
        pol = policy.frozen()
        refs = {"policy": digest(pol), "asset_context": digest(ctx)}
        self.inputs[refs["policy"]] = policy
        self.inputs[refs["asset_context"]] = ctx
        query = prefix + ctx["name"]
        if self.w.get("unfrozen_inputs"):  # DEV-082 behaviour: the record names no inputs
            refs = {}

        def rec(
            perspective: str,
            state: str,
            reason: str,
            conf: str,
            used: list[str],
            extra: dict | None = None,
        ) -> dict:
            body = {
                "contract": CONTRACT,
                "check": check,
                "check_version": version,
                "asset": asset,
                "perspective": perspective,
                "state": state,
                "reason": reason,
                "confidence": conf,
                "as_of": as_of,
                "evidence": sorted(used),
                **(extra or {}),
            }
            if self.w.get("wallclock_in_digest"):
                body["evaluated_at"] = _clock()
            if self.w.get("order_in_digest"):  # input order instead of sorted digests
                body["evidence"] = [e.id for e in evidence if e.id in set(used)]
            return {**body, "id": digest(body)}

        def agg(state: str, reason: str, conf: str, used: list[str], covered=(), considered=()):
            return rec(
                AGGREGATE,
                state,
                reason,
                conf,
                used,
                {
                    "required": list(required),
                    "covered": sorted(covered),
                    "inputs": {**refs, "evidence": list(considered)},
                },
            )

        # SKIPPED and NOT_APPLICABLE come before any evidence is read
        if check in policy.disabled:
            return [agg("SKIPPED", "check-disabled", "none", [])]
        if not passive and (policy.kill_switch or not ctx["authorised"]):
            reason = "kill-switch" if policy.kill_switch else "not-authorised"
            return [agg("SKIPPED", reason, "none", [])]
        if check == "mx.present" and "non-mail/parked" in ctx["classes"]:
            return [agg("NOT_APPLICABLE", "non-mail-confirmed", "none", [])]
        if not passive:
            raise ContractError(f"active-check-not-modelled:{check}")

        chosen, considered = self._select(evidence, kind, query, as_of, required)
        per: list[dict] = []
        for p in required:
            if p not in chosen:
                per.append(rec(p, "UNKNOWN", "evidence-missing", "none", []))
                continue
            reason, items = chosen[p]
            ids = [e.id for e in items]
            if reason != "ok":
                per.append(rec(p, "UNKNOWN", reason, "none", ids))
                continue
            t = items[0].record()["observed_at"]  # type: ignore[index]
            if as_of - t > max_age and not self.w.get("stale_as_current"):
                per.append(rec(p, "UNKNOWN", "evidence-stale", "none", ids))
                continue
            outcomes = {self._rule(check, e.record()) for e in items}  # type: ignore[arg-type]
            if len(outcomes) > 1:
                per.append(rec(p, "UNKNOWN", "observation-conflict", "none", ids))
                continue
            state, why = outcomes.pop()
            per.append(rec(p, state, why, "medium", ids))
        used = sorted({d for r in per for d in r["evidence"]})
        usable = [r for r in per if r["state"] in USABLE]
        failed = [r for r in per if r["state"] == "ERROR"]
        other = [r for r in per if r["state"] == "UNKNOWN" and r["reason"] != "evidence-missing"]
        covered = [r["perspective"] for r in usable]
        if not usable:
            if self.w.get("missing_as_fail") and not failed and not other:
                return [*per, agg("FAIL", "evidence-missing", "none", used, (), considered)]
            if failed:
                return [*per, agg("ERROR", "execution-failed", "none", used, (), considered)]
            reason = min((r["reason"] for r in per), key=UNKNOWN_ORDER.index)
            return [*per, agg("UNKNOWN", reason, "none", used, (), considered)]
        states = {(r["state"], r["reason"]) for r in usable}
        if self.w.get("merge_perspectives") and any(r["state"] == "PASS" for r in usable):
            states = {next((r["state"], r["reason"]) for r in usable if r["state"] == "PASS")}
        if len(states) > 1:
            return [*per, agg("UNKNOWN", "perspective-conflict", "low", used, covered, considered)]
        state, reason = states.pop()
        complete = len(usable) == len(required)
        if complete:
            conf = "high" if len(required) >= 2 else "medium"
        else:
            conf = "low" if failed or other else "medium"
        if state == "PASS" and not complete and not self.w.get("favourable_partial"):
            return [*per, agg("UNKNOWN", "coverage-incomplete", "low", used, covered, considered)]
        return [*per, agg(state, reason, conf, used, covered, considered)]

    # ---- C8 replay -------------------------------------------------------------------------
    def replay(self, result: dict, store: dict[str, Evidence]) -> dict:
        """Re-evaluates an aggregate from its frozen input references only."""
        if result.get("contract") != CONTRACT or result.get("perspective") != AGGREGATE:
            raise ContractError("unsupported-replay")
        refs = result.get("inputs") or {}
        try:
            policy = self.inputs[refs["policy"]]
            ctx = self.inputs[refs["asset_context"]]
            evidence = [store[d] for d in refs["evidence"]]
        except KeyError as exc:
            raise ContractError(f"unknown-input-reference:{exc.args[0]}") from exc
        if self.w.get("live_context"):  # mutation: the current asset and default policy
            policy, ctx = Policy(), None
        res = self.evaluate(
            result["check"],
            result["check_version"],
            result["asset"],
            evidence,
            result["as_of"],
            policy,  # type: ignore[arg-type]
            ctx,  # type: ignore[arg-type]
        )
        return res[-1]

    # ---- C6 findings ----------------------------------------------------------------------
    def apply(self, ledger: Ledger, result: dict) -> str:
        """-> what happened: ignored-perspective, duplicate, historical, opened, kept,
        resolved, unchanged or flagged-unverified."""
        if result.get("perspective") != AGGREGATE:
            return "ignored-perspective"
        key = (result["asset"], result["check"])
        t = ledger.tracks.setdefault(key, Track())
        rid, as_of, state = result["id"], result["as_of"], result["state"]
        # a duplicate carries the same as_of, so the historical rule below would also hold it;
        # this branch only names it
        if rid in t.applied:
            t.notes.append(f"duplicate:{state}")
            return "duplicate"
        if (
            t.current_as_of is not None
            and as_of <= t.current_as_of
            and not self.w.get("historical_applies")
        ):
            t.applied.add(rid)
            t.notes.append(f"historical:{state}")
            return "historical"
        t.applied.add(rid)
        t.current_as_of, t.current_result = as_of, rid
        f = t.findings[-1] if t.findings else None
        if state in USABLE:
            t.last_usable_as_of = as_of
        if f is not None:
            f.history.append(state)
        if state in ("FAIL", "WARNING"):
            if f is None or f.status == "resolved":
                t.findings.append(Finding(key[0], key[1], "open", rid, rid, history=[state]))
                return "opened"
            f.last_result, f.unverified = rid, False
            return "kept"
        complete = set(result.get("covered", ())) == set(result.get("required", ()))
        resolves = state == "PASS" and (complete or self.w.get("favourable_partial"))
        resolves = resolves or (self.w.get("resolve_on_error") and state == "ERROR")
        resolves = resolves or (self.w.get("resolve_on_unknown") and state == "UNKNOWN")
        if f is not None and f.status == "open":
            if resolves:
                f.status, f.last_result, f.unverified = "resolved", rid, False
                return "resolved"
            since = t.last_usable_as_of if t.last_usable_as_of is not None else as_of
            if state in ("UNKNOWN", "ERROR") and as_of - since > UNVERIFIED_AFTER:
                f.unverified = True
                return "flagged-unverified"
        return "unchanged"

    # ---- C7 access and redaction -----------------------------------------------------------
    def view(self, actor: str, result: dict | None, store: dict[str, Evidence]) -> dict | str:
        """A result as the actor may see it now; hidden and missing results answer alike."""
        if result is None:
            return "not-found"
        groups = ASSETS[result["asset"]]["groups"]
        scope = ACTORS[actor].get("findings.view")
        if not _covers(scope, groups):
            return "permission-denied" if self.w.get("hidden_leak") and scope else "not-found"
        ev_scope = ACTORS[actor].get("evidence.view")
        full = _covers(ev_scope, groups) or self.w.get("redaction_leak")
        shown = []
        for d in result["evidence"]:
            e = store.get(d)
            r = e.record() if e is not None else None
            if r is None and not self.w.get("missing_evidence_crash"):
                shown.append({"status": "unavailable"} | ({"digest": d} if full else {}))
                continue
            item = {k: r[k] for k in ("perspective", "observed_at")}  # type: ignore[index]
            if validate_evidence(e) is not None:  # type: ignore[arg-type]
                item["status"] = "invalid"  # nothing else of an invalid record is shown
                if full:
                    item["digest"] = d
                shown.append(item)
                continue
            item["kind"] = r["kind"]  # type: ignore[index]
            if full:
                item |= {"digest": d, "payload": r["payload"]}  # type: ignore[index]
            elif self.w.get("redacted_digest"):
                item["digest"] = d
            shown.append(item)
        body = {k: v for k, v in result.items() if k not in ("evidence", "inputs", "id")}
        body["handle"] = self.handle(result["id"])
        if full or self.w.get("result_id_in_summary"):
            body["id"] = result["id"]
        if full:
            body["inputs"] = result.get("inputs")
        return body | {"evidence": shown}


def _covers(scope: object, groups: set[str]) -> bool:
    return scope == ORG or (isinstance(scope, set) and bool(scope & groups))


_TICK = [0]


def _clock() -> int:
    """Stands for the wall clock in the mutation wallclock_in_digest only."""
    _TICK[0] += 1
    return _TICK[0]


def ev(
    perspective: str,
    observed_at: int,
    status: str = "ok",
    payload: list | None = None,
    query: str = "_dmarc.a.example",
    kind: str = "txt",
    **over: object,
) -> Evidence:
    """A synthetic evidence record in canonical form (fixtures only)."""
    raw = {
        "contract": EVIDENCE_CONTRACT,
        "kind": kind,
        "query": query,
        "perspective": perspective,
        "observed_at": observed_at,
        "source": f"resolver:{perspective}",
        "status": status,
        "payload": payload if payload is not None else [],
    }
    raw.update(over)
    return Evidence(canonical(raw))
