# SPDX-License-Identifier: AGPL-3.0-only
"""WP-013 replay fixtures (PO-009; revision 2 PO-013, DEC-064). Synthetic only: WP-011 ids
A1..A4, reserved example names, hand-written DNS evidence. Each fixture states its
requirements, inputs and the expected state, reason and confidence written by hand; the result
ids (SHA-256 of the canonical record) are recorded in golden.json and compared exactly by
check_replay.py. Required perspectives default to r1 and r2 (Policy).
"""

from __future__ import annotations

import json

import assessment_model as am
from assessment_model import Evidence, Policy, ev

C1, C10, N17, N20 = "CORE-001", "CORE-010", "NFR-017", "NFR-020"
T0 = 1_798_000_000  # synthetic epoch seconds (2026-12-23 region); never the wall clock
DAY = am.DAY

REJECT = ["v=DMARC1; p=reject; rua=mailto:dmarc@a.example"]
NONE = ["v=DMARC1; p=none"]
MX = ["10 mx.a.example."]


def mx(p: str, t: int, payload: list | None = None, status: str = "ok", name: str = "c.example"):
    return ev(p, t, status, MX if payload is None else payload, query=name, kind="mx")


def bad(perspective: str = "r1", at: int = T0 - 60, **raw: object) -> Evidence:
    """A record in canonical form whose fields are overridden (still attributable)."""
    base = json.loads(ev(perspective, at, payload=REJECT).data)
    return Evidence(am.canonical({**base, **raw}))


def text(perspective: str, at: int, payload: str = '["v=DMARC1; p=reject"]') -> bytes:
    """Hand-written record bytes, for encodings canonical() refuses to produce."""
    return (
        '{"contract":"aegis.evidence.dns.v1","kind":"txt","observed_at":' + str(at) + ","
        '"payload":' + payload + ',"perspective":"' + perspective + '",'
        '"query":"_dmarc.a.example","source":"resolver:' + perspective + '","status":"ok"}'
    ).encode()


