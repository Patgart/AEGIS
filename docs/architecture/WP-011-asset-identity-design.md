<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-011 asset identity and domain inventory (offline design note)

| Field | Value |
|---|---|
| Assignment | [COORD-20261222-PO-026](../../project/AGENT_COORDINATION.md#coord-20261222-po-026--wp-011-asset-identity-discovery) (DEV-075): design note and deterministic synthetic case matrix only. Revision 2: [COORD-20261223-PO-003](../../project/AGENT_COORDINATION.md#coord-20261223-po-003--wp-009-and-wp-011-offline-corrections) (DEV-078): F-078 and the DEC-061 decisions. Revision 3: [COORD-20261223-PO-013](../../project/AGENT_COORDINATION.md#coord-20261223-po-013--offline-model-corrections) (DEV-085): DEC-064 I-3b, I-3c and I-8 (uniform refusal of scoped registration) |
| Requirements | AST-001, AST-006, AST-007, AST-008, AST-014; anchor SEC-013; hooks to AST-009 (suggested classifications), AST-010 (namespaces and DNS perspectives, v0.4), CORE-010 (perspective on evidence) |
| Status | **Proposal for PO design review. Not approved.** DEC-061 decided W-1 to W-9 for offline design only; this revision applies them (section 7). No library, schema, migration, product code, API, network traffic or active check was added. WP-010 formal completion and explicit PO approval precede implementation. |
| Evidence | [wp-011-evidence/](wp-011-evidence/README.md): reference model `asset_model.py`, 93 hand-written cases `cases.py`, checker `check_cases.py` ([generated matrix](wp-011-evidence/case-matrix.md), [log](wp-011-evidence/logs/check-cases.txt)) |

## 1. Scope

In: the identity of a domain asset (stable identifier, normalised name, namespace), duplicate
and IDN handling, how DNS perspectives relate to identity, domain groups and tags, responsible
persons, criticality and classifications, the lifecycle states managed, discovered, third-party
(AST-014 "external", W-5), archived and excluded, and the audit and access boundaries of each change. Above all, that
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
| Namespace | `public` only in v0.2; registration and discovery of any other configured namespace are refused `namespace-unsupported` (DEC-061 W-8, ID-28, ID-29). `internal:<name>` waits for AST-010 (v0.4): the key already contains the namespace so that an internal `example.com` and the public one are distinct without later re-keying (ID-18 runs the model in a v0.4 profile). The `internal` classification is separate from the namespace. |
| Name | Stored as A-labels (ASCII, lower case); the U-label form is kept for display only. |
| Groups | WP-005 domain groups: 0..n per domain; visibility and authority as in WP-005 R6/R11. |
| Tags | Free labels (lower-case, ≤ 63 characters); filtering only, **never** access. |
| Responsible persons | References to local accounts with a role (`technical`, `business`); no copies of names or mail addresses. |
| Criticality | Unset or one of `low`, `medium`, `high`, `critical`. |
| Classifications | Any of the seven AST-008 values, each `suggested` (with its source) or `confirmed`. Only confirmed values drive applicability. |
| Lifecycle | `managed`, `discovered`, `third-party`, `archived`, `excluded` (section 4.7). `third-party` is the AST-014 state "external" under its own label (DEC-061 W-5), so it cannot be confused with the classification `external`. |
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

**DEC-061 W-1/W-2:** non-transitional processing, strict validity and round-trip checks;
invisible format characters are rejected **before** any mapping (ID-16). Adopting a maintained
IDNA 2008 library needs a reviewed library, version, licence and conformance evidence first;
the model's synthetic codec is not sufficient for production.

The model implements this with the Python standard library (`unicodedata`, the `punycode`
codec). It approximates but does **not** implement the IDNA 2008 validity tables (RFC 5892),
contextual rules (CONTEXTJ/CONTEXTO) or bidi rules (RFC 5893). The product needs a maintained
IDNA 2008 implementation; choosing one is a dependency decision (W-1), not taken here.

### 4.2 Look-alikes (I3)

A label mixing scripts (for example Latin `p` with Cyrillic `а`) stays a separate identity and
is never merged by resemblance: merging by visual skeleton would hide a real, possibly hostile,
registration. **DEC-061 W-3:** manual registration answers `confirmation-required` with the
warning `mixed-script` and the A-label (the display shows Unicode and ASCII forms) and stores
nothing (ID-25); only a repeated request with explicit confirmation registers it (ID-07). The
confirmation is asked before any lookup, so it reveals nothing about an existing name (ID-26).
Discovery never confirms: a discovered mixed-script name stays `discovered` with the warning
(ID-27).

### 4.3 Duplicates (I4)

A name that already exists resolves to its identity. For a managed asset the actor can see,
the answer is `duplicate` with the existing id and no change (ID-02, ID-04, ID-06). For any other
state the explicit transition is required (`asset-discovered`, `asset-archived`,
`asset-excluded`: ID-21 to ID-23), so registration never silently adopts, restores or
un-excludes. Since DEC-064 only an actor with organisation-wide view and manage registers, and
such an actor sees every asset, so `name-unavailable` no longer arises for any caller of the
model; the branch stays as defence in depth.

**Scoped registration refused before lookup (DEC-064 I-3b, I-3c, I-8; PO-013).** DEC-064
supersedes the DEC-063 review option. Registration needs organisation-wide `domains.view` and
`domains.manage`. Any other actor is refused with `permission-denied` immediately after the
capability check, before the name is validated, normalised, confirmed or looked up:
- an absent name (RG-01), a name hidden in another group (RG-02, ID-20), the actor's own
  visible asset (RG-03), an invalid name (RG-04), a mixed-script name (ID-26) and a missing group
  (GR-02) all get the same answer, with no event and no change;
- scoped management of visible existing assets is unchanged (RG-05, the GR, RP, CL and LC
  cases);
- there is no review queue, reviewer role or retention of submissions.

Property "scoped registration" checks 480 requests: the three actors with a manage binding but
without organisation-wide view and manage; ten starting states (no asset, or `h.example`
managed, archived or excluded in GA, GB or GC); four names (absent, the existing one, an
invalid one, a confirmed mixed-script one); four group arguments (none, GA, GB, GC). Every
answer is `permission-denied` with no event and no change. Mutation
`scoped_registration` restores the DEV-078/DEV-081 path (scoped direct registration with
`name-unavailable`) and is detected by ID-20 and by the property (280 violations alone).
Before and after for the PO's single-name case: [WP-012 `po013_probe.py`](wp-012-evidence/po013_probe.py)
([before](wp-012-evidence/logs/po013-probe-before.txt), [after](wp-012-evidence/logs/po013-probe.txt)):
a hidden name answered `name-unavailable` and an absent one `ok`; both now answer
`permission-denied`.

### 4.4 Groups and tags (G1, AST-006)

As WP-005 section 3.3: adding a domain to a group needs `domains.manage` authority over that
group and visibility of the domain (GR-03 to GR-05); registration is organisation-wide only
(GR-01, GR-02, section 4.3); removing the last group leaves the domain to organisation scope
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
`internal`/`external` (W-4, accepted by DEC-061). `defensive` does not imply `non-mail/parked`
and conflicts with nothing (CL-10). The classification `external` is **not** the lifecycle
state `third-party` and changes neither lifecycle nor authorisation (CL-09, CL-11; DEC-061 W-5).

### 4.7 Lifecycle (L1, AST-014)

| From → to | Event | Who | Authorisation effect |
|---|---|---|---|
| discovered → managed (adopt) | `asset.adopted` | `domains.manage` covering the asset (ungrouped: organisation scope) | none: stays unauthorised (LC-02) |
| discovered → third-party | `asset.marked_third_party` | same | none |
| discovered → excluded | `asset.excluded` | organisation scope | none |
| third-party → managed (claim) | `asset.adopted` | `domains.manage` | none (LC-14): ownership is not authorisation |
| third-party → excluded | `asset.excluded` | organisation scope | none |
| managed → archived | `asset.archived` | `domains.manage` | **revoked** (LC-06) |
| managed → third-party (hand over) | `asset.marked_third_party` | `domains.manage` | **revoked** (LC-13) |
| managed → excluded | `asset.excluded` | organisation scope | **revoked** (LC-08) |
| archived → managed (restore) | `asset.restored` | `domains.manage` | none: not restored (LC-07) |
| archived → excluded | `asset.excluded` | organisation scope | none |
| excluded → discovered (lift) | `asset.exclusion_lifted` | organisation scope | none (LC-12) |

Every other transition is `transition-not-allowed` (LC-09, LC-15). Archived and excluded assets
are read-only (GR-08) and not observed (DP-02, LC-18). Exclusion keeps the identity so that
rediscovery only adds provenance and never re-adds the asset (LC-11). Discovered assets are
ungrouped and therefore visible only at organisation scope until adopted (LC-01, LC-16).
Passive observation (public DNS queries the platform makes anyway) is allowed for managed,
discovered and third-party assets; it is not assessment (DP-03). **DEC-061 W-7:** exclusion and
its lifting are organisation-level decisions and audited as such; lifting never restores
revoked authority (LC-12, LC-21). **W-9:** lists hide archived and excluded assets by default;
an explicit filter shows them, and the filter never widens visibility (LS-01, LS-02).

### 4.8 Assessment authorisation (L2, SEC-013)

Authorisation is its own operation (`assessment.authorised`), allowed only for a managed asset
(LC-05) and only to an organisation-scope holder of the global permission `scope.authorise`
(LC-03, LC-04). **DEC-061 W-6** approves that permission in design only: organisation-wide
defaults for the platform and security administrator roles, never through a group binding or a
service token (LC-20), and only with a fresh second factor under WP-005 R13
(`reauthentication-required`, LC-19). The WP-005 registry proposal carries it
([permission_model.py](wp-005-evidence/permission_model.py): GLOBAL, security administrator;
GLB-05, GLB-06, VAL-40). The permission alone grants no target access: explicit bounded
authorisation and central enforcement still apply. Leaving `managed` revokes it; nothing restores it
implicitly. **No lifecycle transition, registration, discovery, observation, group, tag,
person, criticality or classification change ever sets it.** The checker explores every
sequence of up to four such operations by two actors from a managed and a discovered start
(1,153 distinct states, 36,896 operations): no operation other than `authorise` raised
authorisation, and no asset was authorised outside `managed`. With the rule weakened (adopt or
restore authorises; leaving managed keeps it) the same exploration reports 664 and 1,739
violations. Correction: DEV-075 reported 1,205 states, 38,560 operations and 692/1,749; the
exploration keyed states by the text of Python sets, whose order follows string hash
randomisation, so equal states could count twice and the totals varied between runs. States
are now keyed in a canonical order and the counts are the same for every hash seed. Windows, rate limits and kill switches of active assessment (AGENTS.md section 8)
belong to the assessment design and are not modelled here.

### 4.9 DNS perspective (D1, AST-010 hook)

Observations are stored per perspective; differing answers stay separate and never change the
identity (DP-01). The namespace in the identity key and the perspective on each observation are
the two hooks AST-010 and DNS-006 need in v0.4.

## 5. Audit and access boundaries

| Operation | Capability (checked first) | Visibility needed | Audit event | Refusals |
|---|---|---|---|---|
| Register | organisation-wide `domains.view` and `domains.manage` (DEC-064); anyone else is refused before any input check | — | `asset.registered` | `permission-denied` (first), `unknown-namespace`, `namespace-unsupported`, normalisation classes, `confirmation-required` (mixed script, no event), `asset-<state>` |
| Discover (system job) | — | — | `asset.discovered` or `asset.provenance_added` | `namespace-unsupported`, normalisation classes |
| Transition | `domains.manage`; exclusion and lifting at organisation scope | yes | per section 4.7 | `permission-denied`, `not-found`, `transition-not-allowed` |
| Authorise | `scope.authorise` at organisation scope, user session with a fresh second factor, never a service token | yes | `assessment.authorised` | `permission-denied`, `not-found`, `reauthentication-required`, `not-managed` |
| Group add/remove | `domains.manage` over the asset and the target group | yes | `asset.group_added` / `_removed` | `permission-denied`, `not-found`, `unknown-group`, `asset-<frozen state>` |
| Tag, criticality, classification confirm/dismiss, responsible assign/remove | `domains.manage` covering the asset | yes | `asset.tag_added`, `asset.criticality_changed`, `asset.classification_*`, `asset.responsible_*` | `permission-denied`, `not-found`, value refusals, `asset-<frozen state>` |
| Suggest classification, observe (system) | — | — | `asset.classification_suggested`, `observation.recorded` | `not-found` (unknown id), `invalid-classification`, frozen state |
| List (W-9) | `domains.view` | per asset | — | archived and excluded only with the explicit filter |

**One lookup for every actor-facing operation (F-078).** All operations on an existing asset go
through a single lookup in this order: (1) capability: the actor holds the operation's
permission in some binding, otherwise `permission-denied`, whatever the id; (2) the asset exists
**and** is visible to the actor, otherwise `not-found` with no id, name, state, group or event,
the same answer for a missing and a hidden asset; (3) authority over the asset and any target
group (`permission-denied` only for an asset the actor can already see). DEV-075 looked the asset
up before handling absence: a missing id raised `KeyError` in transition, authorise and every
attribute change, while a hidden one answered `not-found` (F-078). System jobs (suggest,
observe) refuse an unknown id with `not-found` instead of failing. This is WP-005's revision 5
order (403 before 404) applied per operation. A refusal changes nothing and emits no asset
event (checked for every case and every pair below); security-relevant denials are logged by
the WP-006 sink, not modelled here. Every mutation needs the WP-005 R13 fresh second factor in
the product; the model checks it explicitly for authorisation only (W-6).

**Name availability (DEC-061, DEC-064).** Only organisation-wide managers register, and they see
every asset, so registration reveals nothing they cannot already list. A scoped manager is
refused before any lookup (section 4.3). Adding a domain to a group needs
management authority over both the existing domain and the target group (GR-03 to GR-05).

## 6. Case matrix and verification

[`check_cases.py`](wp-011-evidence/check_cases.py) (standard library) checks:

- 93 hand-written cases against the model: identity and normalisation 29, DNS perspective 3,
  groups and tags 9, responsible persons 7, criticality and classification 11, lifecycle and
  authorisation 21, lists 2, missing and hidden assets 6, scoped registration 5. Every
  expectation matched; every refusal left the model unchanged.
- Traceability: AST-001 34 cases, AST-006 26, AST-007 7, AST-008 11, AST-014 29, SEC-013 29,
  AST-009 4, AST-010 4.
- The exhaustive authorisation property (section 4.8).
- The missing-versus-hidden property (F-078): for every actor of the model (10), every
  actor-facing operation (14 forms: four transitions, authorise, group add to two groups,
  group remove, tag, assign, unassign, criticality, confirm, dismiss) and an asset hidden from
  that actor in each lifecycle state (in a group no group actor covers, or ungrouped), the
  answer equals the answer for an id that does not exist: 490 pairs, all `not-found` or (no
  capability) `permission-denied`, never an asset id, name or event, never a state change.
- 24 weakened rules, each detected: authorisation set on adopt/restore, kept on leaving
  managed, granted by a group-scoped holder, by a service token or without a fresh second
  factor; rediscovery lifting an exclusion; registration overriding a state; IDNA 2003 `ß`
  folding; root dot, whitespace, invisible characters, hyphens 3–4; namespace ignored;
  duplicate details leaked; mixed script without confirmation; membership without target
  authority; tags or responsible persons granting visibility; suggestions applying; conflicts
  ignored; perspectives merged; archived and excluded in the default list; a missing id
  answering differently (crash) or a hidden one answering `permission-denied`; scoped direct
  registration (DEC-063 path, replacing DEV-078's `leak_duplicate`, whose rule is now
  unreachable). The two F-078 mutations are also caught by the pair property alone (400 and
  200 violations), `scoped_registration` by the scoped-registration property alone (280).
- The scoped-registration property (section 4.3): 480 requests, 0 violations.

Limits: the model is a specification aid, not an implementation; it has no persistence,
concurrency (two simultaneous registrations of one name must be resolved by a unique
constraint), performance or real IDNA tables. Fixtures use reserved names only.

## 7. Decisions

DEC-061 (PO, 2026-12-23, offline design only) decided W-1 to W-9; this revision applies them.

| ID | Decision (DEC-061) | Applied in |
|---|---|---|
| W-1 | Non-transitional IDNA processing, strict validity and round trip; a reviewed maintained library (version, licence, conformance evidence) before adoption; the synthetic codec is insufficient | Section 4.1; no library adopted |
| W-2 | Reject invisible format characters before mapping | Section 4.1, ID-16 |
| W-3 | Mixed-script manual registration: warning plus explicit confirmation; Unicode and ASCII forms displayed; never merged; discovery stays unconfirmed | Section 4.2, ID-07, ID-25 to ID-27 |
| W-4 | The four contradictory pairs; `defensive` does not imply non-mail | Section 4.6, CL-03, CL-10 |
| W-5 | Separate labels: lifecycle `third-party` (AST-014 "external"), classification `external` | Sections 3, 4.6, 4.7; LC-13, CL-11 |
| W-6 | Global `scope.authorise`, organisation-wide defaults for platform and security administrators, fresh second factor, no service token or group grant; WP-005 registry review before wiring; permission alone grants no target access | Section 4.8, LC-03/04/19/20; WP-005 registry proposal (GLB-05, GLB-06, VAL-40) |
| W-7 | Organisation-level authority and audit for exclusion and lifting; revoked authority never restored automatically | Section 4.7, LC-08, LC-12, LC-21 |
| W-8 | Public multi-label names only in v0.2; internal namespaces wait for AST-010 | Section 3, ID-18 (v0.4 profile), ID-28, ID-29 |
| W-9 | Archived and excluded hidden by default; explicit filters still enforce visibility | Section 4.7, LS-01, LS-02 |

DEC-064 (PO, 2026-12-23) decided I-3b, I-3c and I-8: uniform refusal before lookup for scoped
registration, organisation-wide view and manage for creation, no review queue. Applied in
section 4.3 (revision 3).

Still open for the PO: the IDNA library selection (a dependency decision under DEC-056, not taken here);
the wiring of `scope.authorise` after the WP-005 registry and delegation review.
