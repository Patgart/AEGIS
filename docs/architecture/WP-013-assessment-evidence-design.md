<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-013 assessment results and evidence (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261223-PO-009](../../project/AGENT_COORDINATION.md#coord-20261223-po-009--wp-013-assessment-discovery) (DEV-082): short versioned assessment/result and evidence proposal, decision questions, trace matrix and executable offline replay fixtures |
| Requirements | CORE-001 (common versioned assessment contract, eight result states; T: state handling and result schema), CORE-010 (provenance, timestamps, DNS perspective, check version, confidence; historical versus current; T: historical reproducibility); anchors NFR-017 (versioned contracts; T: contract tests) and NFR-020 (deterministic, explainable results for identical versioned inputs; T: replay fixtures) |
| Builds on | WP-011 synthetic asset identities, classifications and assessment authorisation (DEC-061 W-6); WP-005 `findings.view` and `evidence.view` and the F-078 single lookup; AGENTS.md section 8 (unknown, stale, skipped, non-applicable and execution errors are distinct; no resolution on execution failure) |
| Status | **Proposal for PO design review. Not approved.** No product code, schema, migration, API, dependency, DNS query, network traffic, live target or real data. WP-011 completion and PO approval precede implementation. |
| Evidence | [wp-013-evidence/](wp-013-evidence/README.md): reference model `assessment_model.py`, 25 replay fixtures plus 5 finding sequences and 5 access cases in `replay_fixtures.py`, recorded result ids `golden.json`, checker `check_replay.py` ([generated matrix](wp-013-evidence/replay-matrix.md), [log](wp-013-evidence/logs/check-replay.txt)) |

## 1. Scope

In:
- the versioned result record and the evidence record, and how a result id is derived;
- the eight states and when each applies;
- how evidence is selected for an evaluation time, and the handling of missing, stale,
  unsupported and malformed evidence and of execution failure;
- DNS perspectives and confidence;
- historical versus current results;
- the effect of results on findings;
- access to results and redaction of evidence;
- deterministic replay.

Out:
- the check catalogue: the three passive checks are illustrations, not proposals for their rules;
- active probing: the one active check is modelled only up to SKIPPED;
- scheduling, retries and jobs (CORE-006/007);
- policy inheritance (CORE-002/003);
- scoring;
- storage, retention periods, the API and the UI;
- any DNS traffic.

## 2. Contracts (C1, C2; NFR-017)

**Result `aegis.assessment.v1`.** A record with these fields:
- `contract`;
- `check` and `check_version`;
- `asset` (WP-011 id);
- `perspective` (a resolver or vantage point, or `aggregate`);
- `state` (one of the eight CORE-001 states);
- `reason` (a stable code, for example `policy-none` or `evidence-stale`);
- `confidence` (`high`, `medium`, `low` or `none`);
- `as_of`, the evaluation time. It is an **input**, never the wall clock.
- `evidence`, the sorted digests of the evidence used;
- `id`, the SHA-256 of the canonical JSON of all other fields: sorted keys, compact
  separators, UTF-8. The checker re-derives every id independently.

One evaluation yields one result per perspective and an aggregate.

**Evidence `aegis.evidence.dns.v1`.** A record with these fields:
- `contract`;
- `kind` (`txt`, `mx`, …);
- `query`;
- `perspective`;
- `observed_at` (integer seconds);
- `source` (the resolver or connector);
- `status` (`ok`, `nxdomain`, `nodata`, `servfail` or `timeout`);
- `payload` (the answer strings).

Its id is the SHA-256 of the canonical record as received. A record of another evidence contract
version is `evidence-unsupported`. A record that fails the schema is `evidence-malformed`: wrong
keys, types or status, or an oversized string. Neither is ever read as an answer; both are kept
for quarantine and diagnosis.

**Versions.** The contract, check and evidence versions are explicit fields. An unknown check
or check version is refused by the contract (`unsupported-check-version`, RF-23), not evaluated
with other rules. A change of a check's rules is a new check version, so a stored result always
names the rules that produced it.

## 3. States (C4; CORE-001)

| State | Meaning in this proposal | Fixture |
|---|---|---|
| PASS | The current evidence satisfies the check | RF-01, RF-10, RF-21, RF-22 |
| FAIL | The current evidence shows the weakness (record missing at an answered query, duplicate or invalid record) | RF-03 to RF-05 |
| WARNING | Weaker than recommended, not a failure (`p=none`) | RF-02 |
| INFO | An observation with no pass/fail meaning (reporting configured or not) | RF-06, RF-07 |
| UNKNOWN | No usable current evidence: missing, stale, unsupported, malformed, or perspectives disagree | RF-08, RF-09, RF-11, RF-12, RF-15, RF-24, RF-25 |
| ERROR | The check could not be executed (SERVFAIL, timeout) in every perspective | RF-13 |
| NOT_APPLICABLE | A confirmed classification makes the check meaningless (MX on `non-mail/parked`) | RF-16 |
| SKIPPED | Not run: disabled by policy, active check without assessment authorisation, kill switch | RF-17 to RF-19 |

SKIPPED and NOT_APPLICABLE are decided **before** any evidence is read. An active check is
SKIPPED without authorisation, or with the kill switch on, whatever evidence exists (RF-18,
RF-19); discovery never grants authorisation (WP-011). Missing evidence is UNKNOWN, never FAIL
(counterexample `missing_as_fail`). An execution failure is ERROR, never FAIL or PASS.

## 4. Evaluation

### 4.1 Selection (C3; CORE-010)

For each perspective, the latest evidence with `observed_at ≤ as_of` is used. Ties are broken by
digest, so the result does not depend on input order (RF-21, property D). Evidence observed after
`as_of` is ignored (RF-20). An observation older than `MAX_AGE` (86,400 s, decision A-2) is
`evidence-stale` (RF-09); one exactly `MAX_AGE` old is current (RF-10).

### 4.2 Perspectives and confidence (C5)

- Each perspective gets its own result. Observations are never merged across perspectives
  (WP-011 section 4.9).
- ERROR perspectives are set aside when another perspective answered (RF-14). If every
  perspective failed, the aggregate is ERROR (RF-13).
- If the remaining perspectives disagree, the aggregate is UNKNOWN `perspective-conflict`
  (RF-15). This includes a stale or malformed perspective beside a current one (RF-24, RF-25).
  The aggregate never shows the most favourable perspective (counterexample `merge_perspectives`).
- Confidence:

  | Confidence | When |
  |---|---|
  | `high` | Two or more perspectives agree |
  | `medium` | One perspective answered |
  | `low` | A conflict, or a perspective was set aside |
  | `none` | No usable evidence |

### 4.3 Historical versus current (CORE-010; NFR-020)

A result is a pure function of the check version, the asset's classification and authorisation,
the policy, the evidence, and `as_of`.

- The **current** result for an asset and check is the evaluation at now over the stored
  evidence.
- A **historical** result is the evaluation at a past `as_of`. Because evidence observed later is
  ignored, the historical evaluation equals the result that was produced at that time.

Property R checks this exhaustively:
- for every subset of a five-observation timeline and every one of 7 evaluation times
  (224 replays), evaluating with all evidence equals evaluating with only the evidence known
  at that time;
- the counterexample `future_evidence` breaks it in 122 replays.

Stored results are never rewritten. A re-evaluation after a check version change is a new
result with a new id.

### 4.4 Findings (C6; AGENTS.md section 8)

FAIL and WARNING open a finding or keep it open. Only PASS resolves an open finding. ERROR,
UNKNOWN, SKIPPED, NOT_APPLICABLE and INFO neither open nor resolve one (FS-01 to FS-05).
Property F checks every sequence of up to three results (14,424 sequences over the 24 fixture results) against an
independent oracle. The counterexamples `resolve_on_error` and `resolve_on_unknown` are caught.

### 4.5 Access and redaction (C7; SEC-006 hook)

- **Reading results.** A result needs `findings.view` covering its asset. A hidden result and a
  missing id both answer `not-found` (F-078 pattern; AC-03 to AC-05).
- **Evidence payloads.** Payloads need `evidence.view`. Without it, the evidence is shown only as
  kind, perspective, time and digest (AC-02). The digest still lets the holder of the payload
  prove which evidence was used.
- **Property A** checks every actor and result.
- **Later classes.** Sensitive evidence classes (for example RUF, v0.3) will need their own
  permission and retention (NFR-018). This proposal only provides the redaction point.

## 5. Verification (offline)

`check_replay.py` (standard library, Python 3.10+, under one second) checks the following:
- **Fixtures.** 25 replay fixtures give their hand-written state, reason and confidence. Every
  result id equals `golden.json` and an independent re-derivation. All eight states occur.
- **Findings and access.** 5 finding sequences and 5 access cases give their hand-written
  outcome.
- **Properties.**
  - D: every permutation of each fixture's evidence, and a second run, give identical results.
  - R: 224 historical replays.
  - F: every finding sequence up to length 3.
  - A: 5 actors × all results.
- **Counterexamples.** 12 weakened rules, each detected:
  - the wall clock or input order entering the result;
  - first instead of latest evidence;
  - future evidence used;
  - stale evidence treated as current;
  - missing evidence reported as FAIL;
  - a favourable perspective merged over a conflict;
  - an unsupported evidence version read;
  - resolution on ERROR or on UNKNOWN;
  - a hidden result answered differently from a missing one;
  - payloads shown without `evidence.view`.
- **Determinism across processes.** The result ids are identical under `PYTHONHASHSEED` 0 and 1
  and equal `golden.json`. The committed matrix is current.

`golden.json` was recorded from this model (`--record`); the states, reasons and confidences
beside it are hand-written. A changed id therefore shows a changed record format or input, and
the hand-written expectations show whether the meaning changed.

Limits: the model is a specification aid only.
- It has no DNS client or DNSSEC validation, and no real check catalogue.
- It has no storage, retention, jobs or concurrency.
- It has no scoring.
- Canonical JSON here covers strings, integers, lists and objects. Floats are excluded by the
  schema (decision A-5).

## 6. Requirement trace

| Requirement | Test intent | Design | Fixtures and properties |
|---|---|---|---|
| CORE-001 | state handling and result schema | sections 2, 3, 4.4 | 24: RF-01 to RF-09, RF-11 to RF-19, RF-22, FS-01 to FS-05; all eight states; property F |
| CORE-010 | historical reproducibility | sections 2, 4.1 to 4.3, 4.5 | 17: RF-01, RF-08 to RF-12, RF-14, RF-15, RF-20, RF-21, RF-24, RF-25, AC-01 to AC-05; properties R, A |
| NFR-017 | contract tests | section 2 | RF-11, RF-12, RF-23; schema validation of every evidence record |
| NFR-020 | replay fixtures | sections 4.1, 4.3, 5 | RF-01, RF-20, RF-21; golden ids; properties D and R; hash-seed comparison |

## 7. Decision questions for the PO

| ID | Question | DEV proposal |
|---|---|---|
| A-1 | Result granularity | One result per perspective plus an aggregate; findings follow the aggregate |
| A-2 | Staleness | Per check version, default 24 h; stale evidence gives UNKNOWN, never the old state |
| A-3 | Perspective disagreement, including stale or malformed beside current | UNKNOWN `perspective-conflict`, confidence low; never the most favourable state |
| A-4 | ERROR in some perspectives | Set aside when another perspective answered, confidence lowered to low |
| A-5 | Canonical form and digest | Canonical JSON (sorted keys, compact, UTF-8, no floats) and SHA-256; adopt RFC 8785 JCS at implementation if a reviewed library is approved |
| A-6 | Finding lifecycle on long UNKNOWN or ERROR | No resolution; show the finding as unverified after a configurable period (not modelled) |
| A-7 | Evidence redaction | Payload behind `evidence.view`; digest, kind, perspective and time visible with `findings.view` |
| A-8 | Contract evolution | New check version for every rule change; unknown versions refused; stored results immutable |

## 8. Documentation impact

New: this note and `wp-013-evidence/`. CI runs the replay check and ruff. No dependency (no
THIRD_PARTY.md change), API, schema, installation or operator procedure change. On
implementation, the API contract (CORE-012) needs the result and evidence schemas, and the
operator documentation needs staleness, perspectives and the meaning of each state.
