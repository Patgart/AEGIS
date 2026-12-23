# SPDX-License-Identifier: AGPL-3.0-only
"""WP-013 replay fixtures (PO-009). Synthetic only: WP-011 ids A1..A4, reserved example names,
hand-written DNS evidence. Each fixture states its requirements, inputs and the expected state,
reason and confidence written by hand; the result ids (SHA-256 of the canonical record) are
recorded in golden.json and compared exactly by check_replay.py.
"""

from __future__ import annotations

import assessment_model as am
from assessment_model import Evidence, Policy, ev

C1, C10, N17, N20 = "CORE-001", "CORE-010", "NFR-017", "NFR-020"
T0 = 1_798_000_000  # synthetic epoch seconds (2026-12-23 region); never the wall clock
DAY = am.MAX_AGE

REJECT = ["v=DMARC1; p=reject; rua=mailto:dmarc@a.example"]
NONE = ["v=DMARC1; p=none"]
MX = ["10 mx.a.example."]


def mx(p: str, t: int, payload: list | None = None, status: str = "ok", name: str = "c.example"):
    return ev(p, t, status, MX if payload is None else payload, query=name, kind="mx")


def bad(**raw: object) -> Evidence:
    base = ev("r1", T0 - 60, payload=REJECT).raw
    return Evidence({**base, **raw})


# each: id, req, desc, check, version, asset, evidence, as_of, policy,
#       expect (state, reason, confidence) of the aggregate
FIXTURES: list[dict] = [
    # ---- the eight states (CORE-001) ----------------------------------------------------
    dict(
        id="RF-01",
        req=(C1, C10, N20),
        desc="two agreeing perspectives, p=reject: PASS, high",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT), ev("r2", T0 - 30, payload=REJECT)],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-02",
        req=(C1,),
        desc="p=none: WARNING, one perspective: medium",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=NONE)],
        expect=("WARNING", "policy-none", "medium"),
    ),
    dict(
        id="RF-03",
        req=(C1,),
        desc="NXDOMAIN at _dmarc: FAIL dmarc-missing",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "nxdomain")],
        expect=("FAIL", "dmarc-missing", "medium"),
    ),
    dict(
        id="RF-04",
        req=(C1,),
        desc="two DMARC records: FAIL dmarc-multiple",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT + NONE)],
        expect=("FAIL", "dmarc-multiple", "medium"),
    ),
    dict(
        id="RF-05",
        req=(C1,),
        desc="unknown policy value: FAIL dmarc-invalid",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=["v=DMARC1; p=maybe"])],
        expect=("FAIL", "dmarc-invalid", "medium"),
    ),
    dict(
        id="RF-06",
        req=(C1,),
        desc="reporting check, rua present: INFO",
        check="dmarc.reporting",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT)],
        expect=("INFO", "rua-configured", "medium"),
    ),
    dict(
        id="RF-07",
        req=(C1,),
        desc="reporting check, rua absent: INFO (not a failure)",
        check="dmarc.reporting",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=NONE)],
        expect=("INFO", "rua-absent", "medium"),
    ),
    dict(
        id="RF-08",
        req=(C1, C10),
        desc="no evidence at all: UNKNOWN evidence-missing, never FAIL",
        check="dmarc.policy",
        asset="A1",
        evidence=[],
        expect=("UNKNOWN", "evidence-missing", "none"),
    ),
    dict(
        id="RF-09",
        req=(C1, C10),
        desc="evidence one second older than MAX_AGE: UNKNOWN stale",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - DAY - 1, payload=REJECT)],
        expect=("UNKNOWN", "evidence-stale", "none"),
    ),
    dict(
        id="RF-10",
        req=(C10,),
        desc="evidence exactly MAX_AGE old is still current",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - DAY, payload=REJECT)],
        expect=("PASS", "policy-reject", "medium"),
    ),
    dict(
        id="RF-11",
        req=(C1, C10, N17),
        desc="unsupported evidence contract version: UNKNOWN",
        check="dmarc.policy",
        asset="A1",
        evidence=[bad(contract="aegis.evidence.dns.v2")],
        expect=("UNKNOWN", "evidence-unsupported", "none"),
    ),
    dict(
        id="RF-12",
        req=(C1, C10, N17),
        desc="malformed evidence (time as text): UNKNOWN, not read",
        check="dmarc.policy",
        asset="A1",
        evidence=[bad(observed_at="yesterday")],
        expect=("UNKNOWN", "evidence-malformed", "none"),
    ),
    dict(
        id="RF-13",
        req=(C1,),
        desc="SERVFAIL from the only perspective: ERROR",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "servfail")],
        expect=("ERROR", "execution-failed", "none"),
    ),
    dict(
        id="RF-14",
        req=(C1, C10),
        desc="timeout in one perspective, PASS in the other: PASS, low",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "timeout"), ev("r2", T0 - 60, payload=REJECT)],
        expect=("PASS", "policy-reject", "low"),
    ),
    dict(
        id="RF-15",
        req=(C1, C10),
        desc="perspectives disagree (reject vs none): UNKNOWN conflict",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT), ev("r2", T0 - 60, payload=NONE)],
        expect=("UNKNOWN", "perspective-conflict", "low"),
    ),
    dict(
        id="RF-16",
        req=(C1,),
        desc="MX check on a confirmed non-mail/parked asset: NOT_APPLICABLE",
        check="mx.present",
        asset="A3",
        evidence=[mx("r1", T0 - 60, name="parked.example")],
        expect=("NOT_APPLICABLE", "non-mail-confirmed", "none"),
    ),
    dict(
        id="RF-17",
        req=(C1,),
        desc="check disabled by policy: SKIPPED before evidence is read",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT)],
        policy=Policy(disabled=frozenset({"dmarc.policy"})),
        expect=("SKIPPED", "check-disabled", "none"),
    ),
    dict(
        id="RF-18",
        req=(C1,),
        desc="active check on an asset without assessment authorisation",
        check="smtp.starttls",
        asset="A4",
        evidence=[],
        expect=("SKIPPED", "not-authorised", "none"),
    ),
    dict(
        id="RF-19",
        req=(C1,),
        desc="active check while the kill switch is on (authorised asset)",
        check="smtp.starttls",
        asset="A1",
        evidence=[],
        policy=Policy(kill_switch=True),
        expect=("SKIPPED", "kill-switch", "none"),
    ),
    # ---- selection, history and versions (CORE-010, NFR-017, NFR-020) ---------------------
    dict(
        id="RF-20",
        req=(C10, N20),
        desc="evidence observed after as_of is ignored (replay)",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=NONE), ev("r1", T0 + 60, payload=REJECT)],
        expect=("WARNING", "policy-none", "medium"),
    ),
    dict(
        id="RF-21",
        req=(C10, N20),
        desc="latest observation per perspective wins",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 600, payload=NONE), ev("r1", T0 - 60, payload=REJECT)],
        expect=("PASS", "policy-reject", "medium"),
    ),
    dict(
        id="RF-22",
        req=(C1,),
        desc="MX present on a mail asset: PASS",
        check="mx.present",
        asset="A4",
        evidence=[mx("r1", T0 - 60)],
        expect=("PASS", "mx-present", "medium"),
    ),
    dict(
        id="RF-23",
        req=(N17,),
        desc="unknown check version: refused by the contract",
        check="dmarc.policy",
        version="2.0.0",
        asset="A1",
        evidence=[],
        expect=("contract-error", "unsupported-check-version:dmarc.policy:2.0.0", None),
    ),
    dict(
        id="RF-24",
        req=(C10,),
        desc="stale in one perspective, current in another: conflict",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - DAY - 1, payload=REJECT), ev("r2", T0 - 60, payload=REJECT)],
        expect=("UNKNOWN", "perspective-conflict", "low"),
    ),
    dict(
        id="RF-25",
        req=(C10,),
        desc="malformed record beside a valid one in another perspective",
        check="dmarc.policy",
        asset="A1",
        evidence=[bad(perspective="r2", payload="v=DMARC1"), ev("r1", T0 - 60, payload=REJECT)],
        expect=("UNKNOWN", "perspective-conflict", "low"),
    ),
]
for _f in FIXTURES:
    _f.setdefault("version", am.CHECKS[_f["check"]][0])
    _f.setdefault("as_of", T0)
    _f.setdefault("policy", None)

