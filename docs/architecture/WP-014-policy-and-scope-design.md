<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-014: Policy precedence and active assessment guardrails, decision proposal (DEV-086; revision 2, DEV-087)

- **Assignment:** [COORD-20261223-PO-014](../../project/AGENT_COORDINATION.md#coord-20261223-po-014--policy-and-scope-discovery), design only (DEC-060, DEC-064).
- **Status:** Proposed, revision 2 for [COORD-20261224-PO-002](../../project/AGENT_COORDINATION.md)
  (DEC-065; F-086, F-087, F-088). DEC-065 gave directions D-1 to D-11, recorded in section 5
  against ADR-030 and ADR-031. They are design directions for this offline model, not runtime
  approval: no contract, schema, API or implementation exists or is approved here.
- **Requirements:** CORE-002, CORE-003, CORE-008, CORE-009, AST-011; anchors SEC-005, SEC-013.
- **Builds on:** ADR-030 (Proposed, primary policy group), ADR-031 (Confirmed, explicit active
  scope), DEC-032 and the WP-007 outbound rules P1 to P9, DEC-061 W-6 (`scope.authorise`), the
  WP-005 permission rules R3 to R13, WP-011 lifecycle L2, WP-013 result states.
- **Evidence:** [wp-014-evidence](wp-014-evidence/README.md): two reference models, 72 cases,
  6 properties, 34 counterexamples, generated [case matrix](wp-014-evidence/case-matrix.md),
  PO-002 before and after probe.
  Synthetic and offline: the resolver, the connection and its reported peer are fixtures; no
  packet is sent.

## 1. Proposal in brief

1. **Effective policy** is computed per domain, check and setting from four layers: platform
   default, organisation assignment, the domain's primary policy group, domain override. The
   most specific layer that sets a value wins. Every value is displayed with its source (layer,
   policy and version) and with the values it suppressed.
2. **Restrictions are floors, not defaults.** Platform restrictions are built in; the
   organisation may tighten them within typed platform bounds, never loosen them (D-2). A
   restriction value is validated before anything changes (F-088). A write that would go below
   the effective restriction is refused. A value that a later restriction makes too weak stays
   stored but is not applied: the restriction's value is effective, named as the source, and
   the stored value is shown as suppressed. Loosening needs confirmation after a preview of its
   effects and is audited (D-3). No order of operations can weaken a restriction (property PP1).
   Restrictions never grant assessment authority (SC-33).
3. **Active work is denied by default.** One central guard runs at enqueue, on every scheduler
   tick for queued work, at start, before every network step and before the result is
   committed. It checks, in order: kill switch, managed target, explicit authorisation,
   authorised kind (active or discovery), window, per-domain enablement, effective policy, no
   unresolved policy group conflict (new starts only, D-1), destination.
4. **Destinations follow WP-007:** every step is bound to the approved endpoint
   `https://<target>:443` before anything is resolved (F-086, D-7); one resolution per
   connection, every answer validated, the connection pinned to the validated address, the peer
   the connection reports compared with it, redirects only to exactly the same name and port and
   validated again. Internal ranges only by a canonical per-name CIDR grant inside an approved
   private unicast range (D-8).
5. **Stops are bounded.** Queued work is dropped on the tick the condition fails. A running step
   is not interrupted by policy but cannot outlast the per-step deadline, so running work stops
   at most `STEP_BOUND` after the condition fails. A step holds its worker until its actual end
   (F-087). Stopped work yields WP-013 UNKNOWN `assessment-stopped`, never PASS, FAIL or a
   result; resolution failure and the deadline are ERROR (D-9).
6. **Discovery never authorises.** Discovered names become `discovered` assets (WP-011) and
   need a separate explicit authorisation after an operator has made them managed.

## 2. Policy resolution (CORE-002, CORE-003, AST-011)

| Rule | Statement | Cases, properties |
|---|---|---|
| P1 layers | platform, organisation, primary group, domain; most specific wins; source = layer, policy, version | PC-01 to PC-04, PC-22, PP1 |
| P2 group conflicts | only the primary policy group applies; without a valid primary the single group with a policy applies; two or more such groups and no primary: no group layer, conflict `primary-unset` shown with the candidates; never merged | PC-05 to PC-08, PP1 |
| P3 restrictions | mandatory check, maximum interval, minimum severity; effective = stricter of platform and organisation; values validated before any change: mandatory a boolean, maximum interval one of the allowed intervals (an integer, not a boolean), minimum severity a known severity; a value looser than the platform floor `below-platform-floor`; malformed `invalid-value`, audited without the value, nothing stored (F-088, D-2) | PC-10, PC-15, PC-24, PC-25, PP1, PP2 |
| P3a loosening | removing or loosening an organisation restriction: `confirmation-required` and no change until confirmed; `restriction_effects` previews every changed effective value; the confirmed change is audited with its number of effects (D-3) | PC-16, PP1, PP2 |
| P4 write check | policy version, assignment or override below the effective restriction: `restriction-violated`, no change, attempt audited | PC-09 to PC-13, PP2 |
| P5 clamp | a stored value made too weak by a later restriction is suppressed, retained and shown; a confirmed removal of the restriction lets it apply again | PC-14, PC-16, PC-26, PP1 |
| P6 floors only | a domain may be less strict than the organisation's policy within the restrictions | PC-17 |
| P7 authority | custom policies, organisation assignment: organisation-scope `policies.manage`; group assignment: authority over the named group (WP-005 R11), not over its current members; primary group and override: `policies.manage` covering the domain; restrictions: `settings.manage`; fresh second factor (R13); no service account | PC-18 to PC-20, PC-23 |
| P8 display | needs `domains.view` covering the domain; hidden and missing answer `not-found` alike; a group the viewer cannot view is never named, applied, suppressed, in a conflict or not applied: `group:withheld` and `withheld` (D-10) | PC-21, PC-22, PC-27 |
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
| 7a | at enqueue, in the queue and at start only: no unresolved `primary-unset` conflict for the domain; running work is not cut (D-1) | `group-conflict` | SC-32 |
| 8a | step binding before any resolution (F-086, D-7): a connect step names exactly the job's target; a redirect is exactly `https://<target>/…` or `https://<target>:443/…`, parsed without exceptions; the name resolved is always the job's target | `step-out-of-scope`, `redirect-malformed`, `redirect-scheme`, `redirect-out-of-scope` | SC-19, SC-24 to SC-26 |
| 8b | destination (WP-007 P3 to P5): every answer public, or inside this name's own CIDR grant; pinned; reported peer equals the pinned address | `sensitive-destination`, `destination-mismatch`, `resolution-failed` | SD-01 to SD-12, SC-15 to SC-22, SC-28 |

A refusal at 8a makes no resolution and no connection attempt (SC-24, SC-25 count both), and
its audit record names only the approved endpoint `https://<target>:443`, never the text of
the refused step. Malformed redirects (control characters, spaces, backslashes, an unparsable or
out-of-range port) are `redirect-malformed`; noncanonical spellings of the same name (case,
trailing dot, userinfo, `:0443`) and port 0 are `redirect-out-of-scope`; any scheme spelling
other than `https://` is `redirect-scheme`.

CIDR grants (DEC-032, D-8): per target name by the `scope.authorise` authority, written
canonically, at most /24 (IPv4) or /64 (IPv6), inside an approved private unicast range
(10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, fc00::/7) and never containing a metadata address.
Loopback, link-local, shared, multicast, unspecified, public and translated ranges are platform
hard denials no grant overrides; an answer in them is refused even for a target holding a grant
(SC-17, SC-27, SC-28). Audit (S6): grant, revocation, kill switch, enablement, queue, start,
every refusal with the rule and the approved endpoint only (no address, WP-007 P9), every stop
and every completion (SC-23).

**Bounded stop (S5).** Conditions are re-read before each step and once more when the last step
ends, before the result is committed (D-9): kill switch, revocation, window end, disablement or
asset change during the final step stop the job with UNKNOWN `assessment-stopped` and no
result (SC-30, SC-31). Windows are absolute UTC half-open intervals (D-11): a job whose final
step ends exactly at the window end gets no result. Queued work is swept on every tick. A step
holds its worker until its actual end; an overrunning step holds it until its deadline and the
job stops there with ERROR (F-087, SC-29). Completions are processed in time order (by id
within a tick). In the model one tick is one second and `STEP_BOUND` is 10 seconds (D-6: the
documented stop bound is one tick plus the deadline, 11 seconds, to be confirmed by measured
worst-case evidence before activation). SG1 checks six stop conditions at every time 0 to 14
for four step profiles with a queued second job: no step starts at or after the condition,
queued work stops on that tick, running work ends within `STEP_BOUND`, no result is committed
at or after the condition and the jobs never overlap. SG4 checks capacity for one and two
workers.

## 4. Evidence and counterexamples

`python3 -I -B docs/architecture/wp-014-evidence/check_wp014.py` (about 1.5 minutes) reports
72/72 cases as expected, 0 violations in PP1/PP2 (5,219 policy sequences against an independent
oracle), SG1 (360 stop schedules), SG2 (1,085 destination runs over 19 fixture addresses,
rebinding and peer disagreement), SG3 (15 discovery sets) and SG4 (2,000 capacity schedules),
and detects 34/34 mutations. Each mutation re-introduces a plausible defect (for example: only
a write check, no clamp; the kill switch only for new jobs; the window checked at start only;
the first resolved address only; no pinning; no peer comparison; a CIDR grant for every name;
discovery inheriting authorisation). Nine re-introduce the DEV-086 behaviour PO-002 found or a
DEC-065 direction removed: `step_target_unbound`, `redirect_port_truthy`,
`hard_denials_ignored` (F-086, D-8), `worker_freed_at_deadline`, `no_commit_recheck` (F-087,
D-9), `group_conflict_starts` (D-1), `restrict_unvalidated` (F-088),
`loosen_without_confirmation` (D-3) and `hidden_source_shown` (D-10). The matrix is
byte-identical under hash seeds 0 and 1 and under a cp1252 output encoding.
[Log](wp-014-evidence/logs/check-wp014.txt).

PO-002 probe: `po002_probe.py` runs the PO's reproductions against any tree.
[Before](wp-014-evidence/logs/po002-probe-before.txt) (the DEV-086 tree at `842c68d`): a direct
step to `b.example` and a port-0 redirect completed, a nonnumeric port raised `ValueError`, a
loopback /32 grant was accepted and used; an 11-second step freed the only worker at 0 and a
kill at 2 during a sole 5-second step still gave a result; `max_interval -1`, mandatory
`"false"`, `min_severity "urgent"` and `max_interval True` were stored (the third made
resolution raise `ValueError`). [After](wp-014-evidence/logs/po002-probe-after.txt): each is
refused with zero resolutions and dials for a refused first step, the second job starts at 10,
the killed job is UNKNOWN `assessment-stopped`, and every malformed restriction is
`invalid-value` with nothing stored.

| Requirement | Positive | Negative | Conflict | Properties |
|---|---|---|---|---|
| CORE-002 | 5 | 3 | 3 | PP1 |
| CORE-003 | 2 | 8 | 3 | PP1, PP2 |
| CORE-008 | 3 | 15 | 2 | SG1, SG4 |
| CORE-009 | 4 | 21 | 0 | SG2, SG3 |
| AST-011 | 5 | 6 | 6 | PP1, PP2 |
| SEC-005 | 6 | 20 | 0 | SG2 |
| SEC-013 | 1 | 9 | 1 | SG1, SG3, SG4 |

## 5. DEC-065 directions (recorded against ADR-030 and ADR-031)

DEC-065 answered the DEV-086 questions D-1 to D-11. The table records each direction, the ADR
direction it informs and how revision 2 models it. ADR-030 stays Proposed and ADR-031's
implementation stays unapproved: these directions shape the offline model and a later ADR
revision, they do not approve a contract, schema, API, runtime or activation.

| ID | DEC-065 direction | ADR | Revision 2 | Evidence |
|---|---|---|---|---|
| D-1 | Explicit primary group or sole eligible group; on ambiguity no group layer, conflict shown, new active starts blocked until resolved; never merge | ADR-030 | P2 unchanged; guard rule 7a `group-conflict` for new starts only | PC-05 to PC-08, SC-32 |
| D-2 | Organisation `settings.manage` may tighten mandatory checks, maximum intervals and minimum severities within typed platform bounds; restrictions never grant assessment authority | ADR-030 | P3 validation (F-088), `below-platform-floor` | PC-15, PC-24, PC-25, SC-33 |
| D-3 | Retain suppressed values; show effects before audited loosening | ADR-030 | P3a confirmation, `restriction_effects`, `policy.restriction_loosened` with effect count | PC-16, PC-26 |
| D-4 | Weaker local defaults only within all floors | ADR-030 | P6 unchanged | PC-17 |
| D-5 | Organisation `scope.authorise` with fresh MFA for active enablement, plus separate per-target and discovery approval; a domain manager may disable within scope | ADR-031 | unchanged | SC-05, SC-11, SC-14 |
| D-6 | One-second tick, ten-second hard step deadline, eleven seconds maximum to stop; measured worst-case evidence before activation | ADR-031 | modelled values; worker held to the deadline (F-087); measurement is implementation evidence, not modelled | SC-10, SC-29, SG1, SG4 |
| D-7 | Refuse cross-target redirects; exact authorised HTTPS host and port throughout | ADR-031 | guard rule 8a (F-086) | SC-19, SC-24 to SC-26 |
| D-8 | Same human `scope.authorise` for per-name internal grants; approved private unicast ranges only, at most /24 or /64; never override hard denials; reject noncanonical or ambiguous input | ADR-031 | `APPROVED_PRIVATE`, canonical spelling, hard-denied answers refused even with a grant | SC-16, SC-17, SC-27, SC-28 |
| D-9 | Stopped work UNKNOWN `assessment-stopped`; resolution failure or deadline ERROR; neither resolves findings; recheck before publishing the last result | ADR-031, WP-013 | commit recheck (F-087) | SC-10, SC-22, SC-30, SC-31, SG1 |
| D-10 | Withhold hidden group names, candidate identities and identifying source details, suppressed layers included; generic source or conflict for unauthorised viewers | ADR-030 | P8 redaction (`group:withheld`, `withheld`) | PC-27 |
| D-11 | Absolute UTC half-open intervals | ADR-031 | windows `[start, end)` checked at every step and at commit | SC-06, SC-07, SC-31 |

No question is open for the PO in revision 2. The values of D-6 need measured evidence at
implementation; WP-015 owns the job durability questions (section 6).

## 6. Not modelled

Rate limits and scheduling (CORE-006, WP-015); network-level egress enforcement (WP-007 open
decision 1); durable job state, worker crash and result publication across a crash
(WP-008/015); measured stop latency (D-6); real resolvers, IPv6 scope IDs
and multi-perspective resolution; recurring windows; the WP-005 authority of group membership
changes (taken as given); user interface. The reference models are specification aids, not
product code.
