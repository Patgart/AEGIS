# AEGIS — Project Risk Register

| Field | Value |
|---|---|
| Version | 1.0 |
| Baseline date | 2026-12-14 |
| Accountable owner | Product Owner (PO) |
| Technical mitigation owner | Developer (DEV), unless stated otherwise |
| Status | Active review. Evidence and limits recorded by revision |
| Location | `project/RISK_REGISTER.md` |

## 1. Purpose and governance

This register tracks risks to the delivery, security, correctness, privacy, licensing and operation of AEGIS itself. It is not the product's runtime findings inventory or customer risk-acceptance database. It complements [VISION.md](VISION.md), [REQUIREMENTS.md](REQUIREMENTS.md), [ROADMAP.md](ROADMAP.md), [BACKLOG.md](BACKLOG.md), [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md), [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md), [DECISION_LOG.md](DECISION_LOG.md) and [AGENTS.md](../AGENTS.md).

The PO owns prioritisation, review, escalation and the register. DEV identifies threats, proposes controls, implements approved mitigations and supplies revision-specific evidence. The human project owner retains authority over material risk acceptance, scope, licensing and production dependencies. No agent may simulate approval or independent review. An accepted risk is not authorisation to perform production changes or waive mandatory security controls.

The initial ratings are qualitative planning hypotheses, not observed vulnerabilities or measured probabilities. All entries start Open; residual ratings are unassessed until controls are verified. Preserve historical RSK-001–022 identifiers from the consolidated specification. Additional entries address risks that deserve separate tracking. WP references use the current 74-package backlog, not the earlier illustrative numbering.

## 2. Assessment methodology

Rate likelihood over the affected implementation/release or supported operating lifecycle; document the horizon when reassessing. Consider existing *verified* controls only when assessing current or residual risk. Impact is the highest credible effect across confidentiality, integrity, availability, privacy, compliance, delivery and maintainability. Do not average away serious consequences.

| Score | Likelihood | Impact |
|---|---|---|
| 1 | Rare; exceptional conditions | Negligible; local inconvenience |
| 2 | Unlikely; plausible but uncommon | Minor; bounded rework or disruption |
| 3 | Possible; realistic conditions | Moderate; significant rework or limited exposure |
| 4 | Likely; expected without controls | Major; substantial loss, security exposure or release delay |
| 5 | Almost certain; recurring without controls | Severe; compromise, irrecoverable loss or major production impact |

Risk score = likelihood × impact. The PO confirmed these thresholds for bootstrap triage on 2026-12-14. Inherent likelihood remains provisional until design evidence is reviewed.

| Likelihood \\ Impact | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|
| 5 | 5 M | 10 H | 15 H | 20 C | 25 C |
| 4 | 4 L | 8 M | 12 H | 16 H | 20 C |
| 3 | 3 L | 6 M | 9 M | 12 H | 15 H |
| 2 | 2 L | 4 L | 6 M | 8 M | 10 H |
| 1 | 1 L | 2 L | 3 L | 4 L | 5 M |

L = Low (1–4); M = Medium (5–9); H = High (10–16); C = Critical (17–25). The numerical ranking does not override release-blocking obligations. A credible severe security scenario, mandatory control failure, unauthorised activity, legal blocker or missing required independent review can block release regardless of score. Document overrides and rationale; never lower a score to bypass a gate.

| Level | Treatment and escalation |
|---|---|
| Critical | Notify PO and human owner promptly; block affected unsafe work/release; investigate and verify treatment before proceeding. |
| High | Assign treatment and gate before affected functionality is enabled; PO reviews; escalate material residual risk to human owner. |
| Medium | Schedule mitigation and review at affected work package and milestone gate. |
| Low | Monitor; record rationale and reassess on relevant changes. |

## 3. Initial risk catalogue

Each row states a cause/event/consequence, proposed inherent rating (L×I), treatment, verification gate and linked decision where relevant. These are minimum anchors, not exclusive ownership or permission to defer safeguards. DEV must address applicable controls before exposing the affected feature. All rows: status Open; residual Not assessed; evidence Not run. PO is accountable for every row; the Owner column identifies the treatment lead.