# finding sequences (C6): results applied in order -> expected finding status at the end
FINDING_SEQUENCES = [
    dict(
        id="FS-01",
        req=(C1,),
        desc="FAIL then ERROR, UNKNOWN, SKIPPED, NOT_APPLICABLE, INFO: stays open",
        states=("RF-03", "RF-13", "RF-08", "RF-17", "RF-16", "RF-06"),
        expect="open",
    ),
    dict(
        id="FS-02",
        req=(C1,),
        desc="FAIL then PASS: resolved",
        states=("RF-03", "RF-01"),
        expect="resolved",
    ),
    dict(
        id="FS-03",
        req=(C1,),
        desc="WARNING then stale UNKNOWN: stays open",
        states=("RF-02", "RF-09"),
        expect="open",
    ),
    dict(
        id="FS-04",
        req=(C1,),
        desc="PASS, ERROR without a prior finding: no finding",
        states=("RF-01", "RF-13"),
        expect=None,
    ),
    dict(
        id="FS-05",
        req=(C1,),
        desc="resolved then FAIL again: reopened as a new finding",
        states=("RF-03", "RF-01", "RF-04"),
        expect="open",
    ),
]

# access (C7): actor, fixture whose aggregate result is viewed (or None for a missing id)
ACCESS = [
    dict(
        id="AC-01",
        req=(C10,),
        desc="organisation admin: result with evidence payloads",
        actor="admin",
        fixture="RF-01",
        expect="payload",
    ),
    dict(
        id="AC-02",
        req=(C10,),
        desc="group viewer without evidence.view: redacted evidence",
        actor="view_a",
        fixture="RF-01",
        expect="redacted",
    ),
    dict(
        id="AC-03",
        req=(C10,),
        desc="other group's manager: not-found",
        actor="mgr_b",
        fixture="RF-01",
        expect="not-found",
    ),
    dict(
        id="AC-04",
        req=(C10,),
        desc="missing result id: the same not-found",
        actor="mgr_b",
        fixture=None,
        expect="not-found",
    ),
    dict(
        id="AC-05",
        req=(C10,),
        desc="actor without findings.view: not-found",
        actor="nobody",
        fixture="RF-01",
        expect="not-found",
    ),
]
