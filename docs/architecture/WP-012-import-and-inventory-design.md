<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-012 domain import and scoped inventory views (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261223-PO-006](../../project/AGENT_COORDINATION.md#coord-20261223-po-006--wp-012-offline-design) (DEV-080): design note and synthetic case matrix. Revision 2: [COORD-20261223-PO-008](../../project/AGENT_COORDINATION.md#coord-20261223-po-008--wp-012-design-corrections) (DEV-081): F-079, F-080 and the DEC-063 decisions. Revision 3: [COORD-20261223-PO-013](../../project/AGENT_COORDINATION.md#coord-20261223-po-013--offline-model-corrections) (DEV-085): F-082 and DEC-064 I-3b, I-3c, I-8 |
| Requirements | AST-002 (import via CSV and JSON with per-row validation and error reporting; T: mixed valid/invalid batch), AST-015 (search, filter and export authorised results; T: scope enforced in search and export); anchor SEC-006 (no cross-domain leakage across list, detail, search, export and aggregate paths). No expansion of active scope: AST-014, SEC-013. Risk RSK-009 |
| Builds on | [WP-011 design](WP-011-asset-identity-design.md) with DEC-061 W-1 to W-9 (identity, normalisation, registration, visibility, single lookup for missing and hidden assets); [WP-005](WP-005-permission-design.md) R6 and R8, the `reports.export` permission and the all-of anchor rule; DEC-063 I-1 to I-7; DEC-064 I-3b, I-3c, I-8 |
| Status | **Proposal for PO design review. Not approved.** No product code, schema, migration, API, dependency, real data or network activity was added. WP-011 completion and PO design review precede implementation. |
| Evidence | [wp-012-evidence/](wp-012-evidence/README.md): reference model `inventory_model.py` on the WP-011 model, 101 hand-written cases `inventory_cases.py`, checker `check_cases.py` ([generated matrix](wp-012-evidence/case-matrix.md), [log](wp-012-evidence/logs/check-cases.txt)), PO-008 reproduction probe `po008_probe.py` ([after](wp-012-evidence/logs/po008-probe.txt), [before, `c9ead6f`](wp-012-evidence/logs/po008-legacy-c9ead6f.txt)), PO-013 reproduction probe `po013_probe.py` ([after](wp-012-evidence/logs/po013-probe.txt), [before, `a300541`](wp-012-evidence/logs/po013-probe-before.txt)) |

## 1. Scope

In: the file formats, limits and parsing of a domain import; per-row validation and the error
report; duplicate handling within a file and against the inventory; batch semantics for a mix
of valid and invalid rows; refusal of scoped importers; search, filters, counts, facets,
detail and export over the actor's authorised assets; stored exports and their re-check;
spreadsheet-safe CSV output; audit without content; that none of these grants assessment
authorisation.

Out: discovery connectors (AST-004/005), import of responsible persons, classifications or
lifecycle states other than managed, asynchronous jobs for large files, the API shape, the UI,
the schema and storage of reports and exports, update of existing assets by import
(DEC-063 I-4), and anything that would run a check against an imported name.

## 2. Model

Every applied import row becomes a WP-011 registration (`op_register`) by the applying actor,
followed by tag and criticality operations on the new asset; nothing bypasses the WP-011 rules.
Search, filter, count, facets and export are computed over `visible(actor, asset)` of the WP-011
model, which already gives the F-078 single lookup (a missing and a hidden asset answer alike).

| Element | Proposal |
|---|---|
| CSV | RFC 4180, UTF-8, optional byte order mark, CRLF or LF; header row required; columns `name` (required), `namespace`, `group`, `tags` (space-separated set), `criticality`; column names lower case and unique |
| JSON | `{"format": "aegis.domains.v1", "domains": [{"name": ..., "group": ..., "tags": [...], ...}]}`; string fields; `tags` an array of strings; no byte order mark (RFC 8259) |
| Modes (I-1) | `preview` first, `atomic` default, `valid-only` explicit |
| Creation (I-3, DEC-064 I-3b/I-3c) | only actors with organisation-wide `domains.view` and `domains.manage`; anyone else is refused before parsing and lookup, in every mode |
| Report | one line per data row: row number, outcome code, field name, new asset id when applied; never the submitted value |
| Views | search (substring of name or display), filters (group, tag, state, criticality), count, group facets, detail, export (CSV), stored export |
| Audit | action and counts (and filter keys for exports) only; never a name, tag or other value |

## 3. Limits (F1)

Checked before any row is validated. A violation refuses the whole file with one error code,
no row results, no write and no event. Under DEC-063 I-2 these values are for modelling only:
they are enforced before expensive processing and must be measured before adoption.

| Limit | Modelled value | Error | Cases |
|---|---|---|---|
| File size | 1 MiB (1,048,576 bytes), before decoding | `file-too-large` | IM-08, IM-09 |
| Data rows | 5,000 | `too-many-rows` | IM-10, IM-11 |
| Encoding | strict UTF-8, no NUL | `encoding` | IM-06, IM-07 |
| CSV syntax | strict RFC 4180 quoting | `malformed-csv` | IM-05 |
| CSV header | present; known, unique columns; `name` present | `missing-header`, `unknown-column`, `duplicate-column`, `missing-name-column` | IM-02 to IM-04, IM-12 |
| JSON nesting | depth ≤ 4, by one iterative scan of the raw text **before** decoding (F-079) | `too-deep` | IJ-06, IJ-09 to IJ-14 |
| JSON syntax | valid JSON object, no duplicate keys | `malformed-json`, `duplicate-key` | IJ-02, IJ-07, IJ-08 |
| JSON format tag | `aegis.domains.v1` | `unsupported-format` | IJ-03 |
| Cell | 1,024 characters (row error) | `value-too-long` | IM-09, IR-14 |
| Tags per row | 16 (row error) | `too-many-tags` | IR-14, IJ-20 |
| Export rows | 10,000 per request, otherwise refused as a whole (no silent truncation) | `export-too-large` | EX-05 |

**F-079.** DEV-080 decoded first and measured depth recursively afterwards, so a valid envelope
with 600 nested arrays raised `RecursionError` ([before](wp-012-evidence/logs/po008-legacy-c9ead6f.txt)).
The scan now counts `[` and `{` outside strings (backslash escapes honoured) and refuses as soon
as the depth exceeds 4. Deep, very deep (100,000, beyond the decoder's recursion limit) and
malformed deep documents never reach the decoder; brackets inside strings do not count (IJ-14).
Depth 4 is accepted and 5 refused (IJ-09, IJ-10).

An unknown column refuses the file rather than being ignored, so that a misspelt `goup` never
imports assets without their group. An unknown field inside one JSON row is a row error (IJ-04).
A header-only file is an empty, successful import (IM-13).

## 4. Rules

### 4.1 Per-row validation (R1, R2)

Every data row gets exactly one outcome, checked in this order, and the first failure wins:
structural (`column-count`, `unknown-field`, `invalid-type` with the field), authority
(`permission-denied` without `domains.manage`), cell length, group (4.2), tags (`too-many-tags`,
`invalid-tag`, `duplicate-tag`), criticality (`invalid-criticality`), the WP-011 name rules
(normalisation classes such as `empty-label` or `invalid-label`, `unknown-namespace`,
`namespace-unsupported`, `confirmation-required`), then existence (4.3, 4.4). Valid outcomes are
`ok`, `duplicate` and `duplicate-in-file`; all others are errors. Row checks run only for
organisation-wide importers (4.4).

**Tags (F-080).** DEV-080 joined a JSON array with spaces and split it again, so `"blue"` (a
scalar), `[""]` and `["blue green"]` were all accepted, dropping the empty member or making two
tags of one. A JSON `tags` value must now be an array of strings (`invalid-type`, field `tags`,
otherwise); each member is validated on its own against the WP-011 tag syntax, so an empty
member or one with a space is `invalid-tag`; a repeated member is `duplicate-tag`. Accepted
members are stored exactly (IJ-15 to IJ-24, property T). A CSV `tags` cell keeps its documented
meaning, a space-separated set (IM-15): `blue green` gives two tags, `web web` one.

Mixed-script names keep DEC-061 W-3: a row is `confirmation-required` unless the importer
confirmed its A-label in the preview step (IR-11, IR-12). Discovery-only names are not adopted
by import (`asset-discovered`, IR-08); adoption stays the explicit WP-011 transition.

The report never echoes a submitted value: a name such as `=HYPERLINK(...)` is reported as row 1,
`invalid-label`, field `name` (IR-16).

### 4.2 Groups (R3)

Every importer now sees and manages every group (4.4), so only the first and third rows can
arise; the others stay as defence in depth.

| Situation | Outcome |
|---|---|
| Group absent | `unknown-group` (IR-17 row 5) |
| Group present but not visible to the importer | `unknown-group`, identical to absent (unreachable since DEC-064) |
| Group visible but not manageable by the importer | `permission-denied`, field `group` (unreachable since DEC-064) |
| No group | asset without group (IR-18 row 7) |

### 4.3 Duplicates (R4)

| Situation | Outcome | Write |
|---|---|---|
| Name of an existing asset the importer can see | `duplicate` (informational) | none; attributes in the file are **not** applied (DEC-063 I-4; IR-06) |
| Name of an existing discovered, third-party, archived or excluded asset the importer can see | `asset-<state>` (error) | none (IR-08) |
| Name of an existing asset a scoped importer cannot see | not reached: the import is refused before lookup (4.4; IR-07, IR-20) | none |
| Same identity as an earlier row, identical attributes | `duplicate-in-file` (informational) | the earlier row only (IR-09, IR-10) |
| Same identity as an earlier row, different attributes | `conflicting-duplicate` (error) | none for this row (IR-09) |

Identity is the WP-011 key (namespace, A-label): case, one trailing root dot and U-label versus
A-label do not make a different identity (IR-09, IR-10). An organisation-wide importer sees
every asset, so `name-unavailable` never arises for it. A scoped importer's own visible asset
gets no `duplicate` either: the whole request is refused (IR-06).

### 4.4 Uniform refusal of scoped importers (R6, DEC-064 I-3b, I-3c, I-8)

DEC-064 replaces the DEC-063 review option. DEV-080 answered `name-unavailable` for a hidden
name and `ok` for an absent one, even in preview
([before](wp-012-evidence/logs/po008-legacy-c9ead6f.txt)); DEV-081 answered
`review-required` for both and held the rows for review
([before](wp-012-evidence/logs/po013-probe-before.txt)).

- **Organisation-wide importers** (view and manage at organisation scope) create assets
  directly, in the modes of 4.5.
- **Every other actor** is refused as a whole, `refused` with `permission-denied`, before the
  file is parsed and before any lookup, in every mode including `preview`:
  - the answer is the same for an absent name, a hidden name, the actor's own visible asset, an
    invalid row, a header-only file and a malformed file (IR-01 to IR-07, IR-20 to IR-22);
  - there are no row results, no pending rows, no event and no change;
  - a malformed file from an organisation-wide importer still gets its file error (IR-23).
- **Single registration** (WP-011 `op_register`) follows the same rule (IR-24, IR-25;
  [WP-011 section 4.3](WP-011-asset-identity-design.md#43-duplicates-i4)).
- **Scoped management** of visible existing assets (tags, groups, lifecycle in WP-011) is
  unchanged.
- There is no submission, review queue, reviewer role or retention. `Submission`, `review` and
  `review-required` are removed from the model.

Property G2: every actor without organisation-wide view and manage (5 of the 7 actors), 8
inputs (hidden, absent and own visible names, an invalid row and a header-only file in CSV;
hidden and absent names and a malformed document in JSON) and 3 modes: every answer is
`refused`/`permission-denied` with no rows, no event and no change (120 requests). Mutation
`scoped_lookup` restores per-row lookup for scoped importers and is detected.

### 4.5 Batch semantics (R5, DEC-063 I-1)

| Mode | Valid rows | Rows with errors | Status |
|---|---|---|---|
| `preview` (first step in the UI) | reported, not written | reported | `preview`; nothing changes (IR-19) |
| `atomic` (default) | written only if no row has an error | reported | `applied`, or `not-applied` with nothing written (IR-17) |
| `valid-only` (explicit choice) | written | reported and skipped | `applied` (IR-18) |

The modes apply to organisation-wide importers; a scoped importer is refused in every mode
(4.4).

Each applied row emits the WP-011 `asset.registered` event; the import emits
`import.completed:<applied>`. A refused import emits nothing. One import is one
transaction: a concurrent registration of the same name is resolved by the unique identity
constraint (WP-011 section 6), and the losing row is reported, not retried.

### 4.6 No expansion of active scope (R7, AST-014, SEC-013)

Import creates `managed` assets only and never sets assessment authorisation, whatever the file
contains; there is no column for state or authorisation, and `authorised` stays false for every
new asset in every run of the property check (IR-15, mutation `import_authorises`). Search
and export are read-only with respect to scope and start nothing.

### 4.7 Search, filters, counts, facets and detail (V1)

- Results, counts and facets are computed over the actor's visible assets only (WP-005 R8);
  a hidden asset is never counted (VS-09, VS-10) and facets list only the actor's visible
  groups (VS-11, VS-12).
- A filter naming an absent group and one naming a group the actor cannot see return the same
  empty result (VS-06, VS-07); searching the exact name of a hidden asset returns the same empty
  result as an absent name (VS-05). Detail of a hidden asset and of a missing id give the same
  `not-found` (VS-13, VS-14).
- Archived and excluded assets are listed only with the explicit state filter (DEC-061 W-9;
  VS-01, VS-02); visibility applies either way. Tags filter; they never grant visibility (VS-08).

### 4.8 Export (V2, DEC-063 I-5)

- **All-of.** An export needs `domains.view` and `reports.export`, and both must cover every
  domain it contains. A domain is covered through any of its groups (WP-005 R6). A viewer
  without export is refused (EX-02). An actor who can view GA and GB but export only GA exports
  the GA assets and a shared GA+GB asset, but not a GB-only asset (EX-03).
- **Visible groups only.** The `groups` column lists only groups visible to the actor (EX-01).
- **One authorised snapshot (F-082, DEC-064).** Execution computes the rows under current
  permissions once; the stored export is bound to that evaluation: its anchors (every domain in
  it) and every released access-filtered value (the `groups` column of each row). DEV-081
  re-checked the anchors only, so in the PO's case (A1 in GA and GB, exported by `mgr_ab`, then
  `mgr_ab`'s view limited to GA) the stored CSV still released GB
  ([before](wp-012-evidence/logs/po013-probe-before.txt)). Retrieval now re-checks the whole
  snapshot:
  - the owner still holds `reports.export` and `domains.view` (also for an empty export);
  - view and export still cover every anchor (all-of);
  - every released group is still visible to the owner.

  Any difference refuses the whole export as `not-found`, exactly like a missing or another
  owner's export, and records nothing:
  - partial revocation, the PO's case (EX-16);
  - complete loss of view (EX-17), of export (EX-10), of an anchor (EX-09, EX-15);
  - unchanged access retrieves the identical text (EX-18, EX-08), also when a shared asset
    keeps a covering group (EX-12);
  - an empty export is retrieved while access is unchanged (EX-19) and refused after either
    permission is withdrawn (EX-20, EX-21);
  - hidden versus missing: a never-issued id answers like a stale export (EX-22), and another
    actor cannot retrieve it (EX-11).

  The snapshot is not refreshed: a membership change that leaves every released value visible
  is still retrieved with the values of creation time (EX-12). DEV reads DEC-064's "refuse
  stale downloads" as stale authorisation, not stale data; if the PO wants any data change to
  refuse retrieval, that is a one-line change in the model (decision X-1, section 7).

  Property X: for every exporting actor, a full and an empty export, and every single change
  after creation (one membership removed, the actor's view narrowed to each proper subset of
  its groups including none, export withdrawn, no change), retrieval succeeds exactly when the
  conditions above, computed independently from the permission tables, hold; every refusal
  answers like a missing id and records nothing. Mutations `no_retrieval_recheck` and
  `no_field_recheck` (DEV-081's anchor-only re-check) are detected.
- **Audit without content.** `export.created:<rows>:<filter keys>` and
  `export.retrieved:<rows>` only (EX-08). No audit event contains a name (property A, mutation
  `audit_content`).
- Columns: id, name (A-label), display (U-label), state, groups, tags, criticality.

### 4.9 Spreadsheet-safe CSV (V3, DEC-063 I-6)

Both CSV writers (export and import report) quote every cell (RFC 4180, CRLF). Embedded quotes
are doubled, and separators (comma, semicolon) and line breaks stay inside the quotes. A cell is
prefixed with an apostrophe when its first character, after leading spaces (ASCII space, no-break
space, ideographic space), is any of the following, following the
[OWASP CSV injection guidance](https://owasp.org/www-community/attacks/CSV_Injection):
- `=`, `+`, `-` or `@`;
- their full-width forms `＝ ＋ － ＠`, which some locales and input methods produce;
- TAB, CR or LF. LF is new: DEV-080's `safe_cell` left it unchanged.

Import rules already refuse such names and tags, so the escape is defence in depth for values
from other paths. EX-06 and EX-13 write them directly into the model state, and EX-14 drives the
report writer. Property S parses every cell of both writers and finds none a spreadsheet may
evaluate.

**Client limits, no general claim.** This covers the formula prefixes OWASP lists and the
full-width forms. It is not a general spreadsheet-safety claim:
- Spreadsheet applications differ in what they evaluate (for example DDE in older versions, or
  import wizards that strip the apostrophe).
- The apostrophe changes the displayed value of a legitimate value such as `-1`.
- Consumers that need the exact value must use the JSON format (I-7) or strip one leading
  apostrophe that precedes a prefix character.

## 5. Verification (offline)

`check_cases.py` (standard library, Python 3.10+, about 20 s) checks the following.

- **Cases:** 101 hand-written cases against the model. Every expectation matched; refused and
  preview imports and every view left the model unchanged. By area:

  | Area | Cases |
  |---|---|
  | CSV file level (IM) | 15 |
  | JSON (IJ) | 24 |
  | Rows, batches and scoped refusal (IR) | 25 |
  | Search, filter, count, facets and detail (VS) | 15 |
  | Export, stored export snapshot and both writers (EX) | 22 |

- **Traceability:** AST-002 65 cases, AST-015 34, SEC-006 43, AST-014 3, SEC-013 1, plus the
  import property for every run.
- **Properties:** 0 violations, exhaustive over the synthetic world.

  | Property | What it checks |
  |---|---|
  | V | 1,400 actor × filter views |
  | H and G | Hidden versus missing, and invisible versus absent groups, for 7 actors |
  | I | 2,304 import runs (organisation admin, organisation manager, a group manager) with stored-state and authorisation checks; the group manager is refused in every run |
  | A | No name in any audit event |
  | G2 | 120 requests: 5 scoped actors × 8 inputs × 3 modes, one uniform refusal |
  | T | 13 JSON tag variants × 3 modes, with a valid neighbour |
  | X | Stored-export snapshot re-check after every single membership, view or export change, for full and empty exports, against an independent computation; refusals answer like a missing id |
  | S | Both CSV writers with hostile values |

- **Mutations:** 24 weakened rules, each detected. Seven re-introduce corrected behaviour:
  `recursive_depth`, `flatten_tags`, `audit_content`, `no_retrieval_recheck`, `no_lf_escape`
  (DEV-080, PO-008), `scoped_lookup` (per-row lookup for scoped importers, DEV-080/DEV-081) and
  `no_field_recheck` (anchor-only re-check, DEV-081, F-082). Two DEV-081 mutations are retired
  because DEC-064 makes their rules unreachable: `leak_group` and `leak_hidden_name` (no
  importer has an invisible group or a hidden name; the model keeps both rules as defence in
  depth).
- **Determinism (F-085):** the matrix is generated in two child processes with
  `PYTHONHASHSEED` 0 and 1 and must be identical and equal to the committed file. DEV-081 ran
  the children with `-I`, which ignores `PYTHONHASHSEED`, so the seed had no effect. The
  children now run with `-s -B` and an environment holding only the seed and the output
  encoding (plus `SYSTEMROOT` on Windows), so no `PYTHONPATH`, `PYTHONSTARTUP` or user site
  directory can add an import path. A control shows the seed takes effect: seed 0 twice gives
  one string hash with hash randomisation off, seed 1 another. Output is written as UTF-8
  whatever the console default ([F-085 evidence](wp-013-evidence/logs/f085-before.txt)).

`po013_probe.py` replays the PO-013 cases against any tree. Against `a300541` (DEV-081) and
the corrected model:

| Reproduction | DEV-081 model at `a300541` | Corrected model |
|---|---|---|
| A1 in GA+GB exported by `mgr_ab`, view limited to GA | retrieved, `groups` = `GA GB` | `not-found` |
| Same, view withdrawn | `not-found` | `not-found` |
| Same, access unchanged | retrieved | retrieved, identical |
| Empty export, export or view withdrawn | retrieved | `not-found` |
| Import by `mgr_a` of a hidden, an absent and its own name, each mode | `review-required` and held (atomic, valid-only), `duplicate` for its own | `refused` `permission-denied`, no rows, nothing pending, no event |
| Malformed CSV from `mgr_a` | `malformed-csv` (parsed first) | `refused` `permission-denied` |
| Single registration by `mgr_a`, hidden versus absent | `name-unavailable` versus `ok` | `permission-denied` for both |
| Tag of a visible asset by `mgr_a` | `ok` | `ok` |

`po008_probe.py` replays the PO's four PO-008 reproductions. Against `c9ead6f` it gives the
following; the corrected model gives the right outcome in each case:

| Reproduction | DEV-080 model at `c9ead6f` | Corrected model |
|---|---|---|
| 600 nested arrays | `RecursionError` | `too-deep` |
| Tags `"blue"`, `[""]`, `["blue green"]` | `ok`, storing `blue`, nothing, and `blue` `green` | `invalid-type`, `invalid-tag`, `invalid-tag`, nothing stored |
| Preview of a hidden name versus an absent one | `name-unavailable` versus `ok` | no row answers for either: the request is refused (`po013_probe.py`); revision 2 gave `review-required` |
| LF, leading space and full-width `＝` | unescaped | escaped |

WP-005 `check_matrix.py`, WP-011 `check_cases.py` and `f078_probe.py`, and WP-010
`check_index.py` still pass.

Limits: the model is a specification aid. It has none of the following:
- persistence, transactions or concurrency;
- a streaming parser;
- performance measurement;
- real IDNA tables (WP-011 limits apply);
- tests against real spreadsheet applications.

The 1,000-domain performance evidence of DEC-030-f, measurement of the I-2 limits, and API tests
against PostgreSQL are implementation-time evidence.

## 6. Requirement trace

| Requirement | Test intent | Design | Cases and properties |
|---|---|---|---|
| AST-002 | mixed valid/invalid batch | sections 3, 4.1 to 4.5 | IM-01 to IM-15, IJ-01 to IJ-24, IR-01 to IR-25; properties I, G2, T |
| AST-015 | scope enforced in search and export | sections 4.7 to 4.9 | VS-01 to VS-15, EX-01 to EX-22; properties V, X, S |
| SEC-006 | negative authorisation matrix (list, detail, search, export, aggregate) | sections 4.2 to 4.4, 4.7, 4.8 | 43 cases; properties V, H, G, G2, X, A |
| AST-014, SEC-013 | no expansion of active scope | section 4.6 | IR-08, IR-11, IR-12, IR-15; property I |

## 7. Decisions

DEC-063 (PO, 2026-12-23) decided I-1 to I-7 for design. This revision applies them.

| ID | DEC-063 | Applied in |
|---|---|---|
| I-1 | Preview first, atomic default, explicit valid-only | Section 4.5 |
| I-2 | Limits for modelling only; enforce before expensive processing; measure before adoption | Section 3 |
| I-3 | No bulk availability disclosure to scoped managers; direct creation and preview only for organisation-wide view and manage; scoped submissions reviewed or uniformly refused before lookup; compare single registration | Section 4.4, WP-011 section 4.3 |
| I-4 | No updates on duplicate | Section 4.3 |
| I-5 | View and export over every anchor, visible groups only, re-check at execution and retrieval, audit without content | Section 4.8 |
| I-6 | Quoting and escaping extended to LF and locale-sensitive prefixes, client limits documented, both CSV paths tested | Section 4.9 |
| I-7 | CSV and versioned JSON only | Sections 2, 3 |

DEC-064 (PO, 2026-12-23) decided I-3b, I-3c and I-8 and directed the F-082 correction. This
revision applies them.

| ID | DEC-064 | Applied in |
|---|---|---|
| I-3b, I-3c | Uniform refusal before lookup for scoped direct registration and import, including preview and single-name creation; organisation-wide view and manage required; scoped management of visible assets preserved | Section 4.4, WP-011 section 4.3 |
| I-8 | No review queue, reviewer role or retention; supersedes the DEC-063 review | Section 4.4 (submissions removed) |
| F-082 | Recheck access to every released field and each anchor at retrieval | Section 4.8 |

Open for the PO:
- **X-1.** Should a stored export whose data changed (for example a membership removed) but
  whose released values are all still authorised be retrieved with its creation-time values
  (modelled, EX-12) or refused?

## 8. Documentation impact

Changed: this note (revision 3), the WP-011 note section 4.3 (uniform refusal of scoped
registration), and `wp-012-evidence/`. CI runs the check, the probe and ruff on the evidence
directory.

Not changed: THIRD_PARTY.md (no dependency), the API, the schema, the installation guide and
operator procedures.

At implementation:
- The operator guide needs the import format, the limits, the report codes, who may import
  (organisation-wide managers only) and the CSV client limits of section 4.9.
- The WP-010 index needs AST-002 and AST-015 rows once implementation evidence exists.
