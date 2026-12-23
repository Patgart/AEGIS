<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-012 domain import and scoped inventory views (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261223-PO-006](../../project/AGENT_COORDINATION.md#coord-20261223-po-006--wp-012-offline-design) (DEV-080): short design note and deterministic synthetic case matrix only |
| Requirements | AST-002 (import via CSV and JSON with per-row validation and error reporting; T: mixed valid/invalid batch), AST-015 (search, filter and export authorised results; T: scope enforced in search and export); anchor SEC-006 (no cross-domain leakage across list, detail, search, export and aggregate paths). No expansion of active scope: AST-014, SEC-013 |
| Builds on | [WP-011 design](WP-011-asset-identity-design.md) with DEC-061 W-1 to W-9 (identity, normalisation, registration, visibility, single lookup for missing and hidden assets); [WP-005](WP-005-permission-design.md) R8 (collections over visible objects only) and the `reports.export` permission |
| Status | **Proposal for PO design review. Not approved.** No product code, schema, migration, API, dependency, real data or network activity was added. WP-011 completion and PO design review precede implementation. |
| Evidence | [wp-012-evidence/](wp-012-evidence/README.md): reference model `inventory_model.py` on the WP-011 model, 60 hand-written cases `inventory_cases.py`, checker `check_cases.py` ([generated matrix](wp-012-evidence/case-matrix.md), [log](wp-012-evidence/logs/check-cases.txt)) |

## 1. Scope

In: the file formats, limits and parsing of a domain import; per-row validation and the error
report; duplicate handling within a file and against the inventory; batch semantics for a mix
of valid and invalid rows; search, filters, counts, facets, detail and export over the actor's
authorised assets; spreadsheet-safe output; that none of these grants assessment authorisation.

Out: discovery connectors (AST-004/005), import of responsible persons, classifications or
lifecycle states other than managed, asynchronous jobs for large files, the API shape, the UI,
the schema and storage of reports, update of existing assets by import ("upsert", section 7
I-4), and anything that would run a check against an imported name.

## 2. Model

Every import row becomes a WP-011 registration (`op_register`) by the importing actor, followed
by tag and criticality operations on the new asset; nothing bypasses the WP-011 rules. Search,
filter, count, facets and export are computed over `visible(actor, asset)` of the WP-011 model,
which already gives the F-078 single lookup (a missing and a hidden asset answer alike).

| Element | Proposal |
|---|---|
| CSV | RFC 4180, UTF-8, optional byte order mark, CRLF or LF; header row required; columns `name` (required), `namespace`, `group`, `tags` (space-separated), `criticality`; column names lower case and unique |
| JSON | `{"format": "aegis.domains.v1", "domains": [{"name": ..., "group": ..., "tags": [...], ...}]}`; same fields; `tags` a string array; no byte order mark (RFC 8259) |
| Modes | `preview`, `atomic` (proposed default), `valid-only` |
| Report | one line per data row: row number, outcome code, field name, new asset id when applied; never the submitted value |
| Views | search (substring of name or display), filters (group, tag, state, criticality), count, group facets, detail, export (CSV) |

## 3. Limits (F1)

Checked before any row is validated. A violation refuses the whole file with one error code
and no row results; nothing is written.

| Limit | Proposed value | Error | Cases |
|---|---|---|---|
| File size | 1 MiB (1,048,576 bytes) | `file-too-large` | IM-08, IM-09 |
| Data rows | 5,000 | `too-many-rows` | IM-10, IM-11 |
| Encoding | strict UTF-8, no NUL | `encoding` | IM-06, IM-07 |
| CSV syntax | strict RFC 4180 quoting | `malformed-csv` | IM-05 |
| CSV header | present; known, unique columns; `name` present | `missing-header`, `unknown-column`, `duplicate-column`, `missing-name-column` | IM-02 to IM-04, IM-12 |
| JSON syntax | valid JSON object, no duplicate keys, nesting depth ≤ 4 | `malformed-json`, `duplicate-key`, `too-deep` | IJ-02, IJ-06 to IJ-08 |
| JSON format tag | `aegis.domains.v1` | `unsupported-format` | IJ-03 |
| Cell | 1,024 characters (row error) | `value-too-long` | IM-09, IR-14 |
| Tags per row | 16 (row error) | `too-many-tags` | IR-14 |
| Export rows | 10,000 per request, otherwise refused as a whole (no silent truncation) | `export-too-large` | EX-05 |

An unknown column refuses the file rather than being ignored, so that a misspelt `goup` never
imports assets without their group (mutation `ignore_unknown_column`). An unknown field inside
one JSON row is a row error (IJ-04). A header-only file is an empty, successful import (IM-13).
The limits are proposals sized for 1,000-domain organisations (WP-005 DEC-030-f) with headroom;
section 7 I-2.

## 4. Rules

### 4.1 Per-row validation (R1, R2)

Every data row gets exactly one outcome, checked in this order, and the first failure wins:
structural (`column-count`, `unknown-field`, `invalid-type`), authority (`permission-denied`
without `domains.manage`), cell length, group (4.2), tags (`invalid-tag`, `too-many-tags`),
criticality (`invalid-criticality`), the WP-011 name rules (normalisation classes such as
`empty-label` or `invalid-label`, `unknown-namespace`, `namespace-unsupported`,
`confirmation-required`), then existence (4.3). Valid outcomes are `ok`, `duplicate` and
`duplicate-in-file`; all others are errors.

Mixed-script names keep DEC-061 W-3: a row is `confirmation-required` unless the importer
confirmed its A-label in the preview step (IR-11, IR-12). Discovery-only names are not adopted
by import (`asset-discovered`, IR-08); adoption stays the explicit WP-011 transition.

The report never echoes a submitted value: a name such as `=HYPERLINK(...)` is reported as row 1,
`invalid-label`, field `name` (IR-16). This removes reflected content from the report and its CSV
download; the importer has the original file.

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
| Name of an existing asset the importer can see | `duplicate` (informational) | none; attributes in the file are **not** applied (IR-06) |
| Name of an existing asset the importer cannot see | `name-unavailable` (error; WP-011 / DEC-061: no id, group or state) | none (IR-07) |
| Name of an existing discovered, third-party, archived or excluded asset the importer can see | `asset-<state>` (error) | none (IR-08) |
| Same identity as an earlier row, identical attributes | `duplicate-in-file` (informational) | the earlier row only (IR-09, IR-10) |
| Same identity as an earlier row, different attributes | `conflicting-duplicate` (error) | none for this row (IR-09) |

Identity is the WP-011 key (namespace, A-label): case, one trailing root dot and U-label versus
A-label do not make a different identity (IR-09, IR-10).

### 4.4 Batch semantics (R5)

| Mode | Valid rows | Rows with errors | Status |
|---|---|---|---|
| `preview` | reported, not written | reported | `preview`; nothing changes (IR-03) |
| `atomic` (proposed default) | written only if no row has an error | reported | `applied`, or `not-applied` with nothing written (IR-01) |
| `valid-only` | written | reported and skipped | `applied` with the number written (IR-02) |

The recommended flow is preview then atomic. Each applied row emits the WP-011
`asset.registered` event with the importer as actor; the import emits one `import.completed`
event with counts only. One import is one transaction: a concurrent registration of the same
name is resolved by the unique identity constraint (WP-011 section 6), and the losing row is
reported, not retried.

### 4.5 No expansion of active scope (R6, AST-014, SEC-013)

Import creates `managed` assets only and never sets assessment authorisation, whatever the file
contains; there is no column for state or authorisation, and `authorised` stays false for every
new asset in every one of the 2,304 import runs of the property check (IR-15, mutation
`import_authorises`). Search and export are read-only and start nothing.

### 4.6 Search, filters, counts, facets and detail (V1)

- Results, counts and facets are computed over the actor's visible assets only (WP-005 R8);
  a hidden asset is never counted (VS-09, VS-10) and facets list only the actor's visible
  groups (VS-11, VS-12).
- A filter naming an absent group and one naming a group the actor cannot see return the same
  empty result (VS-06, VS-07); searching the exact name of a hidden asset returns the same empty
  result as an absent name (VS-05). Detail of a hidden asset and of a missing id give the same
  `not-found` (VS-13, VS-14).
- Archived and excluded assets are listed only with the explicit state filter (DEC-061 W-9;
  VS-01, VS-02); visibility applies either way.
- Tags filter; they never grant visibility (WP-011 section 4.4; VS-08).

### 4.7 Export (V2, V3)

- Export needs `reports.export` in addition to `domains.view`, and both must cover the asset
  (WP-005 all-of rule). A viewer without export is refused (EX-02); an actor who can view GA and
  GB but export only GA exports GA assets and a shared GA+GB asset, not a GB-only asset (EX-03).
- The export contains exactly the filtered visible result; the `groups` column lists only groups
  visible to the actor, so a shared asset does not reveal its other groups (EX-01).
- Spreadsheet safety: every cell that begins with `=`, `+`, `-`, `@`, TAB or CR is prefixed
  with an apostrophe, and every cell is quoted (RFC 4180, CRLF). Import rules already refuse
  such names and tags, so the escape is defence in depth for values from other paths (EX-06
  injects them directly into the model state). The same applies to the import report.
- Columns: id, name (A-label), display (U-label), state, groups, tags, criticality.

## 5. Verification (offline)

`check_cases.py` (standard library, Python 3.10+, about 17 s) checks:

- 60 hand-written cases against the model: file level CSV 14 (IM), JSON 8 (IJ), rows and batches
  16 (IR), search, filter, count, facets and detail 15 (VS), export 7 (EX). Every expectation
  matched; refused and preview imports and every view left the model unchanged.
- Traceability: AST-002 38 cases, AST-015 20, SEC-006 22, AST-014 3, SEC-013 1 (plus the
  import property below for every run).
- Properties, exhaustive over the synthetic world:
  - V: 7 actors × 200 filter combinations (1,400 views): results ⊆ visible; count = number of
    results; facets ⊆ visible groups; export rows visible and export-covered with visible groups
    only; an invisible group filter empty; no state change.
  - H and G: for every actor, a hidden asset's exact name and detail answer like an absent name
    and a missing id; on import, every group the actor cannot see answers like an absent group.
  - I: every subset of an 8-row pool (256) × 3 modes × 3 actors = 2,304 import runs: one report
    row per input row; preview and failing atomic batches change nothing; otherwise exactly the
    `ok` rows become new managed, unauthorised assets and existing assets are untouched; the
    report never contains a submitted value.
  - S: every exported cell is spreadsheet-safe.
- 19 weakened rules, each detected (by cases and, for 13 of them, also by the properties alone).
- Determinism: the matrix is identical under `PYTHONHASHSEED` 0 and 1, and the committed
  matrix is current.

Limits: the model is a specification aid. It has no persistence, transactions, concurrency,
streaming parser, performance measurement or real IDNA tables (WP-011 limits apply). The
1,000-domain performance evidence of DEC-030-f and API tests against PostgreSQL are
implementation-time evidence.

## 6. Requirement trace

| Requirement | Test intent | Design | Cases and properties |
|---|---|---|---|
| AST-002 | mixed valid/invalid batch | sections 3, 4.1 to 4.4 | IM-01 to IM-14, IJ-01 to IJ-08, IR-01 to IR-16; property I |
| AST-015 | scope enforced in search and export | sections 4.6, 4.7 | VS-01 to VS-15, EX-01 to EX-07; properties V, S |
| SEC-006 | negative authorisation matrix (list, detail, search, export, aggregate) | sections 4.2, 4.3, 4.6, 4.7 | 22 cases; properties V, H, G |
| AST-014, SEC-013 | no expansion of active scope | section 4.5 | IR-08, IR-11, IR-12, IR-15; property I |

## 7. Decisions requested

| ID | Question | DEV proposal |
|---|---|---|
| I-1 | Default batch mode | `atomic`, with `preview` first in the UI; `valid-only` an explicit choice |
| I-2 | Limits | 1 MiB, 5,000 rows, 1,024 characters per cell, 16 tags, 10,000 export rows; larger imports wait for a job design |
| I-3 | Bulk name availability: `name-unavailable` per row lets a group manager test up to 5,000 names per file for existence elsewhere in the organisation (DEC-061 asks to review this exposure before API approval) | Keep the WP-011 answer for v0.2 (no id, group or state), count `name-unavailable` rows in the `import.completed` event, and decide rate limits with the API review; the alternative (`ok` without effect) would hide the conflict from the importer and is not proposed |
| I-4 | Existing visible asset in the file | `duplicate`, no attribute update; an update mode is a separate later decision |
| I-5 | Export permission | `reports.export` plus `domains.view`, all-of, as in WP-005; the export itself is audited with filter and row count, not content |
| I-6 | Spreadsheet escaping | Apostrophe prefix on `= + - @` TAB CR for export and report CSV; JSON export (if any) unescaped |
| I-7 | Formats | CSV and JSON only (no XLSX: avoids a parser dependency); `aegis.domains.v1` format tag |

## 8. Documentation impact

New: this note and `wp-012-evidence/`. CI runs the check and ruff on the evidence directory.
No change to THIRD_PARTY.md (no dependency), the API, the schema, the installation guide or
operator procedures. On implementation: the operator guide needs the import format, limits and
report codes; the WP-010 index needs AST-002 and AST-015 rows when implementation evidence
exists.