def both(payload: list = REJECT, at: int = T0 - 60) -> list[Evidence]:
    return [ev("r1", at, payload=payload), ev("r2", at, payload=payload)]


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
        desc="evidence exactly max_age old is still current (both perspectives)",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - DAY, payload=REJECT), ev("r2", T0 - DAY, payload=REJECT)],
        expect=("PASS", "policy-reject", "high"),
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
        desc="malformed evidence (source not a string): UNKNOWN, not read",
        check="dmarc.policy",
        asset="A1",
        evidence=[bad(source=7)],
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
        desc=(
            "timeout in one perspective, PASS in the other: partial success is not PASS "
            "(F-084, A-4)"
        ),
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "timeout"), ev("r2", T0 - 60, payload=REJECT)],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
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
        evidence=[
            ev("r1", T0 - 600, payload=NONE),
            ev("r1", T0 - 60, payload=REJECT),
            ev("r2", T0 - 60, payload=REJECT),
        ],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-22",
        req=(C1,),
        desc="MX present on a mail asset: PASS",
        check="mx.present",
        asset="A4",
        evidence=[mx("r1", T0 - 60), mx("r2", T0 - 60)],
        expect=("PASS", "mx-present", "high"),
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
        desc="stale in one perspective, current PASS in the other: coverage incomplete",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - DAY - 1, payload=REJECT), ev("r2", T0 - 60, payload=REJECT)],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-25",
        req=(C10,),
        desc="malformed record beside a valid PASS in another perspective",
        check="dmarc.policy",
        asset="A1",
        evidence=[bad("r2", payload="v=DMARC1"), ev("r1", T0 - 60, payload=REJECT)],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    # ---- F-083 (PO-013): safe validation, invalid ties, isolation ----------------------
    dict(
        id="RF-26",
        req=(C10, N17),
        desc="PO-013: r2 unsupported and malformed at the same time, r1 PASS (any order)",
        check="dmarc.policy",
        asset="A1",
        evidence=[
            bad("r2", T0 - 10, contract="aegis.evidence.dns.v2"),
            bad("r2", T0 - 10, payload="v=DMARC1"),
            ev("r1", T0 - 20, payload=REJECT),
        ],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-27",
        req=(C10, N17),
        desc="PO-013: the same two invalid r2 records alone: malformed wins, in any order",
        check="dmarc.policy",
        asset="A1",
        evidence=[
            bad("r2", T0 - 10, contract="aegis.evidence.dns.v2"),
            bad("r2", T0 - 10, payload="v=DMARC1"),
        ],
        expect=("UNKNOWN", "evidence-malformed", "none"),
    ),
    dict(
        id="RF-28",
        req=(C10, N20),
        desc="PO-013: a malformed r2 record observed after as_of is isolated",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(at=T0 - 20), bad("r2", T0 + 10, payload="v=DMARC1")],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-29",
        req=(C10, N17),
        desc="PO-013: unreadable records (None, null, an array, not UTF-8) are isolated",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(), Evidence(None), Evidence(b"null"), Evidence(b"[]"), Evidence(b"\xff")],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-30",
        req=(C10, N17),
        desc="a float anywhere makes a record unreadable: isolated, never coerced",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(), Evidence(text("r2", "1797999990.5"))],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-31",
        req=(C10, N17),
        desc="missing field (no payload) in r2: malformed, so r1's PASS is incomplete",
        check="dmarc.policy",
        asset="A1",
        evidence=[
            ev("r1", T0 - 60, payload=REJECT),
            Evidence(
                am.canonical(
                    {k: v for k, v in json.loads(bad("r2").data).items() if k != "payload"}
                )
            ),
        ],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-32",
        req=(C10, N17),
        desc="wrong kind of payload (an object) in r2: malformed",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT), bad("r2", payload={"p": "reject"})],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-33",
        req=(C10,),
        desc="a malformed record for another name is unrelated and isolated",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(), bad("r2", query="_dmarc.b.example", payload="x")],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-34",
        req=(C10, N17),
        desc="non-canonical encoding (spaces) of an otherwise valid r2 record: malformed",
        check="dmarc.policy",
        asset="A1",
        evidence=[
            ev("r1", T0 - 60, payload=REJECT),
            Evidence(text("r2", str(T0 - 60)).replace(b'","', b'", "')),
        ],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-35",
        req=(C10,),
        desc="two valid r2 records at one time that disagree: observation conflict",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(), ev("r2", T0 - 60, payload=NONE)],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-36",
        req=(C10, N17),
        desc="a newer invalid record replaces an older valid one in its perspective",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(at=T0 - 600), bad("r1", T0 - 60, source=7)],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    # ---- DEC-064 A-1 to A-4 (PO-013) ------------------------------------------------------
    dict(
        id="RF-37",
        req=(C10, N17),
        desc="freshness is versioned: 2 h old evidence is current for 1.0.0 (24 h) ...",
        check="dmarc.policy",
        asset="A1",
        evidence=both(at=T0 - 7200),
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-38",
        req=(C10, N17),
        desc="... and stale for 1.1.0 (1 h)",
        check="dmarc.policy",
        version="1.1.0",
        asset="A1",
        evidence=both(at=T0 - 7200),
        expect=("UNKNOWN", "evidence-stale", "none"),
    ),
    dict(
        id="RF-39",
        req=(C1, C10),
        desc="FAIL in r1, timeout in r2: the adverse result is preserved, low",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "nxdomain"), ev("r2", T0 - 60, "timeout")],
        expect=("FAIL", "dmarc-missing", "low"),
    ),
    dict(
        id="RF-40",
        req=(C1, C10),
        desc="every perspective failed to execute: ERROR",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "timeout"), ev("r2", T0 - 60, "servfail")],
        expect=("ERROR", "execution-failed", "none"),
    ),
    dict(
        id="RF-41",
        req=(C1, C10),
        desc="FAIL in both perspectives: FAIL, high",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, "nxdomain"), ev("r2", T0 - 60, "nxdomain")],
        expect=("FAIL", "dmarc-missing", "high"),
    ),
    dict(
        id="RF-42",
        req=(C10,),
        desc="PASS from r1 only, r2 missing: coverage incomplete (favourable alone)",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT)],
        expect=("UNKNOWN", "coverage-incomplete", "low"),
    ),
    dict(
        id="RF-43",
        req=(C10,),
        desc="a record claiming the reserved perspective 'aggregate' is not an input",
        check="dmarc.policy",
        asset="A1",
        evidence=[*both(), ev("aggregate", T0 - 30, payload=NONE)],
        expect=("PASS", "policy-reject", "high"),
    ),
    dict(
        id="RF-44",
        req=(N17,),
        desc="a policy naming 'aggregate' as a perspective is refused (A-1)",
        check="dmarc.policy",
        asset="A1",
        evidence=both(),
        policy=Policy(perspectives=("r1", "aggregate")),
        expect=("contract-error", "perspectives", None),
    ),
    dict(
        id="RF-45",
        req=(C10,),
        desc="policy requiring one perspective: its PASS is complete, medium",
        check="dmarc.policy",
        asset="A1",
        evidence=[ev("r1", T0 - 60, payload=REJECT)],
        policy=Policy(perspectives=("r1",)),
        expect=("PASS", "policy-reject", "medium"),
    ),
]
for _f in FIXTURES:
    _f.setdefault("version", "1.0.0")
    _f.setdefault("as_of", T0)
    _f.setdefault("policy", None)

