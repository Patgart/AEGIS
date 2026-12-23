<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-012 domain import and scoped inventory views (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261223-PO-006](../../project/AGENT_COORDINATION.md#coord-20261223-po-006--wp-012-offline-design) (DEV-080): design note and synthetic case matrix. Revision 2: [COORD-20261223-PO-008](../../project/AGENT_COORDINATION.md#coord-20261223-po-008--wp-012-design-corrections) (DEV-081): F-079, F-080 and the DEC-063 decisions |
| Requirements | AST-002 (import via CSV and JSON with per-row validation and error reporting; T: mixed valid/invalid batch), AST-015 (search, filter and export authorised results; T: scope enforced in search and export); anchor SEC-006 (no cross-domain leakage across list, detail, search, export and aggregate paths). No expansion of active scope: AST-014, SEC-013. Risk RSK-009 |
| Builds on | [WP-011 design](WP-011-asset-identity-design.md) with DEC-061 W-1 to W-9 (identity, normalisation, registration, visibility, single lookup for missing and hidden assets); [WP-005](WP-005-permission-design.md) R6 and R8, the `reports.export` permission and the all-of anchor rule; DEC-063 I-1 to I-7 |
| Status | **Proposal for PO design review. Not approved.** No product code, schema, migration, API, dependency, real data or network activity was added. WP-011 completion and PO design review precede implementation. |
| Evidence | [wp-012-evidence/](wp-012-evidence/README.md): reference model `inventory_model.py` on the WP-011 model, 94 hand-written cases `inventory_cases.py`, checker `check_cases.py` ([generated matrix](wp-012-evidence/case-matrix.md), [log](wp-012-evidence/logs/check-cases.txt)), PO-008 reproduction probe `po008_probe.py` ([after](wp-012-evidence/logs/po008-probe.txt), [before, `c9ead6f`](wp-012-evidence/logs/po008-legacy-c9ead6f.txt)) |

## 1. Scope

In: the file formats, limits and parsing of a domain import; per-row validation and the error
report; duplicate handling within a file and against the inventory; batch semantics for a mix
of valid and invalid rows; review of scoped submissions; search, filters, counts, facets,
detail and export over the actor's authorised assets; stored exports and their re-check;
spreadsheet-safe CSV output; audit without content; that none of these grants assessment
authorisation.

Out: discovery connectors (AST-004/005), import of responsible persons, classifications or
lifecycle states other than managed, asynchronous jobs for large files, the API shape, the UI,
the schema and storage of reports, submissions and exports, update of existing assets by import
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
| Direct creation (I-3) | only actors with organisation-wide `domains.view` and `domains.manage`; scoped importers submit for review |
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
`ok`, `duplicate`, `duplicate-in-file` and `review-required`; all others are errors.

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

| Situation | Outcome |
|---|---|
| Group absent, or present but not visible to the importer | `unknown-group` (identical; IR-01 rows 5 and 6) |
| Group visible but not manageable by the importer | `permission-denied`, field `group` (IR-04) |
| No group, importer has organisation scope | asset without group |
| No group, importer is a group manager | `group-required` (IR-01 row 7) |

### 4.3 Duplicates (R4)

| Situation | Outcome | Write |
|---|---|---|
| Name of an existing asset the importer can see | `duplicate` (informational) | none; attributes in the file are **not** applied (DEC-063 I-4; IR-06) |
| Name of an existing discovered, third-party, archived or excluded asset the importer can see | `asset-<state>` (error) | none (IR-08) |
| Name of an existing asset a scoped importer cannot see | `review-required`, exactly as an absent name (4.4) | held, not written (IR-07, IR-20) |
| Same identity as an earlier row, identical attributes | `duplicate-in-file` (informational) | the earlier row only (IR-09, IR-10) |
| Same identity as an earlier row, different attributes | `conflicting-duplicate` (error) | none for this row (IR-09) |

Identity is the WP-011 key (namespace, A-label): case, one trailing root dot and U-label versus
A-label do not make a different identity (IR-09, IR-10). An organisation-wide importer sees
every asset, so `name-unavailable` never arises for it.

### 4.4 Direct creation and review of scoped submissions (R6, DEC-063 I-3)

DEC-063 rejects bulk availability disclosure to scoped managers: hiding ids still allows
membership inference. DEV-080 answered `name-unavailable` for a hidden name and `ok` for an
absent one, even in preview ([before](wp-012-evidence/logs/po008-legacy-c9ead6f.txt)).

- **Organisation-wide importers** (view and manage at organisation scope) create assets
  directly, in the modes of 4.5.
- **Scoped importers** (group managers) are answered only from what they can already see. A row
  naming one of their visible assets is `duplicate` or `asset-<state>`. Every other row that
  passes the lookup-free checks is `review-required`, whether the name is absent or belongs to an
  asset they cannot see; there is no lookup beyond their visibility. In `atomic` (without errors)
  and `valid-only`, those rows are held in a **submission** (status `submitted`); nothing is
  written to the inventory. `preview` holds nothing.
- **Review.** An organisation-wide reviewer applies a submission with the ordinary rules in
  `valid-only` mode and sees the per-row outcomes. The submitter sees only that the submission
  was `reviewed`, and the created assets through ordinary visibility. A group-scoped reviewer is
  refused (IR-22, IR-23). The reviewer's decision is an authorised human step: an approved row
  whose name exists elsewhere is not created, which the submitter can still notice; DEC-063
  accepts review as the control, not as a proof against inference.
- Property G2: for each of 4 scoped importers, each asset hidden from it and each mode, the
  import of the hidden name and of an absent name give the same status, rows, events and held
  rows and change nothing. The alternative DEC-063 allows, uniform refusal before lookup, is
  the same model without the submission (decision I-3b, section 7).
- Single registration (WP-011 `op_register`) still distinguishes the two cases for a group
  manager (IR-24, IR-25). The comparison is recorded in the
  [WP-011 note](WP-011-asset-identity-design.md#43-duplicates-i4) for the API review.

### 4.5 Batch semantics (R5, DEC-063 I-1)

| Mode | Valid rows | Rows with errors | Status |
|---|---|---|---|
| `preview` (first step in the UI) | reported, not written or held | reported | `preview`; nothing changes (IR-03, IR-19) |
| `atomic` (default) | written (organisation-wide) or held (scoped) only if no row has an error | reported | `applied`, `submitted`, or `not-applied` with nothing written or held (IR-01, IR-17) |
| `valid-only` (explicit choice) | written or held | reported and skipped | `applied` or `submitted` (IR-02, IR-18) |

Each applied row emits the WP-011 `asset.registered` event; the import emits
`import.completed:<applied>` and, for a submission, `import.submitted:<held>`. One import is one
transaction: a concurrent registration of the same name is resolved by the unique identity
constraint (WP-011 section 6), and the losing row is reported, not retried.

### 4.6 No expansion of active scope (R7, AST-014, SEC-013)

Import creates `managed` assets only and never sets assessment authorisation, whatever the file
contains; there is no column for state or authorisation, and `authorised` stays false for every
new asset in every run of the property check (IR-15, mutation `import_authorises`). Review,
search and export are read-only with respect to scope and start nothing.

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
- **Re-check.** Execution computes the rows under current permissions. A stored export records
  its anchors (every domain in it) and re-checks view and export over **every** anchor at
  retrieval. If one anchor is no longer covered, the whole export is refused as `not-found`, like
  a missing export:
  - a membership change refuses it (EX-09);
  - a withdrawn export permission refuses it (EX-10);
  - a shared asset that keeps a covering group is still retrieved (EX-12);
  - an asset still viewable but no longer exportable is refused (EX-15);
  - another actor cannot retrieve it (EX-11).

  Property X checks every single group removal for every exporting actor against coverage
  computed independently.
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

`check_cases.py` (standard library, Python 3.10+, about 25 s) checks the following.

- **Cases:** 94 hand-written cases against the model. Every expectation matched; refused and
  preview imports, review refusals and every view left the model unchanged. By area:

  | Area | Cases |
  |---|---|
  | CSV file level (IM) | 15 |
  | JSON (IJ) | 24 |
  | Rows, batches and review (IR) | 25 |
  | Search, filter, count, facets and detail (VS) | 15 |
  | Export, stored export and both writers (EX) | 15 |

- **Traceability:** AST-002 65 cases, AST-015 27, SEC-006 35, AST-014 3, SEC-013 1, plus the
  import property for every run.
- **Properties:** 0 violations, exhaustive over the synthetic world.

  | Property | What it checks |
  |---|---|
  | V | 1,400 actor × filter views |
  | H and G | Hidden versus missing, and invisible versus absent groups, for 7 actors |
  | I | 2,304 import runs with stored-state, held-row and authorisation checks |
  | A | No name in any audit event |
  | G2 | Hidden versus absent import for 4 scoped importers in every mode |
  | T | 13 JSON tag variants × 3 modes, with a valid neighbour |
  | X | Stored-export re-check after every single group removal |
  | S | Both CSV writers with hostile values |

- **Mutations:** 25 weakened rules, each detected. Six of them re-introduce the DEV-080
  behaviour that PO-008 corrects (`recursive_depth`, `flatten_tags`, `scoped_lookup`,
  `audit_content`, `no_retrieval_recheck`, `no_lf_escape`).
- **Determinism:** the matrix is identical under `PYTHONHASHSEED` 0 and 1, and the committed
  matrix is current.

`po008_probe.py` replays the PO's four reproductions. Against `c9ead6f` it gives the following;
the corrected model gives the right outcome in each case:

| Reproduction | DEV-080 model at `c9ead6f` | Corrected model |
|---|---|---|
| 600 nested arrays | `RecursionError` | `too-deep` |
| Tags `"blue"`, `[""]`, `["blue green"]` | `ok`, storing `blue`, nothing, and `blue` `green` | `invalid-type`, `invalid-tag`, `invalid-tag`, nothing stored |
| Preview of a hidden name versus an absent one | `name-unavailable` versus `ok` | `review-required` for both |
| LF, leading space and full-width `＝` | unescaped | escaped |

WP-005 `check_matrix.py`, WP-011 `check_cases.py` and `f078_probe.py`, and WP-010
`check_index.py` still pass.

Limits: the model is a specification aid. It has none of the following:
- persistence, transactions or concurrency;
- a reviewer workflow beyond one decision;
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
| AST-015 | scope enforced in search and export | sections 4.7 to 4.9 | VS-01 to VS-15, EX-01 to EX-15; properties V, X, S |
| SEC-006 | negative authorisation matrix (list, detail, search, export, aggregate) | sections 4.2 to 4.4, 4.7, 4.8 | 35 cases; properties V, H, G, G2, X, A |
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

Open for the PO:
- **I-3b.** Choose review (modelled, proposed) or uniform refusal before lookup for scoped importers.
- **I-3c.** Decide single registration for group managers before API approval; DEV proposes the
  same review (WP-011 section 4.3).
- **I-8.** Decide who may review scoped submissions. DEV proposes organisation-wide `domains.manage`.
  Also decide how long an unreviewed submission is kept.

## 8. Documentation impact

Changed: this note (revision 2), the WP-011 note section 4.3 (the single-registration
comparison), and `wp-012-evidence/`. CI runs the check, the probe and ruff on the evidence
directory.

Not changed: THIRD_PARTY.md (no dependency), the API, the schema, the installation guide and
operator procedures.

At implementation:
- The operator guide needs the import format, the limits, the report codes, the review step and
  the CSV client limits of section 4.9.
- The WP-010 index needs AST-002 and AST-015 rows once implementation evidence exists.