| ID | Risk scenario | L×I / level | Owner | Planned treatment | Gate and required evidence |
|---|---|---|---|---|---|
| RSK-001 | Scope growth delays usable releases and increases maintenance | 4×4 = 16 High | PO | Strict milestone scope, dependency admission and explicit deferrals; split oversized work | WP-001, WP-074; approved backlog and scope reconciliation |
| RSK-002 | Interruption of a stream, review overload at the single PO, or divergence between parallel streams delays delivery or causes rework | 4×4 = 16 High | PO | DEC-087 limits: five streams, isolated packages, one integration slot, named interface owners, review backlog limit, reproducible setup and persistent handoffs | WP-001, WP-010; handoff and clean setup exercise |
| RSK-003 | Report and snapshot growth exhausts database or storage | 4×4 = 16 High | DEV | Batch ingestion, retention, aggregation, capacity alerts; partition only with evidence | WP-020, WP-026, WP-070; DEC-040; ingestion and storage benchmarks |
| RSK-004 | Incorrect protocol checks produce misleading findings or recommendations | 4×4 = 16 High | DEV | Versioned standards-based checks, applicability and reference fixtures; review standards before implementation | WP-013, WP-018, WP-031, WP-038; DEC-037/042; positive and negative fixtures |
| RSK-005 | Weak takeover fingerprints generate false claims of exploitability | 3×4 = 12 High | DEV | Evidence and confidence thresholds; distinguish potential exposure; never claim resources | WP-043; controlled dangling and benign fixtures |
| RSK-006 | Hostile report or archive compromises parser or exhausts resources | 4×5 = 20 Critical | DEV | Safe XML/archive processing, bounded extraction, quarantine, restricted execution | WP-020, WP-030; SEC-004; SC-08 adversarial fixtures |
| RSK-007 | SSRF, DNS rebinding or redirect escapes authorised scope and reaches sensitive infrastructure | 4×5 = 20 Critical | DEV | Central egress policy; validate resolved IPv4/IPv6 and redirects at connection time; deny sensitive targets, scoped internal exceptions | WP-007, WP-014, WP-041; DEC-032/044; SEC-005/013; SC-12 |
| RSK-008 | Credentials or encryption keys are stolen or leaked | 4×5 = 20 Critical | DEV | Authenticated encryption, key outside DB, least privilege, redaction and rotation | WP-006, WP-009; DEC-031; SEC-001/003; SC-22 |
| RSK-009 | Scoped user accesses other domain groups via API, search, aggregation, jobs or exports | 4×5 = 20 Critical | DEV | Backend resource policy applied across all paths and negative matrix tests | WP-005, WP-024, WP-052; DEC-030; SEC-006; SC-02 |
| RSK-010 | Provider limits, outages or API changes cause stale monitoring and alert noise | 4×3 = 12 High | DEV | Rate limits, caching, backoff, capability reporting and freshness indicators | WP-007, WP-021, WP-045, WP-056; SC-15 |
| RSK-011 | External data licensing or provider terms prevent redistribution or lawful use | 3×4 = 12 High | PO | Review terms, attribution, data provenance and optional providers before bundling | WP-045; DEC-045; SEC-010; licence inventory |
| RSK-012 | RUF data exposes message contents or personal data | 4×5 = 20 Critical | DEV | Opt-in, minimal extraction, encryption, restricted access, short retention and redacted exports | WP-030; DEC-041; SEC-002/012; SC-13 |
| RSK-013 | Scores hide unknown, stale or critical weaknesses or treat risk acceptance as remediation | 4×4 = 16 High | DEV | Versioned formula, coverage thresholds, confidence and critical indicators; separate residual risk | WP-023, WP-049; DEC-038/046; SC-11 |
| RSK-014 | Compliance mapping is mistaken for certification or legal compliance | 3×4 = 12 High | PO | Versioned evidence mappings, limitations and expert review where needed | WP-065, WP-066; DEC-049; SC-20 |
| RSK-015 | Public MTA-STS hosting outage or incorrect policy disrupts mail delivery | 3×5 = 15 High | DEV | Independent static host, atomic publication, valid TLS, last-good policy, verified rollback | WP-032, WP-033; DEC-043; SEC-011; SC-14 |
| RSK-016 | Schema migration fails or image rollback leaves incompatible database | 4×5 = 20 Critical | DEV | Controlled migration, compatibility tests, pre-update backup and full recovery procedure | WP-002, WP-009, WP-068, WP-072; DEC-028/050; SC-17 |
| RSK-017 | Backups are inconsistent, corrupt, inaccessible or missing encryption material | 4×5 = 20 Critical | DEV | Consistent database/file snapshots, encrypted archives, protected recovery keys, restore exercises | WP-009, WP-067, WP-072; DEC-034; SC-16 |
| RSK-018 | Compromised dependency, CI identity or release artifact compromises installations | 4×5 = 20 Critical | DEV | Lockfiles, least-privilege CI, SBOM, scanning, trusted signing and verification before distribution | WP-001, WP-010, WP-068; DEC-050; SEC-009; SC-17 |
| RSK-019 | Unnecessary services and configuration undermine simple deployment | 4×4 = 16 High | PO | Require evidence and ADR for dependencies; retain default single-host Compose profile | WP-001, WP-002, WP-010; DEC-027; clean installation |
| RSK-020 | PO/DEV divergent assumptions or conflicting documents create incompatible implementation | 4×4 = 16 High | PO | Authoritative sources, persistent decisions, one active package and revision-specific review | WP-001, WP-074; traceability and handoff review |
| RSK-021 | AGPL-incompatible dependency or bundled material blocks release | 3×4 = 12 High | PO | Confirm SPDX variant, review dependency and dataset obligations; provide required source and notices | WP-001, WP-010, WP-074; DEC-026; SEC-010 |
| RSK-022 | Restricted-network installation silently loses dependent capabilities or cannot start | 4×3 = 12 High | DEV | Offline bundles, local authentication, resolver/proxy/CA configuration and explicit unavailable states | WP-007, WP-068; SC-18 |
| RSK-023 | Secure enrolment race, session theft or identity-provider error grants administrative access | 3×5 = 15 High | DEV | One-time bootstrap, secure sessions, MFA/recovery, identity mapping and negative tests | WP-004, WP-055; DEC-029/048; SEC-007; SC-01/02 |
| RSK-024 | Broker loss or retry duplicates observations, jobs, notifications or statistics | 4×4 = 16 High | DEV | Durable job state, reconciliation, idempotency and transactional writes | WP-008, WP-015, WP-020; DEC-033; SC-07/09 |
| RSK-025 | Report spoofing, ambiguous report identity or overlapping intervals distort DMARC analytics | 4×4 = 16 High | DEV | Provenance, bounded validation, deduplication and conflict handling; reports are not proof of sender legitimacy | WP-020, WP-022; DEC-037; SC-07 |
| RSK-026 | DNS timeout, incomplete enumeration or wrong resolver perspective creates false changes or false assurance | 4×4 = 16 High | DEV | Distinguish NXDOMAIN, NODATA, errors and stale state; tag view/source and coverage; do not resolve findings on error | WP-016, WP-017, WP-037; DEC-035/036; SC-04/05 |
| RSK-027 | Scheduler concurrency, regex evaluation or active checks overload system or monitored infrastructure | 4×4 = 16 High | DEV | Bound queues, timeouts, rate limits, jitter, quotas and kill switch; safe declarative checks | WP-014, WP-015, WP-041, WP-051; DEC-044/047; SEC-008 |
| RSK-028 | Retention deletes evidence prematurely or leaves sensitive copies in exports and backups | 3×5 = 15 High | DEV | Category-specific expiry, dependency-aware deletion, backup lifecycle and documented exceptions | WP-025, WP-067; DEC-039; SC-25 |
| RSK-029 | Integration credentials allow accidental production writes or excessive access | 3×5 = 15 High | DEV | Read-only provider roles, least privilege, explicit capability checks; no dynamic DNS updates | WP-007, WP-056, WP-060, WP-061; DEC-048; permission review and denied write tests |
| RSK-030 | Incorrect asset identity or group policy precedence applies checks to the wrong targets | 3×4 = 12 High | DEV | Canonical IDs, explicit DNS views, versioned effective policy and primary-group precedence review | WP-011, WP-014; DEC-035; conflict fixtures |
| RSK-031 | Approval bypass or expired exceptions silently suppress material findings | 3×5 = 15 High | DEV | Server-side approval enforcement, separation of duties where configured, expiry and recurrence | WP-048, WP-049; DEC-046; SC-10/11 |
| RSK-032 | Report renderer, evidence attachment or custom integration provides additional injection/egress path | 3×5 = 15 High | DEV | Sanitisation, content limits, central destination policy, restricted renderer and no arbitrary executable plugins | WP-024, WP-051, WP-061, WP-064; SEC-004/005/007; malicious fixtures |
| RSK-033 | Alert storms or failed notification channels hide important changes | 4×3 = 12 High | DEV | Deduplication, routing, bounded retries, delivery status and digest controls | WP-024, WP-053, WP-062; SC-25 |
| RSK-034 | Lack of independent expert review leaves security-critical defects unchallenged | 3×5 = 15 High | PO | Identify high-risk review needs early; obtain qualified review or escalate; block required gate if unavailable | WP-001, WP-071; SEC-014; actual review evidence |
| RSK-035 | 1,000-domain sizing or small-memory target fails under representative workloads | 4×4 = 16 High | DEV | Benchmark early, define fixtures and hardware, tune bottlenecks before adding dependencies | WP-026, WP-070; DEC-040/051; measured workload results |
| RSK-036 | Public service or update helper expands trust boundary into core or host | 3×5 = 15 High | DEV | No unrestricted Docker socket; isolate MTA-STS, use host-side verified updates and scoped publication | WP-002, WP-033, WP-068; DEC-043/050; SC-14/17 |
| RSK-037 | Audit history is incomplete, mutable or contains secrets | 3×4 = 12 High | DEV | Attributable append-oriented events, scoped access, redaction and documented retention | WP-006, WP-025; SC-22; audit coverage tests |
| RSK-038 | Unverified provider permissions or unavailable integration test environments lead to unsupported claims | 4×3 = 12 High | PO | Separate fixture from live verification; record blockers, supported versions and required human authorisation | WP-021, WP-055, WP-056, WP-063; DEC-048; connector evidence matrix |
| RSK-039 | Domain or sender discovery leaks internal namespaces or sensitive query data to external services | 3×5 = 15 High | DEV | Separate internal/public views, opt-in enrichment, destination allowlists and data minimisation | WP-007, WP-037, WP-045; DEC-032/045; network capture using synthetic names |
| RSK-040 | Platform failure unexpectedly affects production mail or DNS via configuration or deployment coupling | 2×5 = 10 High | DEV | Maintain out-of-path core, no automatic changes; isolate optional MTA-STS dependency and test core shutdown | WP-010, WP-026, WP-033; SC-19; topology and shutdown verification |

## 4. Review priorities and release blockers

The eight initially Critical risks are RSK-006, RSK-007, RSK-008, RSK-009, RSK-012, RSK-016, RSK-017 and RSK-018. The remaining 32 are High under the conservative inherent-risk assumptions. This is not a finding that AEGIS currently contains 40 vulnerabilities; the inspected repository contains no product implementation. Reassess likelihood as design and test evidence becomes available. Package dependencies and exposure gates determine implementation order.

| Gate | Focus |
|---|---|
| WP-001 | Review risk methodology, licensing, dependency compatibility, team capacity and independent review needs. |
| WP-010 | Verify secure bootstrap, scoped access, credentials, egress, recovery, release integrity and core independence. |
| WP-026 | Verify ingestion safety, report deduplication, DNS correctness, job reliability, scope and initial performance. |
| WP-036 | Verify forensic privacy, transport assessment correctness and isolated MTA-STS publication/recovery. |
| WP-044 | Verify DNS views, active discovery limits, certificate and takeover evidence. |
| WP-054 | Verify intelligence provenance, custom checks, approvals, baselines, scoring and notification reliability. |
| WP-063 | Verify enterprise identity, least-privilege connectors and actual integration support. |
| WP-069 | Verify reporting isolation, compliance claims, advanced backup, offline operation and signed updates. |
| WP-073 | Verify representative workload, security regression, independent review where required, recovery and migration. |
| WP-074 | Reconcile every open risk, exception and requirement against the release candidate revision. |