# finding sequences (C6): (fixture, as_of offset from T0) applied in order -> the latest
# finding's status, the number of findings kept, and whether it is flagged unverified
H = 3_600
FINDING_SEQUENCES = [
    dict(
        id="FS-01",
        req=(C1,),
        desc="FAIL then ERROR, UNKNOWN, SKIPPED: stays open",
        steps=(("RF-03", 0), ("RF-13", 60), ("RF-08", 120), ("RF-17", 180)),
        expect=("open", 1, False),
    ),
    dict(
        id="FS-02",
        req=(C1,),
        desc="FAIL then a current, fully covered PASS: resolved (complete recovery)",
        steps=(("RF-03", 0), ("RF-01", 60)),
        expect=("resolved", 1, False),
    ),
    dict(
        id="FS-03",
        req=(C1,),
        desc="WARNING then stale UNKNOWN: stays open",
        steps=(("RF-02", 0), ("RF-09", 60)),
        expect=("open", 1, False),
    ),
    dict(
        id="FS-04",
        req=(C1,),
        desc="PASS, ERROR without a prior finding: no finding",
        steps=(("RF-01", 0), ("RF-13", 60)),
        expect=(None, 0, False),
    ),
    dict(
        id="FS-05",
        req=(C1, C10),
        desc="resolved then FAIL again: reopened as a new finding, the resolved one kept",
        steps=(("RF-03", 0), ("RF-01", 60), ("RF-04", 120)),
        expect=("open", 2, False),
    ),
    dict(
        id="FS-06",
        req=(C1, C10),
        desc="PO-013: an earlier PASS (as_of before the FAIL) never resolves",
        steps=(("RF-03", 0), ("RF-01", -5)),
        expect=("open", 1, False),
    ),
    dict(
        id="FS-07",
        req=(C1, C10),
        desc="PO-013: PASS plus timeout (partial failure) never resolves",
        steps=(("RF-03", 0), ("RF-14", 60)),
        expect=("open", 1, False),
    ),
    dict(
        id="FS-08",
        req=(C1, C10),
        desc="PASS with a required perspective missing never resolves",
        steps=(("RF-03", 0), ("RF-42", 60)),
        expect=("open", 1, False),
    ),
    dict(
        id="FS-09",
        req=(C1, C10),
        desc="reverse delivery: the later PASS arrives first, the earlier FAIL is historical",
        steps=(("RF-01", 60), ("RF-03", 0)),
        expect=(None, 0, False),
    ),
    dict(
        id="FS-10",
        req=(C1, C10),
        desc="duplicate replay of the opening FAIL after recovery changes nothing",
        steps=(("RF-03", 0), ("RF-01", 60), ("RF-03", 0)),
        expect=("resolved", 1, False),
    ),
    dict(
        id="FS-11",
        req=(C1, C10),
        desc="the same PASS delivered twice resolves once",
        steps=(("RF-03", 0), ("RF-01", 60), ("RF-01", 60)),
        expect=("resolved", 1, False),
    ),
    dict(
        id="FS-12",
        req=(C1, C10),
        desc="prolonged uncertainty: no usable result for over 7 days flags unverified, open",
        steps=(("RF-03", 0), ("RF-13", 8 * 24 * H)),
        expect=("open", 1, True),
    ),
    dict(
        id="FS-13",
        req=(C1, C10),
        desc="partial failure, then complete recovery: resolved",
        steps=(("RF-03", 0), ("RF-14", 60), ("RF-01", 120)),
        expect=("resolved", 1, False),
    ),
    dict(
        id="FS-14",
        req=(C1, C10),
        desc="FAIL in one perspective with the other timing out opens a finding",
        steps=(("RF-39", 0),),
        expect=("open", 1, False),
    ),
]

