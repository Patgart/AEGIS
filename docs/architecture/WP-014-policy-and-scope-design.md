<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-014: Policy precedence and active assessment guardrails, decision proposal (DEV-086)

- **Assignment:** [COORD-20261223-PO-014](../../project/AGENT_COORDINATION.md#coord-20261223-po-014--policy-and-scope-discovery), design only (DEC-060, DEC-064).
- **Status:** Proposed. Nothing here is approved; no contract, schema, API or implementation.
- **Requirements:** CORE-002, CORE-003, CORE-008, CORE-009, AST-011; anchors SEC-005, SEC-013.
- **Builds on:** ADR-030 (Proposed, primary policy group), ADR-031 (Confirmed, explicit active
  scope), DEC-032 and the WP-007 outbound rules P1 to P9, DEC-061 W-6 (`scope.authorise`), the
  WP-005 permission rules R3 to R13, WP-011 lifecycle L2, WP-013 result states.
- **Evidence:** [wp-014-evidence](wp-014-evidence/README.md): two reference models, 58 cases,
  5 properties, 25 counterexamples, generated [case matrix](wp-014-evidence/case-matrix.md).
  Synthetic and offline: the resolver, the connection and its reported peer are fixtures; no
  packet is sent.

## 1. Proposal in brief

1. **Effective policy** is computed per domain, check and setting from four layers: platform
   default, organisation assignment, the domain's primary policy group, domain override. The
   most specific layer that sets a value wins. Every value is displayed with its source (layer,
   policy and version) and with the values it suppressed.
2. **Restrictions are floors, not defaults.** Platform restrictions are built in; the
   organisation may tighten them, never loosen them. A write that would go below the effective
   restriction is refused. A value that a later restriction makes too weak stays stored but is
   not applied: the restriction's value is effective, named as the source, and the stored value
   is shown as suppressed. No order of operations can weaken a restriction (property PP1).
3. **Active work is denied by default.** One central guard runs at enqueue, on every scheduler
   tick for queued work, at start and before every network step. It checks, in order: kill
   switch, managed target, explicit authorisation, authorised kind (active or discovery),
   window, per-domain enablement, effective policy, destination.
4. **Destinations follow WP-007:** one resolution per connection, every answer validated, the
   connection pinned to the validated address, the peer the connection reports compared with
   it, redirects only to the same name and port and validated again. Internal ranges only by a
   per-name CIDR grant.
5. **Stops are bounded.** Queued work is dropped on the tick the condition fails. A running step
   is not interrupted by policy but cannot outlast the per-step deadline, so running work stops
   at most `STEP_BOUND` after the condition fails. Stopped work yields WP-013 UNKNOWN
   `assessment-stopped`, never PASS or FAIL.
6. **Discovery never authorises.** Discovered names become `discovered` assets (WP-011) and
   need a separate explicit authorisation after an operator has made them managed.

## 2. Policy resolution (CORE-002, CORE-003, AST-011)

| Rule | Statement | Cases, properties |
|---|---|---|
| P1 layers | platform, organisation, primary group, domain; most specific wins; source = layer, policy, version | PC-01 to PC-04, PC-22, PP1 |
| P2 group conflicts | only the primary policy group applies; without a valid primary the single group with a policy applies; two or more such groups and no primary: no group layer, conflict `primary-unset` shown with the candidates; never merged | PC-05 to PC-08, PP1 |
| P3 restrictions | mandatory check, maximum interval, minimum severity; effective = stricter of platform and organisation | PC-10, PC-15, PP1 |
| P4 write check | policy version, assignment or override below the effective restriction: `restriction-violated`, no change, attempt audited | PC-09 to PC-13, PP2 |
| P5 clamp | a stored value made too weak by a later restriction is suppressed and shown; removing the restriction lets it apply again | PC-14, PC-16, PP1 |
| P6 floors only | a domain may be less strict than the organisation's policy within the restrictions | PC-17 |
| P7 authority | custom policies, organisation assignment: organisation-scope `policies.manage`; group assignment: authority over the named group (WP-005 R11), not over its current members; primary group and override: `policies.manage` covering the domain; restrictions: `settings.manage`; fresh second factor (R13); no service account | PC-18 to PC-20, PC-23 |
| P8 display | needs `domains.view` covering the domain; hidden and missing answer `not-found` alike | PC-21, PC-22 |
| P9 audit | every change, and every refused weakening, recorded | PC-09 |

Built-in policies (`aegis.baseline`, `aegis.strict`) are immutable; custom policies are
versioned and the effective display names the version in force.

## 3. Active scope guard (CORE-008, CORE-009, SEC-005, SEC-013)

| Order | Rule | Refusal | Cases |
|---|---|---|---|
| 1 | global kill switch off (`settings.manage`, fresh second factor) | `kill-switch` | SC-09, SG1 |
| 2 | target known and managed (WP-011) | `unknown-target`, `not-authorised` | SC-03, SC-13 |
| 3 | explicit authorisation for this exact name, not revoked (`scope.authorise`, organisation scope, fresh second factor, user only; DEC-061 W-6) | `not-authorised` | SC-02, SC-08, SC-14 |
| 4 | the job's kind (active, discovery) is authorised; discovery is a separate approval | `kind-not-authorised` | SC-05 |
| 5 | now inside an authorised window | `outside-window` | SC-06, SC-07 |
| 6 | active work enabled for the domain (on: `scope.authorise`; off: any `policies.manage` holder over the domain) | `domain-disabled` | SC-11 |
| 7 | check enabled by the effective policy (section 2) | `check-disabled` | SC-12 |
| 8 | destination (WP-007 P3 to P5): every answer public, or inside this name's own CIDR grant; pinned; reported peer equals the pinned address; redirect https, same name and port, validated again | `sensitive-destination`, `destination-mismatch`, `redirect-scheme`, `redirect-out-of-scope`, `resolution-failed` | SD-01 to SD-12, SC-15 to SC-22 |

CIDR grants (DEC-032): per target name, at most /24 (IPv4) or /64 (IPv6), never containing a
metadata address (SC-17). Audit (S6): grant, revocation, kill switch, enablement, queue,
start, every refusal with the rule and `https://host:port` only (no address, WP-007 P9) and
every stop (SC-23).

**Bounded stop (S5).** Conditions are re-read before each step; queued work is swept on every
tick. In the model one tick is one second and `STEP_BOUND` is 10 seconds. SG1 checks six stop
conditions at every time 0 to 14 for three step profiles, with a queued second job: no step
starts at or after the condition, queued work stops on that tick, running work ends within
`STEP_BOUND` (SC-09, SC-10).

## 4. Evidence and counterexamples

`python3 -I -B docs/architecture/wp-014-evidence/check_wp014.py` (about one minute) reports
58/58 cases as expected, 0 violations in PP1/PP2 (3,615 policy sequences against an independent
oracle), SG1 (270 stop schedules), SG2 (1,085 destination runs over 19 fixture addresses,
rebinding and peer disagreement) and SG3 (15 discovery sets), and detects 25/25 mutations.
Each mutation re-introduces a plausible defect (for example: only a write check, no clamp; the
kill switch only for new jobs; the window checked at start only; the first resolved address
only; no pinning; no peer comparison; a CIDR grant for every name; discovery inheriting
authorisation). The matrix is byte-identical under hash seeds 0 and 1 and under a cp1252
output encoding. [Log](wp-014-evidence/logs/check-wp014.txt).

| Requirement | Positive | Negative | Conflict | Properties |
|---|---|---|---|---|
| CORE-002 | 5 | 3 | 3 | PP1 |
| CORE-003 | 1 | 6 | 2 | PP1, PP2 |
| CORE-008 | 3 | 11 | 0 | SG1 |
| CORE-009 | 3 | 18 | 0 | SG2, SG3 |
| AST-011 | 5 | 4 | 4 | PP1, PP2 |
| SEC-005 | 5 | 16 | 0 | SG2 |
| SEC-013 | 1 | 6 | 0 | SG1, SG3 |

## 5. Decisions returned to the PO (before contracts or implementation)

| ID | Question | DEV recommendation |
|---|---|---|
| D-1 | ADR-030: primary policy group optional with implicit single group and a visible `primary-unset` conflict (modelled), or mandatory whenever a domain is in two groups with policies (membership change refused otherwise) | Modelled behaviour; it never merges and never guesses, and the conflict is visible |
| D-2 | Restrictable fields and owner: mandatory check, maximum interval, minimum severity; `settings.manage` at organisation scope | As modelled; active checks need no restriction because they need authorisation |
| D-3 | Tightening keeps weaker stored values suppressed and shown; loosening lets them apply again (PC-16) | Keep: reversible and auditable; alternative is refusal of the tightening until overrides are removed |
| D-4 | A domain less strict than its organisation policy but within the restrictions (P6) | Allow |
| D-5 | Per-domain active enablement: on needs `scope.authorise`, off any manager of the domain | As modelled |
| D-6 | Stop bound values: scheduler tick and per-step deadline (model 1 s and 10 s) | PO to set; the bound to document is tick plus per-step deadline |
| D-7 | Redirects to another authorised target | Refuse (only the same name and port) |
| D-8 | CIDR grant holder: `scope.authorise` (modelled) or `settings.manage` (DEC-032 "designated organisation administrators"); size limits /24 and /64 | `scope.authorise`, the limits as modelled |
| D-9 | Result of stopped work: WP-013 UNKNOWN `assessment-stopped`; resolution failure and deadline ERROR | As modelled; reason names enter the WP-013 contract |
| D-10 | The effective-policy display names the source group even if the viewer has no view permission over the group's other domains | Show the group name only (no members); confirm |
| D-11 | Windows: absolute intervals (modelled) or recurring windows with a time zone | Absolute intervals first; recurring windows with DST tests before adoption |

## 6. Not modelled

Rate limits and scheduling (CORE-006, WP-015); network-level egress enforcement (WP-007 open
decision 1); durable job state and worker crash (WP-008/015); real resolvers, IPv6 scope IDs
and multi-perspective resolution; recurring windows; the WP-005 authority of group membership
changes (taken as given); user interface. The reference models are specification aids, not
product code.