Do not wait for a milestone gate to mitigate a risk that affects earlier functionality. A gate must not pass with unresolved release-blocking risks, failed mandatory tests, missing required approvals or unverified required independent review. An unavailable test environment must be recorded as Blocked or Not Run, not Passed. Follow the acceptance criteria and Definition of Done for evidence semantics.

## 5. Risk lifecycle and treatment

| State | Meaning |
|---|---|
| Open | Identified; treatment not yet verified. |
| Treating | Approved mitigation is being implemented or tested. |
| Monitoring | Controls verified; residual exposure remains under review. |
| Accepted | Specific residual risk explicitly accepted by the appropriate authority with conditions and expiry. |
| Closed | Exposure eliminated or risk no longer applicable, with evidence and PO decision. |
| Reopened | Assumptions, controls, dependencies or scope changed; reassessment required. |

Treatment options are avoid, mitigate, transfer/share where justified, or accept residual exposure. Transfer does not remove accountability. DEV records mitigation evidence; PO reviews and scores residual exposure using the same methodology. Record both inherent and residual scores; never overwrite the initial assessment without history. Material residual exposure requires human owner approval after PO recommendation. Non-material acceptance must remain within delegated authority and documented limits. Mandatory requirements cannot be silently waived; changes require the applicable decision and scope governance.

Acceptance must specify the affected revision/scope, remaining exposure, compensating controls, approving authority, review or expiration date, and conditions for reopening. No indefinite acceptance by default. Link an actual exception record in DECISION_LOG.md where applicable. Expiry returns the risk to review; no automatic renewal. A control test failure or new vulnerability invalidates affected evidence and may reopen the risk.

## 6. Review cadence and escalation

- DEV checks relevant risks before starting a package, reports material changes or blockers promptly, and includes risk evidence in the handoff.
- PO reviews risks when marking a package Ready, reviewing implementation, and at every milestone release gate. Review the full register before each stable release; during active development review open high/critical risks at least weekly when the agents are active.
- Trigger immediate reassessment on new security issues, failed tests, dependency changes, changes to external interfaces, data handling, threat intelligence terms, infrastructure topology, or production dependency assumptions.
- For a suspected real incident, stop the affected unsafe activity, preserve evidence without exposing secrets, notify the human owner and follow authorised incident procedures. Do not autonomously access or modify production systems.
- If independent security or legal expertise is necessary but unavailable, record the blocker and escalate. PO review is not a substitute for specialist review where required.

This cadence is a proposed operating rule, not an automated reminder or scheduled task.

## 7. Persistent assessment record template

Add a dated record when a risk changes. Do not duplicate the catalogue with conflicting current-state records: update the catalogue status summary or link the latest assessment from its row, retaining previous assessments in history.

```markdown
### RSK-NNN — Short title
- Identified / last reviewed (UTC):
- Identified by:
- Accountable owner: PO
- Treatment owner:
- Category and affected assets/features:
- Cause / event / consequence:
- Affected milestone, WP, requirement, ADR or DEC IDs:
- Assessment horizon and assumptions:
- Inherent likelihood / impact / score / level:
- Existing verified controls and evidence:
- Treatment decision and planned actions:
- Due gate / review date:
- Implementation revision:
- Verification method and evidence (PASS / FAIL / NOT RUN / BLOCKED / SKIPPED / NOT APPLICABLE / PARTIAL):
- Residual likelihood / impact / score / level (or Not assessed):
- Status:
- PO review decision / date / revision:
- Human approval or exception reference (if required):
- Acceptance conditions / expiry / reopening triggers:
- Remaining blockers and next action:
```

## 8. Initial status and next actions

| Metric | Baseline |
|---|---:|
| Risk entries | 40 |
| Critical inherent risks | 8 |
| High inherent risks | 32 |
| Open risks | 40 |
| Verified mitigations | 0 |
| Residual assessments | 0 |
| Accepted exceptions | 0 |

### Bootstrap triage — 2026-12-14

PO reviewed the catalogue against 67ee825daf79 and the existing governance drafts. All 40 risks remain open. No control effectiveness or residual rating can be established from the inspected repository. The provisional inherent ratings and owners remain suitable for initial prioritisation.

| Risk | Current assessment and next evidence |
|---|---|
| RSK-002, RSK-019, RSK-020 | There is no established application or runtime baseline. Limit the single DEV to WP-001 discovery. Require reproducible setup, an explicit dependency rationale and a durable handoff. Docker daemon and WSL access were denied in the PO session. Validate on an authorised runner or report blocked probes. |
| RSK-018, RSK-021 | No CI, dependency inventory, image set or exact project SPDX declaration exists. The human owner accepted DEC-026 (AGPL-3.0-only). Review the DEC-027 licence and supply-chain proposal before affected bootstrap work and verify licence metadata alignment before WP-001 acceptance. Assess signing trust at DEC-050. |
| RSK-007, RSK-008, RSK-009 | Egress, secret protection and scope isolation remain design obligations. Map trust boundaries now and require evidence at the affected v0.1 gates before adding consumers. |
| RSK-016, RSK-017, RSK-040 | Single-host deployment needs controlled migrations, a clean restore with protected key material and proof the core is outside the mail/DNS traffic path. Verify at the WP-002, WP-009 and WP-010 gates. |
| RSK-006, RSK-012 | Establish safe ingestion and sensitive-data boundaries before exposing report intake. WP-020 and WP-030 remain the respective detailed review gates. |
| RSK-034 | Independent expert availability is unknown. PO will identify mandatory specialist review when reviewing high-risk designs. Escalate any unavailable required review to the human owner and hold the affected gate. |

The PO authorisation in DEC-052 covers discovery. This triage records no material risk acceptance or security test result.

### 2026-12-24 — Foundation and durable jobs

[PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). No residual ratings reduced. RSK-018/021 retain F-076 and the wheel scan miss. DEV-087 reports four new Unknown matches for [CVE-2026-144715](https://security-tracker.debian.org/tracker/CVE-2026-144715) in krb5 libraries. Debian lists the trixie security build as vulnerable. Track exact-image applicability, vendor changes and remediation at WP-010, escalate exposure changes immediately. Unknown is not a clean result. No exception granted.

**25 December 2026 · DEC-080.** RSK-018 remains open. Missing aggregate results, stale approvals and duplicate processing could hide regressions. Confirm main protection separately from the checked-in proposal. DEV verifies routing and both platform results, PO checks actual evidence before integration. No runner savings credited before measurement. Retain all failed scans and independent release gates.

**26 December 2026 · DEC-085 · [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration).** RSK-018 retains raw release failures. F-105 closed only on reviewed application paths and pins, with continued runtime and scan checks. RSK-023 retains activation risk despite fresh candidate proof closing F-106. RSK-009 requires restricted database writes, serialised re-evaluation and atomic audit proof before repair implementation. No risk reduction or waiver.

**26 December 2026 · DEC-084 · [PO-003](AGENT_COORDINATION.md#coord-20261226-po-003--wp-004-scan-review-and-installation-proof).** RSK-023 retains the clean-install evidence gap F-106. Custody refusals verified in isolation. RSK-018 retains F-105 for unverified application matches and exact candidate coverage. F-100 replay now rejects substitutions on both platforms. No ratings reduced, no risk accepted.

**26 December 2026 · DEC-083 · [PO-002](AGENT_COORDINATION.md#coord-20261226-po-002--wp-004-custody-corrections-and-integrated-candidate).** RSK-023 remains High. F-103 invalid custody parents and F-104 reinitialisation after loss block activation. DEV must prove refusal, no changes outside private custody, installation binding and interruption safety. RSK-018 retains F-100 because case substitution can evade evidence comparison. Retest both platforms. Keep DEC-081 raw failures and all residual ratings.

**26 December 2026 · DEC-082 · [PO-001](AGENT_COORDINATION.md#coord-20261226-po-001--wp-004-recovery-custody-and-verification).** RSK-023 remains High. Session evidence refusals verified in disposable systems only. DEV owns context cleanup, private offline reset permissions, key and dump pairing and interruption proof before activation. RSK-018 retains grouped-run completeness and fixture reliability risks. F-100–102 require negative controls and platform evidence on the corrected head. No rating reduction, scan waiver or risk acceptance.

**25 December 2026 · DEC-078/079 · [PO-012](AGENT_COORDINATION.md#coord-20261225-po-012--installer-and-ci-review).** RSK-023 remains High. Installer recovery demonstrated in fixtures, but wrong-target and inconsistent evidence refusals lack coverage (F-099). DEV owns verification before activation. RSK-018 CI evidence is at risk from repeated jobs and timeouts (F-100). Require complete platform accounting, isolated runners, fail-closed classification and retained failures before retiring any coverage. Preserve RSK-021, both OpenSSL checks and WP-010 recovery and image obligations. No ratings lowered.

**25 December 2026 · DEC-076 · [PO-009](AGENT_COORDINATION.md#coord-20261225-po-009--isolated-session-acceptance).** RSK-023 remains High. F-095 corrected for the adopted isolated store and F-097 closed. The harness stops service on lock failure, but a restored cookie works without invalidation. DEV owns proof at actual installer selection and restart boundaries under PO-010. Legacy control dumps, session payloads and backups remain sensitive. Retain WP-010 recovery and image checks, both OpenSSL inventories and scans, F-076 Low and SEC-009 failures. No rating reduction or risk acceptance.

**25 December 2026 · DEC-075 · [PO-007](AGENT_COORDINATION.md#coord-20261225-po-007--session-proof-review).** RSK-023 remains open. F-095 corrected in the proof only. Legacy test state remains sensitive. A restored session worked before manual invalidation. The proof's reset can leave pre-authentication rows and revoke still uses legacy SQL. DEV owns atomic invalidation across states and fail-closed recovery evidence before activation. F-097 reduces confidence in contention verification without demonstrating an admission bypass. F-096 draft correction does not lock the contract. Preserve RSK-018/021, WP-010 scans and recovery obligations. No rating reduction or residual risk acceptance.

**25 December 2026 · DEC-074 · [PO-005](AGENT_COORDINATION.md#coord-20261225-po-005--isolated-identity-review).** F-095 High. RSK-023 remains open. DEV-095 confirmed 15 session-key canary hits in a synthetic fixture database dump. Database read access or backup exposure could disclose session credentials. No product exposure demonstrated. DEV owns storage design and strict regression evidence. WP-010 retains encryption and restore gates. F-096 blocks contract lock. RSK-018/021 retain exact-image checks, both OpenSSL inventories and scans, SQLite triage and Caddy matches. Survey 51780024197 produced no passing candidate. No risk reduction or waiver.

**25 December 2026 · DEC-073 · [PO-003](AGENT_COORDINATION.md#coord-20261225-po-003--edge-replacement-acceptance).** F-091/094 closed in the installer scope. RSK-023 remains open for actual application integration. A stopped container arriving after the final check may retain a stale reference to a removed network. Keep the installation isolated, report partial state and involve the container owner before retry. RSK-018/021 remain open. Grype database 2026-12-25T06:20:05Z adds 15 High curl matches on official Caddy (F-018/WP-075) and three Medium matches per report, including CVE-2026-159502, 159503 and 159504 in app libsqlite3-0 (WP-010). Scanner output alone does not establish applicability. DEV rechecks exact artifacts under PO-004. No lower rating or accepted exception.

**25 December 2026 · DEC-072 · [PO-001](AGENT_COORDINATION.md#coord-20261225-po-001--network-transition-review).** RSK-023 remains open. F-091 High now concerns a foreign container joining between validation and removal. Potential loss of service and container-local data. F-094 Medium concerns manual deletion guidance. DEV owns transition and recovery regressions plus runbook correction in PO-002. F-093 closed for verification only. No risk reduction.

**24 December 2026 · DEC-071 · [PO-012](AGENT_COORDINATION.md#coord-20261224-po-012--provenance-and-recovery-review).** RSK-023 remains open. Installer unchanged, F-091 High reproduced. Duplicate names, copied labels, stale state, legacy transitions and wrong network isolation require verification under PO-013. DEC-070 recovery supported for DEV-092 only. Revalidate after lifecycle changes. F-093 Medium still permits false readiness evidence on request or log failure. DEV owns both corrections. No reduction in residual ratings.

**24 December 2026 · DEC-070 · [PO-010](AGENT_COORDINATION.md#coord-20261224-po-010--network-correction-review).** RSK-023 remains open. F-092 attachment checks verified. F-091 High still permits recording a competing network during Compose, including on failure. DEV must prove origin before use or removal and demonstrate safe refusal. Post-cutover live refusal may interrupt service until repair and resolve. Require repeated failure and recovery without marker reversal or database reselection. F-093 leaves worker readiness evidence intermittent. PO-011 owns verification. No risk reduction or waiver.

**24 December 2026 · DEC-069 · [PO-008](AGENT_COORDINATION.md#coord-20261224-po-008--edge-and-job-review).** RSK-023 and deployment recovery remain open. F-091 High exposes unrelated Docker resources to removal by name. F-092 Medium leaves app attachment unchecked. DEV owns fail-closed attribution, attachment checks and real transition tests in PO-009. RSK-024/027 model corrections pass targeted replay. Runtime bounds remain unmeasured. RSK-018/021 retain both OpenSSL checks and krb5 G-7 triage including internal PostgreSQL exposure. Recheck on advisory, pin or connection changes. No reduced rating or accepted residual exposure.

Earlier review — RSK-023 requires integrated D7 proof before exposure. RSK-007/030 model corrections do not demonstrate runtime enforcement. RSK-024/027 retain retry capacity and delayed revocation risks (F-089/090). DEV owns verification in PO-006/007. No production worker exists in this scope.

### 2026-12-24 — Independent acceptance (DEC-066)

RSK-018/021 remain open. DEV retains F-076 remediation and per-platform retest evidence for both copies under WP-010. PO checks for changes in exposure at each affected review and verifies closure at release. Functional acceptance of WP-002 or another package cannot clear a failed scan or authorise distribution. No mitigation credit or residual rating change.

### 2026-12-24 — Scope and scheduling design

[PO-001](AGENT_COORDINATION.md#coord-20261224-po-001--window-replay-and-policy-review), DEC-065. F-081–085 closed only for probes and models. RSK-023/009/028 and RSK-004/013/026 still require runtime evidence. RSK-007/030 cover misbound destinations, invalid policy inputs and source disclosure. RSK-027/024 cover overlapping workers and late results after cancellation. DEV owns synthetic corrections and job discovery. Active execution remains gated. RSK-018/021 retain exact-build and bundled OpenSSL uncertainty. No residual rating reduced or risk accepted.

### 2026-12-23 — Review of DEV-081–083

[PO-011](AGENT_COORDINATION.md#coord-20261223-po-011--import-replay-and-image-review) and DEC-064. RSK-023 requires repeatable window evidence (F-081). No demonstrated runtime bypass. RSK-009/028 cover retained export fields after revocation (F-082). RSK-004/013/026 retain the risk of reordered evidence and incomplete observations changing current findings (F-083/084). F-085 affects confidence in the test evidence. DEV owns PO-012/013. RSK-018/021 remain open with per-build IDs, F-076 Low and a known scanner miss. Reassess at candidate or vendor change. No rating reduction, exception or risk acceptance.

### 2026-12-23 — Evidence review and import privacy

[PO-007](AGENT_COORDINATION.md#coord-20261223-po-007--evidence-and-import-review), DEC-063. RSK-018/021 remain open. The wheel is in the merged SBOM but the scanner missed this CVE for it. DEV owns per-copy reassessment under PO-010. RSK-017 retains custody and staging exposure until verified recovery across supported platforms. F-077 and F-078 closed only in models. RSK-009 still covers existence inference via preview as well as export and lookup. DEV must address denial before lookup, bounded parsing and lossless tag validation under PO-008. No residual rating reduced or risk accepted.

### 2026-12-23 — Backup key custody

RSK-017 remains open. [COORD-20261223-PO-004](AGENT_COORDINATION.md#coord-20261223-po-004--age-dependency-approved) resolves selection of age only. Loss of every usable recipient identity would prevent recovery. DEV must document independently protected recovery identities, rotation with retained archive access, and restore drills covering key loss and reader compatibility. Preserve D12 origin checks. No rating change.

### 2026-12-23 — OpenSSL, recovery and asset visibility

[PO-001–003](AGENT_COORDINATION.md#coord-20261223-po-001--corrections-and-asset-discovery) recorded the original High scan result against RSK-018/021. DEC-062 and [PO-005](AGENT_COORDINATION.md#coord-20261223-po-005--openssl-severity-and-readiness) set the current project severity of F-076 to **Low, open** for CVE-2026-120664. Reassess on changed advisories, versions, certificate handling or new exposure evidence. Risk register ratings remain unchanged. SEC-009 failed for Debian OpenSSL on both platforms. Also review the separately bundled copy under DR-19. Until DEV supplies exact build evidence and PO reviews it, preserve the gate. No applicability ruling or residual risk acceptance. F-018 remains exclusively WP-075/v1.0 after the unsuccessful 23 December candidate search.

F-072–075 closed only for reviewed scopes. RSK-017 still needs trustworthy quarantine observations (F-077) and a real restore. Independent off-host write control remains an operator responsibility. RSK-009 requires uniform hidden and absent asset handling (F-078) and backend isolation proof. Ratings unchanged.

### 2026-12-22 — Trust configuration, custody and verification

[PO-024–026](AGENT_COORDINATION.md#coord-20261222-po-024--proxy-backup-and-evidence-review) records F-073 for ambiguous peer and header settings in isolated D7. Require consistent allocation and both static and live checks before O1. F-075 weakens confidence in contention verification without proving a service defect. F-074 leaves SC-22 outside automated coverage. DEV owns regression evidence.

RSK-008/016/017/028 remain open. F-071 closed for the model. F-072 remains open. Protect operator records independently, stage plaintext privately with hard bounds and reject failed decryptions even when output looks complete. D3 undecided. RSK-018/021/023 retain candidate inventory and provenance obligations. G-3 evidence improves traceability only. No risk reduction or exception.

### 2026-12-22 — Corrected controls and restore model

[PO-020–023](AGENT_COORDINATION.md#coord-20261222-po-020--correction-and-inventory-review) closes F-069 on the tested builds. RSK-018/021/023 remain open for refresh, raw evidence retention, inventory gaps and signed binding. Check actual deployment failures on each build. F-018 scope unchanged.

F-070 closed in discovery only. RSK-008/016/017/028 retain existing ratings. F-071/072 show that login scope and incomplete verification could reject valid recovery or overstate readiness. DEV must reconcile local privilege boundaries, trusted archive provenance and complete target checks before design approval. Require independent restore evidence before acceptance. No residual risk accepted.

### 2026-12-22 — K1 inventory and backup review

Under [PO-016–018](AGENT_COORDINATION.md#coord-20261222-po-016--image-and-backup-review), RSK-018/021/023 remain open. F-069 shows the scanner control can mask missing identifiers. Require negative controls and platform-specific proof after every rebuild. System patches do not update the wheel's bundled library. DEV owns refresh and recheck.

RSK-008/016/017/028 retain existing ratings. F-070 shows a synthetic full set can pass without usable active keys or required members. DEV must verify manifest refusals, then demonstrate recovery and revocation on a fresh isolated installation before acceptance. No risk exception.

### F-018 release gate resequencing

RSK-018 remains open at its current rating. F-018 remains scoped only to WP-075 integration and v1.0 release. Survey preparation logs preserve failed results. Manual dispatch completed on 23 December (51255324846). WP-010 owns signed-candidate SBOM binding.

RSK-008 remains Critical. DEV-061 closes F-064. Preserve packaged canary tests and control application message templates under M-5. RSK-017 remains Critical. Inventory consistency and recovery dependencies under [PO-013 through PO-015](AGENT_COORDINATION.md#coord-20261222-po-013--correction-review-and-readiness) before design approval.

RSK-009 remains Critical. DEV-063 F-066 revalidation demonstrated in the model only. DEV-055 resolves F-059 in the model. DEV-058 R15 design reviewed. Mutable historical evidence, host repair and runtime isolation remain open.

RSK-037 remains High. DEV-057 closes G2/G8 for the reviewed actions. DEV-060 proof retains forged enrolment and caller-supplied pin risk. Require trusted provenance and retention tests before application.

RSK-007/022 remain Critical/High. DEV-063 closes F-067/068 for local evidence. Require bounded resolver capacity and saturation tests before adoption. No public ACME verification.

RSK-023 remains High. DEV-046 closes F-050/F-051 in isolation. DEV-048 closes F-052/F-054 in isolation and verifies audit preservation. DEV-049 closes F-053/F-055 in isolation. DEV-051 closes F-056/F-057 in isolation. DEV-054 closes F-058. Guard and dump tests supplied. DEV-057 closes F-062. DEV-059 closes F-060/061. DEV-062 closes F-065 and I3c in isolation. Retention and disposal still require operator evidence. Before O1 validate fixed Caddy peer allocation and effective overwrite enforcement (N2), verify database timeout and restore behaviour for recovery references and measure contention on the serialised second factor. No production exposure approved. Before exposure, measure budget-lock contention and test unknown-name to account transitions at budget exhaustion. Key reset consistency, trusted proxy/source controls, specialist assessment and O1 remain outstanding. RSK-018/021 retain exact-image bundled OpenSSL coverage and notice review.

### WP-003 preview acceptance and upstream gate — 2026-12-19 UTC

- **RSK-018 / RSK-036:** F-036 is closed in disposable CI. Exact-run evidence shows a distinct browser UID and bounded unprivileged source reads. The UID guard remains necessary on future fixture images.
- **RSK-018 / RSK-021 / RSK-034:** Both rebuilt app images support the scoped Perl and SQLite decisions. The library's presence remains recorded. Reverify built-image package, runtime reachability and scanners on candidate changes. The new PostgreSQL survey digest and Caddy still fail F-018. Ratings remain in force. See [COORD-20261219-PO-001](AGENT_COORDINATION.md#coord-20261219-po-001--wp-003-preview-acceptance-and-integration-readiness).

### WP-003 browser execution and artifact handoff — 2026-12-18 UTC

- **RSK-018 / RSK-036:** F-035 evidence confirms browser sandbox and runner privilege drop. F-036 tracks privileged reads of browser-owned screenshot paths; verify unprivileged, bounded artifact collection.
- **RSK-019 / RSK-021 / RSK-034:** Both rebuilt app images support the three exact-image applicability decisions. Future default image, release notices and final route verification stay gated. F-018 and existing risk ratings remain in force. See [COORD-20261218-PO-002](AGENT_COORDINATION.md#coord-20261218-po-002--wp-003-browser-execution-approval-and-artifact-isolation).

### WP-003 packaged preview review — 2026-12-18 UTC

- **RSK-018 / RSK-036:** F-035 tracks root browser execution without Chromium sandboxing in disposable CI. Separate browser execution from privileged fixture orchestration and verify sandboxing or equivalent isolation. Product routes and production privilege boundaries remain closed.
- **RSK-019 / RSK-021 / RSK-034:** Both proxy-mode previews and candidate inventories have evidence. Both reverified app images support the three exact-image applicability decisions. Future default image, release notices and final route verification stay gated. F-018 and existing risk ratings remain in force. See [COORD-20261218-PO-001](AGENT_COORDINATION.md#coord-20261218-po-001--wp-003-preview-review-and-browser-ci-isolation).

### WP-003 isolated boundary correction — 2026-12-17 UTC

- **RSK-008 / RSK-009:** F-033/F-034 closed for the isolated fixture. Runtime request framing, real identity and resource policy verification remain at the protected route gate.
- **RSK-018 / RSK-021 / RSK-034:** Both rebuilt candidate images show no affected Perl module or SQLite shell. Applicability remains exact-image scoped. F-018 and existing risk ratings remain in force. See [COORD-20261217-PO-011](AGENT_COORDINATION.md#coord-20261217-po-011--wp-003-boundary-acceptance-and-packaged-preview-assignment).

### WP-003 isolated pager and boundary review — 2026-12-17 UTC

- **RSK-008 / RSK-009:** F-033 and F-034 track the protected request contract and diagnostic data. Require correction and disposable verification now. Real production session and ownership policy require their separate evidence. Default routing remains closed.
- **RSK-018 / RSK-021 / RSK-034:** Both rebuilt candidate images show no affected Perl module or SQLite shell. Applicability remains exact-image scoped. F-018 and all risk ratings remain in force. See [COORD-20261217-PO-010](AGENT_COORDINATION.md#coord-20261217-po-010--wp-003-pager-approval-and-protected-boundary-corrections).

### WP-002/003 app-image corrections — 2026-12-17 UTC

- **RSK-018 / RSK-021 / RSK-034:** Both reviewed app images ship the runtime notices and start cleanly. The exact-image package evidence resolves the two Perl applicability requests and the prior provisional SQLite check. Require the exact rebuilt candidate to pass the same checks and scans. F-018 remains open. Risk ratings and owners stay in force.
- **RSK-019 / RSK-036:** Default metadata registration and production relay configuration remain gated. See [COORD-20261217-PO-009](AGENT_COORDINATION.md#coord-20261217-po-009--app-image-correction-acceptance-and-api-foundation-next-slice).

### WP-003 preview and app-image review — 2026-12-17 UTC

- **RSK-019 / RSK-036:** Section 37 confirms shared relay identity in the tested topology. The metadata-only throttle policy preserves the existing trust boundary. Integrated non-loopback identity and any future protected endpoint policy need their owning evidence.
- **RSK-018 / RSK-021 / RSK-034:** F-031 and F-032 address the aggregate notice omission and startup error. The two Critical Perl matches need built-image evidence before PO disposition. The current official PostgreSQL and Caddy pins still fail F-018. Risk ratings and owners stay in force. See [COORD-20261217-PO-007](AGENT_COORDINATION.md#coord-20261217-po-007--app-image-corrections-and-metadata-throttle-decision).

### WP-003 bounded metadata acceptance — 2026-12-17 UTC

- **RSK-019 / RSK-036:** The correction is verified with the production route closed. Trusted forwarding, worker-local throttling and relay bucket behavior still require disposable evidence before production approval.
- **RSK-018 / RSK-021 / RSK-034:** Candidate runtime-only CI is green. The exact-revision deployment was cancelled. Built-image start and runtime notice inclusion remain open. F-018, F-029 and existing risk ratings remain in force. See [COORD-20261217-PO-006](AGENT_COORDINATION.md#coord-20261217-po-006--wp-003-metadata-slice-acceptance-and-pre-registration-verification).

### WP-003 metadata candidate — 2026-12-17 UTC

- **RSK-019 / RSK-036:** The current metadata route is development/CI only. Worker-local counters and relay client aggregation limit the meaning of the default throttle. Require trusted proxy and multi-worker evidence before production route registration.
- **RSK-018 / RSK-021 / RSK-034:** Production dependency closure and notice contents were checked in CI on the backend candidate. Verify notice inclusion and runtime-only startup on the packaged artifact. Both deployment jobs still fail; F-018 stays open. No risk rating change. See [COORD-20261217-PO-005](AGENT_COORDINATION.md#coord-20261217-po-005--wp-003-metadata-error-pointer-correction-and-throttle-disposition).

### WP-003 contract lock and isolation evidence — 2026-12-17 UTC

- **RSK-009:** Reference PostgreSQL tests now cover the shared contention deadline and rollback. F-029 tracks lock identity collisions before jobs implementation approval. Verify current permission and visibility, isolation and contention at the eventual HTTP gate. No rating reduction.
- **RSK-018 / RSK-021 / RSK-034:** The isolated runtime-only closure excludes schema tooling and passes the locked audit and notices checks. Repeat these checks in the backend candidate. F-018 and existing risk ratings remain in force. See [COORD-20261217-PO-004](AGENT_COORDINATION.md#coord-20261217-po-004--wp-003-contract-lock-and-public-metadata-implementation).

### WP-003 contract revision 4 and foundation — 2026-12-17 UTC

- **RSK-009:** Real PostgreSQL reference evidence supports the tested retry and rollback behavior. Require aggregate wait evidence for F-027 and preserve current authorization checks in the eventual HTTP implementation. No jobs endpoint is served.
- **RSK-018 / RSK-021 / RSK-034:** Pin DRF in the bounded candidate and isolate schema generation from runtime. Verify the runtime-only closure, dependency audit and applicable notices for the candidate. F-018 and all risk ratings remain in force. See [COORD-20261217-PO-003](AGENT_COORDINATION.md#coord-20261217-po-003--wp-003-retry-budget-and-api-dependency-separation).

### WP-003 contract revision 3 — 2026-12-17 UTC

- **RSK-009:** Approve the current authorisation boundary for replay and key handling at design level. F-027 requires database-level evidence that contention and rollback preserve exactly one committed transition and maintain principal isolation. The reference model covers the design; it does not exercise PostgreSQL.
- **RSK-018:** Official image policy and F-018 remain in force. Assess the API framework pins, licences and advisories before product adoption. Risk ratings and ownership stay in force. See [COORD-20261217-PO-002](AGENT_COORDINATION.md#coord-20261217-po-002--wp-003-retry-contract-and-isolated-api-foundation).

### WP-003 contract revision 2 — 2026-12-17 UTC

- **RSK-009:** F-025 requires current authorization before cancellation replay or key probes can affect a response. Require tests that cover permission revocation and changed object visibility at the jobs gate. F-026 requires accurate pagination consistency guarantees for changing data. These are design findings. The current candidate serves no API.
- **RSK-018:** F-018 and the official-image scan gate retain their current treatment. The disposable DRF probe does not constitute runtime dependency acceptance. Risk ratings and ownership stay in force. See [COORD-20261217-PO-001](AGENT_COORDINATION.md#coord-20261217-po-001--wp-003-api-contract-lock-corrections).

### WP-003 contract review — 2026-12-16 UTC

Source: [DEV-018](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7781991290) and [COORD-20261216-PO-006](AGENT_COORDINATION.md#coord-20261216-po-006--wp-003-shell-review-and-contract-corrections). Resolve the HTTP authentication, CSRF origin and compatibility issues before locking v1. Runtime permission and data isolation require implementation evidence at the owning gate. The isolated shell has no protected endpoint implementation. F-018 retains its existing treatment and risk rating.

### F-018 sequencing and recheck — 2026-12-16 UTC

RSK-018 remains open. The earlier official-image hold on WP-002 and v0.1 was superseded by DEC-059/060. The 23 December survey found no passing replacement. DEC-058 authorises isolated WP-003 development while the gate is open. [COORD-20261216-PO-005](AGENT_COORDINATION.md#coord-20261216-po-005--wp-003-development-and-f-018-recheck)

### WP-002 recovery closure and external dependency gate — 2026-12-16 UTC

Source: [DEV-017](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7781075843), [compact evidence](https://github.com/Patgart/AEGIS/blob/f97a967f4d78d42566933cdf1f9539902c50358bda1991b62f2de31a5965e660/docs/architecture/wp-002-evidence/logs/README-run-124e3c8.md) and [COORD-20261216-PO-004](AGENT_COORDINATION.md#coord-20261216-po-004--wp-002-recovery-closure-and-official-image-blocker).

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017, RSK-036 | Interrupted-update refusal and resume are verified for the tested configurations on both architectures. Repins require a new update and recovery check. |
| RSK-018, RSK-021 | The official PostgreSQL and Caddy pins still fail. App SQLite disposition verified only for the tested configuration. DEV owns the manual recheck because the survey is absent on the default branch. Risk ratings stay in force. |

### WP-002 resolve preflight review — 2026-12-16 UTC

Source: [DEV-016](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7778388283), [official-image survey](https://github.com/Patgart/AEGIS/actions/runs/49841603047) and [COORD-20261216-PO-003](AGENT_COORDINATION.md#coord-20261216-po-003--wp-002-resolve-preflight-and-official-image-gate).

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017, RSK-036 | Compose preflight is present. Non-finalizing resolve can quiesce or start database services before required images are confirmed. Correct ordering and test a missing image during an interrupted update. |
| RSK-018, RSK-021 | The official PostgreSQL and Caddy pins still fail the scan gate on both architectures. Preserve digest-linked candidate evidence and the existing pass criteria. No risk ratings lowered. |

### WP-002 Compose pull review — 2026-12-16 UTC

Source: [DEV-015](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7776339389), [official-image survey](https://github.com/Patgart/AEGIS/actions/runs/49830306744) and [COORD-20261216-PO-002](AGENT_COORDINATION.md#coord-20261216-po-002--wp-002-compose-pull-and-scan-recheck).

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | Keep PostgreSQL 18 as the recovery reference while the official scans remain red. Check missing-image preflight and preserve recovery and selected-release state. |
| RSK-018, RSK-021, RSK-036 | App-only release removes third-party runtime redistribution. Selected official PostgreSQL and Caddy digests fail the current gate on both architectures. Ensure verified Compose retrieval and retain release scan requirements. App applicability decisions are limited to the reviewed configuration. |

### WP-002 official image review — 2026-12-16 UTC

Source: [DEV-014](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7738377877), [candidate CI](https://github.com/Patgart/AEGIS/actions/runs/49497126736), [default deployment CI](https://github.com/Patgart/AEGIS/actions/runs/49497126366) and [COORD-20261216-PO-001](AGENT_COORDINATION.md#coord-20261216-po-001--wp-002-official-image-review-and-assignment).

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | Official-origin restore to the prototype replacement passed on both architectures. Repeat supported update and recovery against the approved official product pins. Reserve major-version transitions for explicit migration and recovery review. |
| RSK-018, RSK-021, RSK-036 | Pull verified upstream runtime digests through Compose. The official PostgreSQL and Caddy scan failures are still release blockers. Test unavailable registry/artifact behavior and preserve image attribution, scan evidence and applicable notices for the app payload. No ratings lowered and no risk exception granted. |

### WP-002 integrated candidate review — 2026-12-15 UTC

Source: [DEV-013 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7717843967) at `f3f777781f8d7e9e41b2f1cfada495c0e0ee6d4f24a27cb87749e0ad6f99fe71`, [image-candidate run 49419073202](https://github.com/Patgart/AEGIS/actions/runs/49419073202) and [COORD-20261215-PO-001](AGENT_COORDINATION.md#coord-20261215-po-001--wp-002-candidate-review-and-signed-package-assignment). Risk ratings, owners and release gates remain in force.

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | PO confirmed interrupted finalization, data retention and real pin switching in raw candidate logs. Section 65 verifies a candidate-origin restore. F-019 requires truthful and direct proof of an official-origin backup restored on the replacement image. |
| RSK-018, RSK-036 | Candidate scans have zero fixable gated findings and verified scope refusals. The product manifest currently covers only the app image, with incomplete candidate per-platform provenance. Require verified signed image-role binding and exact product scans. PostgreSQL libxml2 Critical scanner match requires applicability review and any necessary mitigation. |
| RSK-021 | Candidate packaging would make the project responsible for distributed third-party notices and corresponding source. F-020 requires upstream Caddy entry point provenance, parity and attribution. No product licence or risk exception was granted. |

### WP-002 image remediation candidate review — 2026-12-14

Source: [DEV-012 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7716236874) at `70f0b2f6956157bed4135ff9c948f935ac8a260dbeb6a789100f78c6c5ad65e4`, [derived-image study 49407100088](https://github.com/Patgart/AEGIS/actions/runs/49407100088), [product deploy run 49407100118](https://github.com/Patgart/AEGIS/actions/runs/49407100118) and [COORD-20261214-PO-014](AGENT_COORDINATION.md#coord-20261214-po-014--wp-002-review-and-image-candidate-assignment). Risk ratings, owners and release gates remain in force.

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | Source now fails closed if migration quiescence cannot be confirmed and late retry uses the selected database pin. Verify exact-candidate interruption and storage compatibility across real replacement images and preserve post-start writes. |
| RSK-018, RSK-021, RSK-036 | Official pins still fail. The derived study reports zero fixable Critical/High for both images, but PostgreSQL retains one Critical and 90 High matches and Caddy one High. The study inputs are not reproducibly pinned. Candidate provenance, licence/source obligations, signing, maintenance ownership, rollback and per-digest residual review remain open under DEC-054. |

### WP-002 correction and runtime image review — 2026-12-14

Source: [DEV-011 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7714100539) at `71e402b01835edb642e2371488e2c47130ab01dca5e842d92bfeb2dfadcc4ad1`, [deploy run 49391206038](https://github.com/Patgart/AEGIS/actions/runs/49391206038), and [COORD-20261214-PO-013](AGENT_COORDINATION.md#coord-20261214-po-013--wp-002-correction-review-and-image-remediation). Risk ratings, owners and release gates remain in force. No residual risk exception was granted.

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | Persistent finalization intent and new restore-attempt databases address the original late-crash sequence in source. F-015 remains open because classification may proceed without confirmed migration quiescence and late retry reuses previous Compose configuration. Verify with two signed database pins. |
| RSK-018, RSK-036 | F-016 fixes staged artifact verification and host-side record binding in source. Recheck full regressions with accessible raw evidence before accepting the package. |
| RSK-018, RSK-021 | All four images are scanned. The tested run failed on both architectures and DEV reports 70 fixable Critical/High matches in PostgreSQL and 24 in Caddy per architecture. Resolve F-018 through patched images and confirm F-017 candidate-level applicability and scan provenance. |

### WP-002 implementation review — 2026-12-14

Source: [DEV-010 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7710411061) at `1e5db57ee444f76c4dd970567e053a648d8606b49d88d8785d4318a677c1e63a`, [deploy run 49365098539](https://github.com/Patgart/AEGIS/actions/runs/49365098539), and [COORD-20261214-PO-012](AGENT_COORDINATION.md#coord-20261214-po-012--wp-002-implementation-review-and-correction). Risk ratings and owners retained. No residual risk exception granted.

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | The recorded suite exercises interrupted migration and fresh database restore. F-015 confirms the journal cannot reliably reconcile interruption after marker closure or cutover. DEV must verify repeatable finalization with no lost post-cutover writes. |
| RSK-018, RSK-036 | F-016 confirms gaps between release verification and consumption and between recovery evidence and the image actually selected. Verify artifact continuity end to end using disposable, signed fixtures. |
| RSK-018, RSK-021 | Raw app-image evidence shows 0 Critical and 64 High per architecture. F-017 leaves version-bound applicability and scan/SBOM coverage of the other deployed images incomplete. |
| RSK-007, RSK-019, RSK-040 | Both proxy modes, local issuance, service separation and IPv6 have positive CI evidence. Host firewall, public ACME, sizing and final production independence remain separately unverified. |

### WP-002 r3 design review — 2026-12-14

Source: [DEV-009 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7708038239) at `fa8a88778f4228b451eb21e6f711cb722693e5095aa52fb5987c7d3a300547c5`. Probe inputs `71a811c783b4e95d70aa03ea7ff3d264c0cb61c07134fdf055e3caf3c7a5f43b`, [run 49346505621](https://github.com/Patgart/AEGIS/actions/runs/49346505621). Risk ratings and ownership remain in force. PO granted no residual risk exception.

| Risks | Evidence and remaining treatment |
|---|---|
| RSK-016, RSK-017 | Recovery binding and pre-cutover verification demonstrated in the disposable probe. Implement and verify the host-side maintenance interlock, image-digest binding and verified new-database restore. Full-instance files and keys remain WP-009. |
| RSK-018, RSK-021 | Probe scan reports zero Critical and 64 High matches per image, with no fixes reported. Require applicability and disposition on the shipping images, with their SBOM, provenance and licence evidence. |
| RSK-007, RSK-019, RSK-036, RSK-040 | Carry approved proxy and role boundaries into the product and verify both modes, supported networks and operational isolation. The recorded probe does not establish host firewall restrictions, rootless behavior or operating footprint. |

### WP-002 r2 design review — 2026-12-14

Reviewed `0280a786eadf8be50347945b4217216a48d90156fc72378326b121daa62c497d`. The prototype reduces uncertainty. No catalogue risk was closed or re-rated.

| Risk | Evidence and next treatment |
|---|---|
| RSK-008, RSK-007, RSK-036 | Recorded runs on amd64 and arm64 validate separated SQL principals, private app networks and relay mTLS. Confirm production secrets, network policy and fail-closed paths on the implementation revision. |
| RSK-016, RSK-017 | Recovery fixtures cover atomic failure, a partially applied release and a non-atomic failure with fresh restore. F-014 remains open: the compatibility decision must bind its baseline and recovery evidence to the intended update and reject unknown state. |
| RSK-018, RSK-021, RSK-034 | System libpq and its package closure are visible in both SBOMs. Scanner output reports 64 High matches per architecture (63 wont-fix, one not-fixed). Record applicability, alternatives and dispositions at acceptance/release gates. No scanner classification grants a risk exception. |

### WP-002 deployment discovery review — 2026-12-14

Reviewed proposal and disposable probes at `0ac011c1d40194b76d4d27b8513f4da1f86aa669a0924e7a99f61b1ac2d30046`. No catalogue risk was closed or re-rated.

| Risk | Evidence and next treatment |
|---|---|
| RSK-008, RSK-016, RSK-017 | Network isolation and non-root containers were demonstrated, but the probe shared the database bootstrap role with app and migrator. Require separate roles and secrets. One transactional failure rolled back. Review partial upgrade, compatibility checks and recovery from non-atomic failures before relying on image rollback. |
| RSK-007, RSK-019, RSK-036, RSK-040 | Integrated mode renders private backend and edge networks. Existing-proxy mode adds a non-internal network and trusts forwarded proto from a host-only listener. Require an enforceable egress and trusted-proxy boundary. Verify both modes with a real proxy fixture. Limit the optional proxy initializer to one-shot volume ownership only. |
| RSK-018, RSK-021, RSK-034 | Syft produced a candidate inventory with known binary-wheel blind spots. The scanner failed to load its advisory database, system libpq was not built, and the final-stage copy includes build inputs. Require a minimal image, working scan, package provenance, applicable notices and evidence by supported target. |

### WP-001 acceptance risk review — 2026-12-14

The PO accepted WP-001 at `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. No catalogue risk was closed or re-rated.

| Risk | Evidence and next treatment |
|---|---|
| RSK-016, RSK-036 | F-009 is resolved for the disposable probe runner. Both caller-controlled project overrides are refused, the runner generates distinct names and each Compose cleanup invocation is scoped. The non-destructive concurrency test and real-daemon labelled-decoy evidence were reviewed. Shared hostile daemons are outside the authorised operational boundary. Deployment migration and host-operation risk remain open at WP-002. |
| RSK-018, RSK-021, RSK-034 | CI on the accepted bootstrap revision was green. Image supply chain, bundled-library notices and release signing remain at their owning gates. PO runtime replay was unavailable. No independent specialist review was performed for this bounded bootstrap. |
| RSK-019, RSK-040 | WP-002 discovery will evaluate the minimal staged deployment, private service network, host-initiated updates and both HTTPS proxy paths. Preserve deployment simplicity and independence from production mail and DNS. |

### WP-001 preflight correction recheck — 2026-12-14

PO reviewed [PR #3](https://github.com/Patgart/AEGIS/pull/3) at `9e70fc27c87fd21b8236da289d0e0e1cf0c1582c08994bbf2f91c54f0b2580ff`. No catalogue risk was closed or re-rated.

| Risk | Evidence and next treatment |
|---|---|
| RSK-016, RSK-036 | F-008 inventory error handling passed the committed mutation-free refusal checks. F-009 remains: a caller-selected Compose namespace has no exclusive claim between inventory and teardown. Enforce unique namespaces or exclusive ownership and verify the second-run refusal or disjoint ownership without real deletion. Preserve the disposable-daemon restriction. |
| RSK-018, RSK-034 | GitHub reported success for all three exact-head CI runs. PO verified source and logs statically. Local Bash and Docker were unavailable, so the real-daemon guard suite and full replay were not rerun by PO. |

### WP-001 bootstrap implementation review — 2026-12-14

PO reviewed [PR #3](https://github.com/Patgart/AEGIS/pull/3) at `1b219bb49898935cb4697e1cadaec93c92a5b1b2f8255df05a86487b143b073b`. No catalogue risk was closed or re-rated.

| Risk | Evidence and next treatment |
|---|---|
| RSK-016, RSK-036 | F-006 guards now cover deliberate opt-in and known occupied resources. F-008 records a fail-open path when Docker inventory fails. Require refusal before side effects on inventory errors and evidence of isolated project ownership before teardown. No unintended deletion was observed during review. |
| RSK-018, RSK-021, RSK-020 | Exact-head GitHub Actions passed and the intentional red run failed as expected. The scaffold's licence metadata matches DEC-026. Runtime lock SBOM and raw audit logs are bootstrap evidence. Image contents, graph completeness where required, default-branch controls and release signing still have their owning gates. |
| RSK-034 | No independent expert review occurred. Python, Git Bash and Docker runtime checks could not run in the PO Windows session. The PO verified existing hosted runs and the implementation statically. Retain the later expert review gates. |

### WP-001 corrected discovery review — 2026-12-14

PO reviewed corrected candidate `5f387d5589b8af961aef9ead5bc8810228ed9038757873d89e4b0a42a15c8777`. The three lock digests match DEV's replay logs and both backend runs used the documented tuple. No catalogue risk was closed or re-rated.

| Risk | Updated evidence and treatment |
|---|---|
| RSK-002, RSK-018, RSK-020 | Committed replay inputs and raw audits resolve the initial discovery gaps. The pinned checkout source supports SHA-256 initialisation. Actual repository CI and a negative check remain required for WP-001 acceptance. |
| RSK-016, RSK-036 | F-006 identifies a fixed Compose project name in a replay harness that performs volume teardown. Require isolated per-run resources and a refusal-before-cleanup check. The original replay was on a disposable runner. No shared-host harm was observed. |
| RSK-018, RSK-021 | The 14-library binary-wheel inventory helps compare patch ownership. Per-library provenance and licence evidence, image SBOM and actual bundle attribution remain at WP-002/003. |
| RSK-007, RSK-024, RSK-034 | Corrected claims distinguish hardening deviations, sequential delivery and later durability design. Preserve WP-002/007/008/015 tests and expert-review gates. Docker execution remained unavailable to PO. |

### WP-001 discovery evidence review — 2026-12-14

Reviewed [PR #2 evidence](https://github.com/Patgart/AEGIS/tree/e9df9fdd33f5828c249f3a6944b68b2e29cb1b09a95ed00056a19ebcc2fef9b3/docs/architecture/wp-001-evidence) at `e9df9fdd33f5828c249f3a6944b68b2e29cb1b09a95ed00056a19ebcc2fef9b3`. All 40 catalogue entries remain open. No residual rating changed.

| Risk | Evidence and treatment |
|---|---|
| RSK-002, RSK-018, RSK-020 | The committed frontend probe lacks clean-checkout inputs and exact transitive resolution. The Python audit has no raw result in this revision. Require replayable inputs and evidence for the selected bootstrap slice. Verify the pinned checkout and Git-aware tools on this SHA-256 repository in WP-001 CI. |
| RSK-018, RSK-021 | Package metadata screens 33 Python distributions and the candidate npm set. The shipping runtime bundle, wheel-bundled libraries and container image contents require their own inventory. Address runtime bundle attribution at WP-003 and image SBOM, source and notice obligations at WP-002 before distribution. |
| RSK-024 | Probe evidence shows redelivery delay and lost broker messages with surviving DB records. It does not show simultaneous duplicate exclusion or recovery from a broker reset. Require bounded reconciliation, an atomic claim or equivalent and duplicate effects assertions at WP-008/015 under DEC-033. |
| RSK-007, RSK-019, RSK-036, RSK-040 | Base Compose renders a private backend and no published database port. The draft must distinguish proxy→app, backend and approved outbound/ACME flows. Verify the design at WP-002/007 and the core outage at WP-010. |
| RSK-020, RSK-038 | OpenAPI generator support is undeclared for the proposed Django line. Carry the support check and fallback to WP-003. Remote main is current and the local working copy has older Git refs with untracked governance copies. Record remote evidence identities and reconcile only with a non-destructive path. |
| RSK-034, RSK-035 | Docker execution was unavailable to PO and no specialist review was performed. Idle probe readings are descriptive only. Retain the later independent review and representative benchmark gates. |