# replay (C8, A-8): fixture evaluated at T0, then a change, then a replay from the frozen
# references; expect the replay outcome and whether a fresh evaluation now differs
REPLAYS = [
    dict(
        id="RP-01",
        req=(C10, N20),
        desc="classification changed after evaluation (A3 parked -> sending): replay identical",
        fixture="RF-16",
        change="reclassify_A3",
        expect=("identical", True),
    ),
    dict(
        id="RP-02",
        req=(C10, N20),
        desc="policy changed after evaluation (check disabled at T0): replay identical",
        fixture="RF-17",
        change=None,
        expect=("identical", True),
    ),
    dict(
        id="RP-03",
        req=(C10, N20),
        desc="evidence observed later is added to the store: replay identical",
        fixture="RF-01",
        change="later_evidence",
        expect=("identical", False),
    ),
    dict(
        id="RP-04",
        req=(N17,),
        desc="an input no longer retained: replay refused, never re-evaluated without it",
        fixture="RF-01",
        change="drop_evidence",
        expect=("contract-error", False),
    ),
    dict(
        id="RP-05",
        req=(N17,),
        desc="a per-perspective result cannot be replayed on its own",
        fixture="RF-01",
        change="perspective",
        expect=("contract-error", False),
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
    dict(
        id="AC-06",
        req=(C10,),
        desc="A-7: the asset leaves the viewer's group after evaluation: re-checked, not-found",
        actor="mgr_a",
        fixture="RF-01",
        move=("A1", {"GB"}),
        expect="not-found",
    ),
    dict(
        id="AC-07",
        req=(C10,),
        desc="A-7: retained evidence no longer available: shown as unavailable, no error",
        actor="admin",
        fixture="RF-01",
        drop=True,
        expect="unavailable",
    ),
    dict(
        id="AC-08",
        req=(C10,),
        desc=(
            "A-7b digest correlation: from the redacted view and guessable inputs, a viewer "
            "cannot confirm a guessed payload: the view carries an opaque handle, not the result "
            "id (DEV-085 view: confirmable)"
        ),
        actor="view_a",
        fixture="RF-42",
        expect="not-confirmable",
    ),
    dict(
        id="AC-09",
        req=(C10,),
        desc=(
            "A-7b restricted-view fixture: no result, evidence or input digest (nor any piece "
            "of one) in the view; the handle is stable here, independent of the result and not "
            "a global identifier"
        ),
        actor="view_a",
        fixture="RF-01",
        expect="no-derived-ids",
    ),
]
