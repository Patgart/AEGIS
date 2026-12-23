<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-011 asset identity and domain inventory (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261222-PO-026](../../project/AGENT_COORDINATION.md#coord-20261222-po-026--wp-011-asset-identity-discovery) (DEV-075): design note and deterministic synthetic case matrix only |
| Requirements | AST-001, AST-006, AST-007, AST-008, AST-014; anchor SEC-013; hooks to AST-009 (suggested classifications), AST-010 (namespaces and DNS perspectives, v0.4), CORE-010 (perspective on evidence) |
| Status | **Proposal for PO design review. Not approved.** No library, schema, migration, product code, API, network traffic or active check was added. WP-010 formal completion and explicit PO approval precede implementation. |
| Evidence | [wp-011-evidence/](wp-011-evidence/README.md): reference model `asset_model.py`, 70 hand-written cases `cases.py`, checker `check_cases.py` ([generated matrix](wp-011-evidence/case-matrix.md), [log](wp-011-evidence/logs/check-cases.txt)) |

## 1. Scope

In: the identity of a domain asset (stable identifier, normalised name, namespace), duplicate
and IDN handling, how DNS perspectives relate to identity, domain groups and tags, responsible
persons, criticality and classifications, the lifecycle states managed, discovered, external,
archived and excluded, and the audit and access boundaries of each change. Above all, that
none of these grants **assessment authorisation** (AST-014, SEC-013).

Out: import (AST-002, WP-012), discovery connectors (AST-004/005), relationships (AST-012),
monitoring policies (AST-011), the assessment engine and its scope controls (WP-013 and later),
subdomain inventory, the database schema and the API. The WP-005 permission model is used as
designed (bindings, groups, anchors, R1–R15); this note adds no permission to its registry
except the proposed global `scope.authorise` (decision W-6).

## 2. Repository review

There is no domain, group or asset model in the repository (WP-005 section 2: "No domain,
group or asset model yet"). WP-005 defines the anchor interface (a domain anchors to itself)
and the group and membership rules this note relies on (WP-005 section 3.3). Audit events go to
the WP-006 sink when it exists. Identity of persons is the local account of WP-004.

## 3. Model

| Concept | Proposal |
|---|---|
| Asset id | Random UUID assigned once; never derived from the name, never reused, survives every state change. |
| Identity key | (namespace, normalised name), unique over **all** states, archived and excluded included, so that a name never silently gets a second identity. |
| Namespace | `public` (v0.2). `internal:<name>` reserved for AST-010 (v0.4): the key already contains the namespace so that an internal `example.com` and the public one are distinct without later re-keying. |
| Name | Stored as A-labels (ASCII, lower case); the U-label form is kept for display only. |
| Groups | WP-005 domain groups: 0..n per domain; visibility and authority as in WP-005 R6/R11. |
| Tags | Free labels (lower-case, ≤ 63 characters); filtering only, **never** access. |
| Responsible persons | References to local accounts with a role (`technical`, `business`); no copies of names or mail addresses. |
| Criticality | Unset or one of `low`, `medium`, `high`, `critical`. |
| Classifications | Any of the seven AST-008 values, each `suggested` (with its source) or `confirmed`. Only confirmed values drive applicability. |
| Lifecycle | `managed`, `discovered`, `external`, `archived`, `excluded` (section 4.7). |
| Assessment authorisation | A **separate** grant per asset, held outside the lifecycle; only for managed assets (section 4.8). |
| Observations | Carry their DNS perspective (resolver or vantage point); never part of identity. |

## 4. Rules

### 4.1 Normalisation (I2, AST-001)

1. Outer spaces and tabs are removed; inner whitespace is refused.
2. One trailing root dot is removed (`example.com.` = `example.com`); a second is an empty label.
3. At least two labels; an all-numeric name (IP literal) is refused.
4. ASCII labels: lower case; LDH (letters, digits, hyphen, not at the ends), 1–63 octets, and
   `--` in positions 3–4 only as a valid `xn--` A-label. Underscore labels (`_dmarc`) are record
   names, not registrable domains.
5. Non-ASCII labels: Unicode NFC, lower case, then Punycode with the `xn--` prefix. Only letters,
   combining marks (not first), decimal digits and hyphen are accepted. Invisible format
   characters (soft hyphen, joiners) are **refused**, not mapped away as UTS #46 would (W-2).
   `ß` stays `ß` (IDNA 2008), so `straße` and `strasse` are two identities (W-1).
6. A-label input must round-trip (decode, normalise, re-encode to the same text); otherwise
   `invalid-a-label`.
7. The whole name is at most 253 octets in A-label form.

The model implements this with the Python standard library (`unicodedata`, the `punycode`
codec). It approximates but does **not** implement the IDNA 2008 validity tables (RFC 5892),
contextual rules (CONTEXTJ/CONTEXTO) or bidi rules (RFC 5893). The product needs a maintained
IDNA 2008 implementation; choosing one is a dependency decision (W-1), not taken here.

### 4.2 Look-alikes (I3)

A label mixing scripts (for example Latin `p` with Cyrillic `а`) is accepted with the warning
`mixed-script` and stays a separate identity (ID-07). Merging by visual skeleton would hide a
real, possibly hostile, registration. Whether the warning needs an explicit confirmation is W-3.

### 4.3 Duplicates (I4)

A name that already exists resolves to its identity. For a managed asset the actor can see,
the answer is `duplicate` with the existing id and no change (ID-02, ID-04, ID-06). For any other
state the explicit transition is required (`asset-discovered`, `asset-archived`,
`asset-excluded`: ID-21 to ID-23), so registration never silently adopts, restores or
un-excludes. An actor who cannot see the existing asset gets only `name-unavailable`: no id,
state, group or person (ID-20). Uniqueness necessarily reveals that a name is taken; nothing
else leaks.

### 4.4 Groups and tags (G1, AST-006)

As WP-005 section 3.3: adding a domain to a group needs `domains.manage` authority over that
group and visibility of the domain (GR-03 to GR-05); a group manager registers only into one of
its groups (GR-01, GR-02); removing the last group leaves the domain to organisation scope
(GR-07). Tags never affect access (GR-06). Every change is audited (`asset.group_added`,
`asset.group_removed`, `asset.tag_added`); an idempotent repeat is `no-change` without an event
(GR-09).

### 4.5 Responsible persons (P1, AST-007)

An assignment names an active local account and a role; unknown or inactive accounts and free
text (for example a mail address) are refused (RP-02, RP-03). Assignment grants **no**
visibility or permission (RP-01). A later deactivation keeps the assignment, shown as inactive
(RP-04), so that ownership gaps are visible. Assign and remove are audited with the account id
only (RP-01, RP-07).

### 4.6 Criticality and classifications (C1, AST-008, AST-009)

Suggestions (with their source, for example a DNS heuristic) never drive applicability
(CL-01); confirmation by a `domains.manage` holder does (CL-02, CL-07); dismissal removes a
suggestion (CL-08). Confirmed pairs that contradict each other are refused (CL-03):
`sending`/`receiving-only`, `sending`/`non-mail/parked`, `receiving-only`/`non-mail/parked`,
`internal`/`external` (W-4). The classification `external` is **not** the lifecycle state
`external` and changes neither lifecycle nor authorisation (CL-09; naming is W-5).

### 4.7 Lifecycle (L1, AST-014)

| From → to | Event | Who | Authorisation effect |
|---|---|---|---|
| discovered → managed (adopt) | `asset.adopted` | `domains.manage` covering the asset (ungrouped: organisation scope) | none: stays unauthorised (LC-02) |
| discovered → external | `asset.marked_external` | same | none |
| discovered → excluded | `asset.excluded` | organisation scope | none |
| external → managed (claim) | `asset.adopted` | `domains.manage` | none (LC-14): ownership is not authorisation |
| external → excluded | `asset.excluded` | organisation scope | none |
| managed → archived | `asset.archived` | `domains.manage` | **revoked** (LC-06) |
| managed → external (hand over) | `asset.marked_external` | `domains.manage` | **revoked** (LC-13) |
| managed → excluded | `asset.excluded` | organisation scope | **revoked** (LC-08) |
| archived → managed (restore) | `asset.restored` | `domains.manage` | none: not restored (LC-07) |
| archived → excluded | `asset.excluded` | organisation scope | none |
| excluded → discovered (lift) | `asset.exclusion_lifted` | organisation scope | none (LC-12) |

Every other transition is `transition-not-allowed` (LC-09, LC-15). Archived and excluded assets
are read-only (GR-08) and not observed (DP-02, LC-18). Exclusion keeps the identity so that
rediscovery only adds provenance and never re-adds the asset (LC-11). Discovered assets are
ungrouped and therefore visible only at organisation scope until adopted (LC-01, LC-16).
Passive observation (public DNS queries the platform makes anyway) is allowed for managed,
discovered and external assets; it is not assessment (DP-03).

### 4.8 Assessment authorisation (L2, SEC-013)

Authorisation is its own operation (`assessment.authorised`), allowed only for a managed asset
(LC-05) and only to an organisation-scope holder of the proposed global permission
`scope.authorise` (LC-03, LC-04; W-6). Leaving `managed` revokes it; nothing restores it
implicitly. **No lifecycle transition, registration, discovery, observation, group, tag,
person, criticality or classification change ever sets it.** The checker explores every
sequence of up to four such operations by two actors from a managed and a discovered start
(1,205 distinct states, 38,560 operations): no operation other than `authorise` raised
authorisation, and no asset was authorised outside `managed`. With the rule weakened (adopt or
restore authorises; leaving managed keeps it) the same exploration reports 692 and 1,749
violations. Windows, rate limits and kill switches of active assessment (AGENTS.md section 8)
belong to the assessment design and are not modelled here.

### 4.9 DNS perspective (D1, AST-010 hook)

Observations are stored per perspective; differing answers stay separate and never change the
identity (DP-01). The namespace in the identity key and the perspective on each observation are
the two hooks AST-010 and DNS-006 need in v0.4.

## 5. Audit and access boundaries

| Operation | Capability | Visibility needed | Audit event | Refusals |
|---|---|---|---|---|
| Register | `domains.manage` (group managers into one of their groups) | — | `asset.registered` | `permission-denied`, `group-required`, `unknown-namespace`, normalisation classes, `name-unavailable`, `asset-<state>` |
| Discover (system job) | — | — | `asset.discovered` or `asset.provenance_added` | normalisation classes |
| Transition | `domains.manage` covering the asset; exclusion and lifting at organisation scope | yes | per section 4.7 | `not-found`, `permission-denied`, `transition-not-allowed` |
| Authorise | `scope.authorise` at organisation scope (proposed) | yes | `assessment.authorised` | `not-found`, `permission-denied`, `not-managed` |
| Group add/remove | `domains.manage` over the asset and the target group | yes | `asset.group_added` / `_removed` | `not-found`, `permission-denied`, `unknown-group`, `asset-<frozen state>` |
| Tag, criticality, classification confirm/dismiss, responsible assign/remove | `domains.manage` covering the asset | yes | `asset.tag_added`, `asset.criticality_changed`, `asset.classification_*`, `asset.responsible_*` | `not-found`, `permission-denied`, value refusals, `asset-<frozen state>` |
| Suggest classification (system) | — | — | `asset.classification_suggested` | `invalid-classification`, frozen state |

Ordering follows WP-005: capability (403) before visibility (404) for creation; for an existing
object the invisible case answers `not-found` like a missing one. A refusal changes nothing and
emits no asset event (checked for every case); security-relevant denials are logged by the
WP-006 sink, not modelled here. Every mutation needs the WP-005 R13 fresh second factor in the
product; the model does not repeat that rule.

## 6. Case matrix and verification

[`check_cases.py`](wp-011-evidence/check_cases.py) (standard library) checks:

- 70 hand-written cases against the model: identity and normalisation 24, DNS perspective 3,
  groups and tags 9, responsible persons 7, criticality and classification 9, lifecycle and
  authorisation 18. Every expectation matched; every refusal left the model unchanged.
- Traceability: AST-001 25 cases, AST-006 16, AST-007 7, AST-008 8, AST-014 21, SEC-013 16,
  AST-009 3, AST-010 2.
- The exhaustive authorisation property (section 4.8).
- 18 weakened rules, each detected: authorisation set on adopt/restore, kept on leaving
  managed, granted by a group-scoped holder; rediscovery lifting an exclusion; registration
  overriding a state; IDNA 2003 `ß` folding; root dot, whitespace, invisible characters,
  hyphens 3–4; namespace ignored; duplicate details leaked; membership without target
  authority; tags or responsible persons granting visibility; suggestions applying; conflicts
  ignored; perspectives merged.

Limits: the model is a specification aid, not an implementation; it has no persistence,
concurrency (two simultaneous registrations of one name must be resolved by a unique
constraint), performance or real IDNA tables. Fixtures use reserved names only.

## 7. Open decisions

| ID | Decision | DEV recommendation |
|---|---|---|
| W-1 | IDNA 2008 implementation for the product (dependency decision, AGENTS.md section 6) and the UTS #46 profile | Non-transitional processing, no mapping of disallowed or invisible characters; library chosen with a licence and maintenance review |
| W-2 | Refuse or map invisible format characters | Refuse (ID-16): unusual in genuine input, common in deception |
| W-3 | Mixed-script names: warning only, or warning plus explicit confirmation | Warning plus confirmation at registration; never a merge |
| W-4 | Conflicting classification pairs | The four pairs in section 4.6; PO to confirm whether `defensive` implies `non-mail/parked` |
| W-5 | Name clash: classification `external` versus lifecycle `external` | Rename the lifecycle state to `third-party` in the product vocabulary, or the classification to `externally-hosted`; PO terminology decision |
| W-6 | Permission that grants assessment authorisation | New global `scope.authorise` at organisation scope with second factor, outside every built-in role except platform and security administrator (WP-005 registry change, needs PO approval) |
| W-7 | Who may exclude or lift an exclusion | Organisation scope only (affects discovery for everyone) |
| W-8 | Single-label and internal names in v0.2 | Refuse until AST-010 (v0.4); namespace already in the key |
| W-9 | Archived and excluded visibility in default lists | Hidden by default, shown with an explicit filter; scope rules unchanged |
