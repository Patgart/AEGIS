<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-013 assessment results and evidence (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261223-PO-009](../../project/AGENT_COORDINATION.md#coord-20261223-po-009--wp-013-assessment-discovery) (DEV-082): short versioned assessment/result and evidence proposal, decision questions, trace matrix and executable offline replay fixtures. Revision 2: [COORD-20261223-PO-013](../../project/AGENT_COORDINATION.md#coord-20261223-po-013--offline-model-corrections) (DEV-085): F-083, F-084, F-085 and DEC-064 A-1 to A-8. Revision 3: [COORD-20261224-PO-002](../../project/AGENT_COORDINATION.md) (DEV-087): DEC-065 A-7b, opaque handles in restricted views |
| Requirements | CORE-001 (common versioned assessment contract, eight result states; T: state handling and result schema), CORE-010 (provenance, timestamps, DNS perspective, check version, confidence; historical versus current; T: historical reproducibility); anchors NFR-017 (versioned contracts; T: contract tests) and NFR-020 (deterministic, explainable results for identical versioned inputs; T: replay fixtures) |
| Builds on | WP-011 synthetic asset identities, classifications and assessment authorisation (DEC-061 W-6); WP-005 `findings.view` and `evidence.view` and the F-078 single lookup; AGENTS.md section 8 (unknown, stale, skipped, non-applicable and execution errors are distinct; no resolution on execution failure); DEC-064 A-1 to A-8 |
| Status | **Proposal for PO design review. Not approved.** No product code, schema, migration, API, dependency, DNS query, network traffic, live target or real data. No canonicalisation library is adopted (DEC-064 A-5). WP-011 completion and PO approval precede implementation. |
| Evidence | [wp-013-evidence/](wp-013-evidence/README.md): reference model `assessment_model.py`, 45 replay fixtures, 14 finding sequences, 5 replay cases and 9 access cases in `replay_fixtures.py`, recorded result ids `golden.json`, checker `check_replay.py` ([generated matrix](wp-013-evidence/replay-matrix.md), [log](wp-013-evidence/logs/check-replay.txt)), PO-013 probe `po013_probe.py` ([after](wp-013-evidence/logs/po013-probe.txt), [before, `a300541`](wp-013-evidence/logs/po013-probe-before.txt)) |

## 1. Scope

In:
- the versioned result record and the evidence record, the canonical form and how ids are
  derived;
- the eight states and when each applies;
- which records are inputs of an evaluation, and the handling of missing, stale, unsupported,
  malformed and unreadable evidence and of execution failure;
- required DNS perspectives, coverage and confidence;
- historical versus current results, frozen inputs and replay;
- the effect of results on findings;
- access to results and redaction of evidence.

Out:
- the check catalogue: the passive checks are illustrations, not proposals for their rules;
- active probing: the one active check is modelled only up to SKIPPED;
- scheduling, retries and jobs (CORE-006/007);
- policy inheritance (CORE-002/003, WP-014);
- scoring;
- storage, retention periods, the API and the UI;
- any DNS traffic.

## 2. Contracts (C0 to C2; NFR-017; DEC-064 A-5, A-8)

**Canonical form (C0, A-5).** Sorted keys, compact separators, UTF-8, SHA-256, over a strictly
validated bounded subset: objects with string keys, arrays, strings, integers within
±(2^53 − 1), booleans and null, nesting depth at most 16. Floats, NaN, sets, tuples, non-string
keys, lone surrogates and any other type are refused with a contract error; nothing is coerced
(DEV-082 turned sets into lists and keys into strings). Property C checks the refusals. No
canonicalisation library is used or proposed (DEC-064).

**Result `aegis.assessment.v2`.** A record with these fields:
- `contract`, `check`, `check_version`, `asset` (WP-011 id);
- `perspective`: a required perspective, or `aggregate`, which is reserved (A-1): an evidence
  record claiming it is never an input (RF-43), and a policy naming it is refused (RF-44);
- `state` (one of the eight CORE-001 states), `reason` (a stable code), `confidence`;
- `as_of`, the evaluation time, an **input**, never the wall clock;
- `evidence`: the sorted digests of the records that decided this result;
- aggregate only: `required` and `covered` perspectives (A-1, recorded separately from
  confidence) and `inputs`, the frozen references of the evaluation (A-8): the digest of the
  policy (disabled checks, kill switch, required perspectives), the digest of the asset context
  (name, classifications, authorisation) and the sorted digests of every evidence record that
  was an input;
- `id`, the SHA-256 of the canonical form of all other fields. The checker re-derives every id
  independently.

Results are immutable: a re-evaluation is a new record with a new id, never an update.

**Evidence `aegis.evidence.dns.v1`.** Stored as the bytes received; the digest is the SHA-256 of
those bytes. Fields: `contract`, `kind`, `query`, `perspective`, `observed_at` (integer
seconds), `source`, `status` (`ok`, `nxdomain`, `nodata`, `servfail`, `timeout`) and `payload`
(at most 64 strings of at most 4,096 characters).

**Inputs and validation, safe before field use (F-083).** A record is first decoded strictly:
bytes only, at most 16 KiB, UTF-8, no floats or NaN, no duplicate keys. It is *attributable*
only if it decodes to an object whose `query` and `perspective` are strings and whose
`observed_at` is an integer. Nothing else is read before that. An unattributable record, such
as `None`, `null`, an array, invalid UTF-8 or a record with a float anywhere, cannot belong to
any query or time and is ignored, never an exception (DEV-082 raised `AttributeError` for
`Evidence(None)`). An attributable record is an input of an evaluation only if its query, kind
and perspective are this check's and a required perspective, and it was observed at or before
`as_of`. Inputs are then validated:
- another evidence contract version is `evidence-unsupported`;
- wrong keys, types, status or sizes, the reserved perspective, or bytes that are not the
  canonical encoding of the record are `evidence-malformed`.

Neither is ever read as an answer. Later, unrelated and non-required records cannot change a
result (property I; DEV-082 let a malformed record observed after `as_of` turn a PASS into
UNKNOWN).

**Versions (A-8).** Contract, check and evidence versions are explicit. An unknown check or
check version is refused (`unsupported-check-version`, RF-23). Freshness belongs to the check
version (A-2): `dmarc.policy` 1.0.0 uses 24 h, 1.1.0 uses 1 h, so the same 2-hour-old evidence
is current for one and stale for the other (RF-37, RF-38).

## 3. States (C4; CORE-001)

| State | Meaning in this proposal | Fixtures |
|---|---|---|
| PASS | Current evidence satisfies the check in every required perspective | RF-01, RF-10, RF-21, RF-22, RF-28 to RF-30, RF-33, RF-37, RF-43, RF-45 |
| FAIL | Current evidence shows the weakness | RF-03 to RF-05, RF-39, RF-41 |
| WARNING | Weaker than recommended, not a failure (`p=none`) | RF-02, RF-20 |
| INFO | An observation with no pass/fail meaning | RF-06, RF-07 |
| UNKNOWN | No conclusive current evidence: missing, stale, unsupported, malformed, conflicting, or a favourable observation without full coverage | RF-08, RF-09, RF-11, RF-12, RF-14, RF-15, RF-24 to RF-27, RF-31, RF-32, RF-34 to RF-36, RF-38, RF-42 |
| ERROR | The check could not be executed and no perspective gave a usable answer | RF-13, RF-40 |
| NOT_APPLICABLE | A confirmed classification makes the check meaningless | RF-16 |
| SKIPPED | Not run: disabled by policy, active check without authorisation, kill switch | RF-17 to RF-19 |

SKIPPED and NOT_APPLICABLE are decided **before** any evidence is read. Missing evidence is
UNKNOWN, never FAIL. An execution failure is ERROR, never FAIL or PASS.

## 4. Evaluation

### 4.1 Selection (C3; CORE-010; F-083)

Per required perspective, the inputs with the latest `observed_at` are selected, whatever their
order. If any of them is invalid, the perspective is UNKNOWN with the most severe reason, by a
fixed order (malformed before unsupported), and the result names all of them (RF-26, RF-27):
DEV-082 kept the first invalid reason in input order, so reversing an unsupported and a
malformed record changed the aggregate reason and id. Valid records at the same time that
disagree are `observation-conflict` (RF-35). A newer invalid record replaces an older valid one
in its perspective (RF-36): the latest observation is what the perspective currently says. An
observation older than the check version's `max_age` is `evidence-stale`; one exactly
`max_age` old is current (RF-09, RF-10).

### 4.2 Aggregate, coverage and confidence (C5; DEC-064 A-1, A-3, A-4)

Required perspectives come from the policy (default `r1`, `r2`); each gets its own result, also
when it has no input (`evidence-missing`). Observations are never merged across perspectives.

| Per-perspective states | Aggregate | Confidence | Fixtures |
|---|---|---|---|
| Usable states (PASS, FAIL, WARNING, INFO) that differ | UNKNOWN `perspective-conflict` | low | RF-15 |
| PASS in every required perspective | PASS | high (two or more), medium (one required) | RF-01, RF-45 |
| PASS with any required perspective not usable | UNKNOWN `coverage-incomplete` | low | RF-14, RF-24, RF-25, RF-42 |
| FAIL, WARNING or INFO agreeing, the rest missing | preserved | medium (high if complete) | RF-02, RF-03, RF-41 |
| FAIL, WARNING or INFO agreeing, the rest failed, stale or invalid | preserved | low | RF-39 |
| No usable state, at least one execution failure | ERROR `execution-failed` | none | RF-13, RF-40 |
| No usable state, no execution failure | UNKNOWN, most severe reason | none | RF-08, RF-09, RF-27 |

`covered` lists the required perspectives with a usable current state, separately from
confidence. A favourable observation alone never gives PASS: DEV-082 gave PASS (low) for PASS
plus timeout and PASS (medium) for one perspective, and either resolved findings (F-084).

### 4.3 Historical versus current, replay (CORE-010; NFR-020; A-8)

A result is a pure function of its frozen inputs: check version, policy, asset context, input
evidence and `as_of`.
- The **current** result for an asset and check is the latest applied aggregate (4.4).
- A **historical** result is an evaluation at a past `as_of`; later evidence is not an input,
  so it equals the result produced at that time. Property R: every subset of a five-observation
  timeline at 7 evaluation times (224 evaluations); counterexample `future_evidence` breaks it.
- **Replay** re-evaluates a stored aggregate from its frozen references only and must return
  the identical record. After the asset's classification changed (RP-01) or the policy changed
  (RP-02) or later evidence arrived (RP-03), replay is identical while a fresh evaluation
  differs. A reference that is no longer available refuses the replay instead of re-evaluating
  without it (RP-04); a per-perspective record is not replayable on its own (RP-05). Property P
  replays every aggregate. Counterexamples `unfrozen_inputs` and `live_context` are caught.

### 4.4 Findings (C6; AGENTS.md section 8; DEC-064 A-4, A-6; F-084)

A ledger per asset and check keeps the current aggregate and every finding.
- Only aggregates apply; a per-perspective record is ignored.
- A result whose `as_of` is not later than the current one (historical, including reverse
  delivery) or whose id was applied before (duplicate) changes nothing and is noted. DEV-082
  resolved an open finding with an earlier PASS (FS-06).
- FAIL and WARNING open a finding or keep it open. A FAIL after resolution opens a new finding;
  the resolved one is kept (FS-05).
- Only a current, fully covered aggregate PASS resolves (FS-02, FS-13). Partial failure, a
  missing perspective, ERROR, UNKNOWN, SKIPPED, NOT_APPLICABLE and INFO never resolve (FS-01,
  FS-07, FS-08).
- An open finding without a usable result for more than 7 days (`UNVERIFIED_AFTER`, model
  value) is flagged unverified and stays open (FS-12).

Property F compares the ledger with an independent oracle for every sequence of up to three
aggregates drawn from one representative per state, reason and coverage at two evaluation
times, with repeats (duplicates) and both time orders (22,764 sequences). Counterexamples
`favourable_partial`, `historical_applies`, `resolve_on_error` and `resolve_on_unknown` are
caught. A separate duplicate rule cannot be weakened on its own: a duplicate carries the same
`as_of` and is also held by the historical rule.

### 4.5 Access and redaction (C7; SEC-006 hook; DEC-064 A-7)

- **Reading results.** A result needs `findings.view` covering its asset, checked at every
  view: an asset that left the viewer's groups after evaluation answers `not-found` (AC-06). A
  hidden result and a missing id both answer `not-found` (AC-03 to AC-05).
- **Evidence payloads** need `evidence.view`, scoped separately. Without it, each evidence item
  shows only kind, perspective and time; no digest and no input references (AC-02). An invalid
  input shows perspective, time and `invalid` only.
- **Evidence no longer retained** is shown as `unavailable`, never an error (AC-07).
- **Digest correlation (A-7, decided A-7b in DEC-065).** DEV-082 showed evidence digests in the
  redacted view, so a viewer could confirm a guessed payload by hashing it. Removing them was not
  enough: the result id covers the evidence digests, and the policy, asset context and record
  layout are guessable, so in revision 2 a viewer without `evidence.view` could still confirm a
  low-entropy guessed payload through the result id. DEC-065 A-7b: restricted viewers get an
  opaque, installation-local handle that is independent of the payload; canonical digests stay
  internal to replay and to views of actors with `evidence.view`; no derived id appears in
  links or summaries. Revision 3 models it: the view of an actor without `evidence.view` has no
  `id`, no `inputs` and no evidence digest, only `handle`, issued per installation in order of
  first view (`res-000001`, …). Actors with `evidence.view` see both `id` and `handle`, so links
  can always use the handle. AC-08 now shows that the guessed payload is no longer confirmable;
  AC-09 is the restricted-view fixture: no result, evidence or input digest, nor any 8-hex
  piece of one, in the view; the handle is stable in the installation, identical for any first
  result in a fresh installation (it carries no information about the result) and different
  under another installation's history. Property A checks every actor and result the same way.
  Counterexamples: `result_id_in_summary` (the revision 2 view) and `handle_from_digest` (a
  handle cut from the digest). Persisting the handle mapping, its retention and its API
  representation are implementation decisions for the result API (CORE-012).

## 5. Verification (offline)

`check_replay.py` (standard library, Python 3.10+, about 7 s) checks the following:
- **Fixtures.** 45 replay fixtures give their hand-written state, reason and confidence. Every
  result id equals `golden.json` and an independent re-derivation. All eight states occur.
- **Cases.** 14 finding sequences, 5 replay cases and 9 access cases give their hand-written
  outcome.
- **Properties.**
  - D: every permutation of each fixture's evidence, and a second run, give identical results.
  - R: 224 historical evaluations.
  - I: 8 noise records (unreadable, float, later, another name, another perspective,
    malformed and later, malformed for another name) added to every fixture change nothing.
  - F: 22,764 finding sequences against an oracle.
  - P: every aggregate replays to itself.
  - C: canonical refusals.
  - A: 5 actors × all results; no digest in a redacted view.
- **Counterexamples.** 21 weakened rules, each detected. Seven re-introduce DEV-082 behaviour
  that PO-013 corrects: `first_invalid_reason`, `invalid_any_query` (F-083),
  `favourable_partial`, `historical_applies` (F-084), `unfrozen_inputs`, `redacted_digest`
  and the unversioned freshness `unversioned_freshness`. Others: `live_context`,
  `missing_evidence_crash`, the wall clock or input order entering the result, first instead
  of latest evidence, future evidence used, stale as current, missing as FAIL, a favourable
  perspective merged over a conflict, an unsupported version read, resolution on ERROR or
  UNKNOWN, a hidden result answered differently, payloads without `evidence.view`.
- **Determinism across processes (F-085).** The result ids are computed in two child processes
  with `PYTHONHASHSEED` 0 and 1 and must equal `golden.json`. DEV-082 ran the children with
  `-I`, which ignores the variable, so the seed had no effect. The children now run with
  `-s -B` and an environment holding only the seed and the output encoding (plus `SYSTEMROOT`
  on Windows): no `PYTHONPATH`, `PYTHONSTARTUP` or user site directory can add an import path.
  A control shows the seed takes effect (seed 0 twice: one hash, randomisation off; seed 1:
  another). Output is UTF-8 whatever the console default
  ([before](wp-013-evidence/logs/f085-before.txt), [after](wp-013-evidence/logs/f085-after.txt)).

`golden.json` was re-recorded for revision 2: every id changed because the contract is now
`aegis.assessment.v2`, results carry their frozen inputs and evidence ids are digests of bytes.
The hand-written states, reasons and confidences show which meanings changed:

| Fixture | DEV-082 | Revision 2 | Why |
|---|---|---|---|
| RF-10, RF-21, RF-22 | PASS medium (one perspective) | PASS high (second perspective added to the fixture) | single-perspective PASS is now incomplete |
| RF-12 | time as text: UNKNOWN malformed | source not a string: UNKNOWN malformed | a record with an unreadable time is unattributable (RF-29, RF-30) |
| RF-14 | PASS low | UNKNOWN `coverage-incomplete` low | F-084, A-4 |
| RF-24, RF-25 | UNKNOWN `perspective-conflict` | UNKNOWN `coverage-incomplete` | a stale or malformed perspective is not a usable conflicting answer |

`po013_probe.py` replays the PO's reproductions (times as T0 + seconds, perspectives east and
west):

