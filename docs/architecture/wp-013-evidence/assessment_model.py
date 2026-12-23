# SPDX-License-Identifier: AGPL-3.0-only
"""WP-013 reference model: versioned assessment results and evidence (CORE-001, CORE-010,
NFR-017, NFR-020). Offline design aid for COORD-20261223-PO-009, standard library only.

Not product code: no schema, API, dependency, DNS query, network or real data. Assets are the
synthetic WP-011 identities A1..A5 under reserved example names; evidence is hand-written.

Rules (numbered as in WP-013-assessment-evidence-design.md section 4):
- C1 contract: every result is a record of contract "aegis.assessment.v1" with check id, check
  version, asset id, perspective, state (one of the eight CORE-001 states), reason code,
  confidence, the evaluation time "as_of" (an input, never the wall clock), the digests of the
  evidence used, and an id that is the SHA-256 of its canonical JSON.
- C2 evidence: records of contract "aegis.evidence.dns.v1" with kind, query name, perspective,
  observation time, source, status and payload; digest = SHA-256 of canonical JSON. Another
  evidence contract version is "unsupported", a record failing the schema "malformed"; neither
  is ever read as a DNS answer.
- C3 selection: per perspective the latest evidence observed at or before as_of (ties broken by
  digest); evidence observed after as_of is ignored, so a past evaluation replays exactly.
- C4 state rules per check (section 4.2); missing, stale, unsupported and malformed evidence give
  UNKNOWN with a reason; an execution failure (SERVFAIL, timeout) gives ERROR; never PASS or FAIL.
- C5 perspectives: one result per perspective plus an aggregate. ERROR perspectives are set aside
  when another perspective answered; differing remaining states give UNKNOWN
  "perspective-conflict". Confidence: high (two or more agreeing perspectives), medium (one),
  low (conflict or a perspective set aside).
- C6 findings: FAIL and WARNING open or keep a finding; only PASS resolves it; ERROR, UNKNOWN,
  SKIPPED, NOT_APPLICABLE and INFO never resolve or open one.
- C7 access and redaction: a result is readable with findings.view over its asset; a hidden and a
  missing result answer alike (not-found); evidence payloads need evidence.view, otherwise only
  kind, perspective, time and digest are shown.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

CONTRACT = "aegis.assessment.v1"
EVIDENCE_CONTRACT = "aegis.evidence.dns.v1"
STATES = ("PASS", "FAIL", "WARNING", "INFO", "UNKNOWN", "ERROR", "NOT_APPLICABLE", "SKIPPED")
CONFIDENCE = ("high", "medium", "low", "none")
OBS_STATUS = ("ok", "nxdomain", "nodata", "servfail", "timeout")
EXEC_FAILURES = ("servfail", "timeout")
MAX_AGE = 86_400  # seconds an observation stays current (decision A-2)
ORG = "org"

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
# check id -> (version, evidence kind, query prefix, passive?)
CHECKS = {
    "dmarc.policy": ("1.0.0", "txt", "_dmarc.", True),
    "dmarc.reporting": ("1.0.0", "txt", "_dmarc.", True),
    "mx.present": ("1.0.0", "mx", "", True),
    "smtp.starttls": ("1.0.0", "probe", "", False),  # active: needs assessment authorisation
}


class ContractError(Exception):
    """A request the contract cannot express (unknown check, check version, contract)."""


def canonical(value: object) -> bytes:
    """Canonical JSON: sorted keys, no insignificant whitespace, UTF-8, sets as sorted lists."""

    def norm(v: object) -> object:
        if isinstance(v, dict):
            return {str(k): norm(x) for k, x in v.items()}
        if isinstance(v, (set, frozenset)):
            return sorted(norm(x) for x in v)  # type: ignore[type-var]
        if isinstance(v, (list, tuple)):
            return [norm(x) for x in v]
        return v

    return json.dumps(
        norm(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def digest(value: object) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


@dataclass(frozen=True)
class Evidence:
    raw: dict  # exactly as received; the digest is over this record

    @property
    def id(self) -> str:
        return digest(self.raw)

    def get(self, key: str, default: object = None) -> object:
        return self.raw.get(key, default)


def validate_evidence(e: Evidence) -> str | None:
    """None if usable, else the UNKNOWN reason: evidence-unsupported or evidence-malformed."""
    r = e.raw
    if not isinstance(r, dict):
        return "evidence-malformed"
    if r.get("contract") != EVIDENCE_CONTRACT:
        return "evidence-unsupported"
    keys = {
        "contract",
        "kind",
        "query",
        "perspective",
        "observed_at",
        "source",
        "status",
        "payload",
    }
    if set(r) != keys:
        return "evidence-malformed"
    if not all(isinstance(r[k], str) for k in ("kind", "query", "perspective", "source")):
        return "evidence-malformed"
    if not isinstance(r["observed_at"], int) or isinstance(r["observed_at"], bool):
        return "evidence-malformed"
    if r["status"] not in OBS_STATUS or not isinstance(r["payload"], list):
        return "evidence-malformed"
    if not all(isinstance(x, str) and len(x) <= 4096 for x in r["payload"]):
        return "evidence-malformed"
    return None


@dataclass
class Policy:
    disabled: frozenset[str] = frozenset()
    kill_switch: bool = False


@dataclass
class Finding:
    asset: str
    check: str
    status: str = "open"  # open, resolved
    opened_by: str = ""
    last_result: str = ""
    history: list[str] = field(default_factory=list)


class Assessor:
    """Weakening flags exist only for the counterexample (mutation) check."""

    def __init__(self, **weaken: bool) -> None:
        self.w = weaken

    # ---- C3 selection ---------------------------------------------------------------------
    def _select(self, evidence: list[Evidence], kind: str, query: str, as_of: int) -> dict:
        """-> {perspective: Evidence or (reason, Evidence)} for this query."""
        per: dict[str, list[Evidence]] = {}
        bad: dict[str, str] = {}
        for e in evidence:
            reason = validate_evidence(e)
            if self.w.get("accept_unsupported") and reason == "evidence-unsupported":
                reason = None
            p = e.get("perspective") if isinstance(e.get("perspective"), str) else "?"
            if reason is not None:
                if isinstance(e.raw, dict) and e.get("query") == query:
                    bad.setdefault(str(p), reason)
                continue
            if e.get("kind") != kind or e.get("query") != query:
                continue
            if e.get("observed_at") > as_of and not self.w.get("future_evidence"):  # type: ignore[operator]
                continue
            per.setdefault(str(p), []).append(e)
        out: dict = {}
        for p in sorted(set(per) | set(bad)):
            cands = per.get(p, [])
            if not cands:
                out[p] = (bad[p], None)
                continue
            if self.w.get("order_dependent"):
                out[p] = cands[0]
            else:
                out[p] = max(cands, key=lambda e: (e.get("observed_at"), e.id))
        return out

    # ---- C4 state rules -------------------------------------------------------------------
    def _rule(self, check: str, e: Evidence) -> tuple[str, str]:
        status, payload = e.get("status"), e.get("payload")
        if status in EXEC_FAILURES:
            return "ERROR", "execution-failed"
        if check in ("dmarc.policy", "dmarc.reporting"):
            records = [r for r in payload if r.lower().startswith("v=dmarc1")]  # type: ignore[union-attr]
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
    ) -> list[dict]:
        """-> per-perspective results (sorted) followed by the aggregate result."""
        if check not in CHECKS:
            raise ContractError(f"unknown-check:{check}")
        cversion, kind, prefix, passive = CHECKS[check]
        if version != cversion:
            raise ContractError(f"unsupported-check-version:{check}:{version}")
        policy = policy or Policy()
        a = ASSETS[asset]
        query = prefix + a["name"]

        def rec(perspective: str, state: str, reason: str, conf: str, used: list[str]) -> dict:
            body = {
                "contract": CONTRACT,
                "check": check,
                "check_version": cversion,
                "asset": asset,
                "perspective": perspective,
                "state": state,
                "reason": reason,
                "confidence": conf,
                "as_of": as_of,
                "evidence": sorted(used),
            }
            if self.w.get("wallclock_in_digest"):
                body["evaluated_at"] = _clock()
            if self.w.get("order_in_digest"):  # input order instead of sorted digests
                body["evidence"] = [e.id for e in evidence if e.id in set(used)]
            return {**body, "id": digest(body)}

        # SKIPPED and NOT_APPLICABLE come before any evidence is read
        if check in policy.disabled:
            return [rec("aggregate", "SKIPPED", "check-disabled", "none", [])]
        if not passive and (policy.kill_switch or not a["authorised"]):
            reason = "kill-switch" if policy.kill_switch else "not-authorised"
            return [rec("aggregate", "SKIPPED", reason, "none", [])]
        if check == "mx.present" and "non-mail/parked" in a["classes"]:
            return [rec("aggregate", "NOT_APPLICABLE", "non-mail-confirmed", "none", [])]
        if not passive:
            raise ContractError(f"active-check-not-modelled:{check}")

        chosen = self._select(evidence, kind, query, as_of)
        per: list[dict] = []
        for p, e in chosen.items():
            if isinstance(e, tuple):
                per.append(rec(p, "UNKNOWN", e[0], "none", []))
                continue
            age = as_of - e.get("observed_at")  # type: ignore[operator]
            if age > MAX_AGE and not self.w.get("stale_as_current"):
                per.append(rec(p, "UNKNOWN", "evidence-stale", "none", [e.id]))
                continue
            state, reason = self._rule(check, e)
            per.append(rec(p, state, reason, "medium", [e.id]))
        used = sorted({d for r in per for d in r["evidence"]})
        if not per:
            state = "FAIL" if self.w.get("missing_as_fail") else "UNKNOWN"
            return [rec("aggregate", state, "evidence-missing", "none", [])]
        answered = [r for r in per if r["state"] != "ERROR"]
        if not answered:
            return [*per, rec("aggregate", "ERROR", "execution-failed", "none", used)]
        states = {(r["state"], r["reason"]) for r in answered}
        if self.w.get("merge_perspectives") and any(r["state"] == "PASS" for r in answered):
            states = {next((r["state"], r["reason"]) for r in answered if r["state"] == "PASS")}
        if len(states) > 1:
            agg = rec("aggregate", "UNKNOWN", "perspective-conflict", "low", used)
        else:
            state, reason = states.pop()
            conf = "high" if len(answered) >= 2 else "medium"
            if len(answered) < len(per) or state == "UNKNOWN":
                conf = "low" if state != "UNKNOWN" else "none"
            agg = rec("aggregate", state, reason, conf, used)
        return [*per, agg]

    # ---- C6 findings ----------------------------------------------------------------------
    def apply(self, findings: dict[tuple[str, str], Finding], result: dict) -> None:
        key = (result["asset"], result["check"])
        f = findings.get(key)
        state = result["state"]
        if state in ("FAIL", "WARNING"):
            if f is None or f.status == "resolved":
                findings[key] = f = Finding(key[0], key[1], "open", result["id"])
            f.last_result = result["id"]
            f.history.append(state)
            return
        resolves = state == "PASS"
        resolves = resolves or (self.w.get("resolve_on_error") and state == "ERROR")
        resolves = resolves or (self.w.get("resolve_on_unknown") and state == "UNKNOWN")
        if f is not None:
            f.history.append(state)
            if resolves:
                f.status = "resolved"
                f.last_result = result["id"]

    # ---- C7 access and redaction -----------------------------------------------------------
    def view(self, actor: str, result: dict | None, store: dict[str, Evidence]) -> dict | str:
        """A result as the actor may see it; hidden and missing results answer alike."""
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
            e = store[d]
            item = {k: e.get(k) for k in ("kind", "perspective", "observed_at")} | {"digest": d}
            if full:
                item["payload"] = e.get("payload")
            shown.append(item)
        return {k: v for k, v in result.items() if k != "evidence"} | {"evidence": shown}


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
    """A synthetic evidence record (fixtures only)."""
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
    return Evidence(raw)