| Reproduction | DEV-082 at `a300541` | Revision 2 |
|---|---|---|
| West unsupported and malformed at 90, alone, both orders | reason and id differ by order | `evidence-malformed`, one id |
| East PASS at 80, malformed west at 110, as_of 100 | UNKNOWN conflict (the later record counted) | same as without the later record |
| `Evidence(None)` beside two PASS | `AttributeError` | ignored, PASS high |
| FAIL at 90, then PASS at 85 | resolved | open |
| FAIL at 90, then east PASS + west timeout | resolved | open |
| FAIL at 90, then east PASS, west missing | resolved | open |
| FAIL at 90, then east and west PASS at 100 | resolved | resolved |

Limits: the model is a specification aid only. It has no DNS client or DNSSEC validation, no
real check catalogue, no storage, retention, jobs or concurrency, and no scoring.

## 6. Requirement trace

| Requirement | Test intent | Design | Fixtures and properties |
|---|---|---|---|
| CORE-001 | state handling and result schema | sections 2, 3, 4.2, 4.4 | 36: RF-01 to RF-09, RF-11 to RF-19, RF-22, RF-39 to RF-41, FS-01 to FS-14; all eight states; property F |
| CORE-010 | historical reproducibility | sections 2, 4.1 to 4.5 | 53: RF-01, RF-08 to RF-12, RF-14, RF-15, RF-20, RF-21, RF-24 to RF-43, RF-45, FS-05 to FS-14, RP-01 to RP-03, AC-01 to AC-09; properties R, I, P, A |
| NFR-017 | contract tests | section 2 | 16: RF-11, RF-12, RF-23, RF-26, RF-27, RF-29 to RF-32, RF-34, RF-36 to RF-38, RF-44, RP-04, RP-05; property C |
| NFR-020 | replay fixtures | sections 4.1, 4.3, 5 | 7: RF-01, RF-20, RF-21, RF-28, RP-01 to RP-03; golden ids; properties D, R, P; effective hash-seed comparison |

## 7. Decisions

DEC-064 (PO, 2026-12-23) decided A-1 to A-8 for design. This revision applies them.

| ID | DEC-064 | Applied in |
|---|---|---|
| A-1, A-2, A-3 | Perspective records plus one aggregate; reserved aggregate identity; freshness versioned with the check (24 h model default only); conflicting usable outcomes UNKNOWN, low; required perspectives and coverage recorded separately from confidence | Sections 2, 4.1, 4.2 |
| A-4, A-6 | No resolution on partial success; adverse results preserved; favourable observation alone inconclusive; all execution failures ERROR; only a current, fully covered PASS resolves; prolonged uncertainty may flag unverified; historical and duplicate results never change current state | Sections 4.2, 4.4 |
| A-5, A-8 | Sorted compact UTF-8 JSON over a strictly validated bounded subset, SHA-256, no floats or coercion; versioned rules and contracts; immutable results; replay by frozen input references; unsupported requests refused; no canonicalisation library | Sections 2, 4.3 |
| A-7 | `findings.view` plus separately scoped `evidence.view`; summaries limited to safe metadata; digest correlation assessed; every anchor re-checked; unavailable retained evidence explicit | Section 4.5 |
| A-7b (DEC-065) | Opaque installation-local handles independent of payload for restricted viewers; canonical digests internal to replay and authorised evidence views; no derived ids in links or summaries | Section 4.5 (revision 3) |

DEC-065 confirmed the DEV interpretations A-4a, A-4b, C3a and C2a, and A-6a with the reading
that seven days is a configurable initial unverified marker, never a resolution rule:
- **A-4a.** FAIL or WARNING with another perspective failed, stale or invalid is preserved with
  confidence low (RF-39), and opens or keeps a finding (FS-14).
- **A-4b.** PASS plus an execution failure is UNKNOWN `coverage-incomplete`, not ERROR: an
  observation was made, but coverage is incomplete. ERROR is reserved for "no usable state and
  at least one execution failure".
- **C3a.** A newer invalid record replaces an older valid one in its perspective (RF-36).
- **C2a.** A record without a readable query, perspective or integer time is ignored rather
  than reported as malformed, because it cannot be attributed to any evaluation; the ingestion
  layer should reject and count such records.
- **A-6a.** `UNVERIFIED_AFTER` is 7 days in the model; the value is a policy decision.

No WP-013 question is open for the PO.

## 8. Documentation impact

Changed: this note (revision 3) and `wp-013-evidence/`. CI runs the replay check, the PO-013
probe and ruff. No dependency (no THIRD_PARTY.md change), API, schema, installation or operator
procedure change. On implementation, the API contract (CORE-012) needs the result and evidence
schemas, and the operator documentation needs staleness per check version, required
perspectives and coverage, the meaning of each state and the unverified flag.
