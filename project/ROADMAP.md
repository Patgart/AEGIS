# AEGIS — Product Development Roadmap

| Field | Value |
|---|---|
| Version | 1.0 |
| Status | v0.1 delivery underway; milestone acceptance pending |
| Owner | Product Owner (PO) |
| Implementation | Developer (DEV) |
| Location | `project/ROADMAP.md` |
| Governing documents | [VISION.md](VISION.md), [REQUIREMENTS.md](REQUIREMENTS.md), [AGENTS.md](../AGENTS.md) |
| Release model | Incremental, gate-driven; one PO and up to five parallel DEV streams |

## 1. Purpose and delivery principles

This roadmap defines the sequence, dependencies and release gates for the approved AEGIS product scope. REQUIREMENTS.md remains authoritative for individual requirements and verification. [BACKLOG.md](BACKLOG.md) translates milestones into reviewable work packages. The human project owner retains authority over material scope, licensing and risk changes.

AEGIS delivers enterprise-grade email and DNS security with homelab-grade deployment simplicity. The first usable product must balance DNS monitoring and email authentication analytics. Advanced features extend the same platform rather than introducing unnecessary services.

- Under DEC-080 continuously integrate accepted work through reviewed main candidates. Record scope actually on main. The three verification levels do not replace the exact milestone candidate, release evidence or publication authority.
- Up to five parallel streams under DEC-087. Integration and acceptance follow package dependencies. PO can review and plan while DEV continues approved work. Under DEC-077 group ready work by verifiable user or operator outcome. Internal tasks do not create review gates. Track progress by remaining acceptance criteria and unresolved decisions.
- P0: foundational or release-blocking; P1: planned capability; P2: lower sequencing priority, not permission to omit a confirmed requirement.
- No calendar dates or effort commitments until DEV estimates approved work packages against actual capacity. Progress is measured by accepted evidence, not elapsed time or generated code.
- All milestones are planned. Initial delivery assignments are cumulative; later stages extend earlier capabilities without removing their acceptance obligations.
- Security, tests, documentation, backup/recovery and supply-chain controls are continuous. Never enable a feature before its prerequisite controls are verified.
- Keep the default deployment a single-host Docker Compose stack; new services require an ADR and PO approval. No AI, inline mail/DNS enforcement, automatic production changes or MSP tenancy.

## 2. Release overview

| Milestone | Focus | Priority | Dependency | Status |
|---|---|---|---|---|
| v0.1 | Secure platform foundation | P0 | Repository bootstrap and architecture approval | In progress |
| v0.2 | Balanced email/DNS MVP | P0 | v0.1 | Planned |
| v0.3 | Advanced email security | P1 | v0.2 | Planned |
| v0.4 | DNS security and attack surface | P1 | v0.3; shared assessment and scope controls | Planned |
| v0.5 | Threat intelligence and security operations | P1 | v0.4; shared assets and findings | Planned |
| v0.6 | Enterprise integrations | P1 | v0.5; identity and connector contracts | Planned |
| v0.7 | Reporting and operational maturity | P1 | v0.6; evidence and operational foundations | Planned |
| v0.8 | Performance and hardening | P0 | v0.7; early benchmarks and regression suites | Planned |
| v1.0 | Production-ready stable release | P0 | v0.8 and all stable-release gates | Planned |

```mermaid
flowchart LR
  A[v0.1 Foundation] --> B[v0.2 MVP] --> C[v0.3 Email] --> D[v0.4 DNS and exposure] --> E[v0.5 Intelligence] --> F[v0.6 Integrations] --> G[v0.7 Operations] --> H[v0.8 Validation] --> I[v1.0 Stable]
```

The default sequence sets integration and acceptance order. PO may start isolated work earlier under DEC-087 and may pull forward a bounded prerequisite (e.g. OIDC for an enterprise pilot) with documented impact and without bypassing prior security gates.

## 3. Milestone delivery plans

The numbered slices below are sequencing guidance, not a second backlog or approved work package IDs. The PO will split each slice into independently testable work packages and link requirements, dependencies and acceptance tests. Exit gates supplement rather than replace the verification criteria in REQUIREMENTS.md.

### v0.1 — Platform foundation

**Objective:** Establish a secure, reproducible, maintainable deployment before developing security modules.

**Implementation sequence**

1. WP-001 repository and architecture discovery. Review dependency/licence compatibility, initial trust boundaries and draft ADRs. Establish approved repository conventions, CI, lockfiles and secret scanning after readiness approval.
2. Docker Compose, shared application image, PostgreSQL, PostgreSQL-based job runner (DEC-090), controlled migrations, integrated/external HTTPS proxy, private service networks and persistent storage.
3. Django/DRF and React/TypeScript foundation; versioned API, design system, internationalisation, light/dark/system appearance.
4. Secure first-start enrolment, local users, TOTP, emergency administrator, sessions, granular RBAC and scoped service accounts. Establish object-scope permission contract before asset APIs.
5. Organisation settings, audit events, encrypted credentials and key lifecycle, proxy/CA/resolver configuration, outbound controls and restricted-network operation.
6. Job execution foundation, health/readiness, metrics, redacted logs and diagnostics; local encrypted backups, fresh-instance restore, host-side update and recovery documentation.

**Exit gate**

- Clean installation and secure enrolment; no default password or unauthenticated setup race.
- Authentication, token revocation, authorisation, audit and secret redaction tests pass.
- Core service failure is visible; database migrations, backup and full restoration including key material are demonstrated.
- Architecture and operational documentation accepted. Independent lab mail and DNS continue during core AEGIS shutdown (SC-19, core-only scope). No release-blocking security issues.

**Traceability:** 17 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.2 — Balanced security MVP

**Objective:** Deliver a working end-to-end monitoring product covering both email and DNS.

**Implementation sequence**

1. Unified asset inventory, normalisation, groups, classifications, criticality, ownership, CSV/JSON import, basic search/export and guided onboarding.
2. Versioned check contract, policies and overrides, explicit scope, kill switch, egress protection, durable jobs and adaptive scheduling; evidence provenance and dependent reassessment.
3. DNS query collection, record inventory, snapshots, MX/NS changes, diffs and basic misconfiguration checks. Prepare DNS perspective identity for later split-horizon work.
4. SPF, known DKIM selector and DMARC assessments; MX discovery; stable findings, severity, state transitions, verified resolution and recurrence.
5. RUA ingestion via manual upload, IMAP, Graph and authenticated REST submission; multiple mailboxes, bounded archives, deduplication, historical import and failed-payload isolation.
6. DMARC analytics, source identification, initial versioned scores, coverage/freshness/confidence, dashboards, scoped exports, notifications and configurable retention.
7. Early representative ingestion and DNS benchmarks, query plans, queue recovery, scope regression tests, installation and recovery smoke tests.

**Exit gate**

- One domain can be onboarded, assessed and continuously monitored; observed configuration does not silently become an approved baseline.
- All assigned v0.2 collectors and import paths are verified; duplicate/conflicting reports do not inflate counts.
- DNS errors are not misconfigurations; fail/error/pass/fail fixtures validate finding lifecycle.
- Authorisation and scope checks cover API, jobs, evidence, searches, aggregates and exports.
- Initial performance evidence recorded; backup/restore and core outage independence verified.

**Traceability:** 54 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.3 — Advanced email security

**Objective:** Expand authentication investigation, transport assessment and safe configuration assistance.

**Implementation sequence**

1. Sender enrichment, identities, classification, approval rules, cross-domain correlation, new/unused sender observations and data quality indicators.
2. SPF dependency visualisation and optimisation warnings; DKIM discovery/guidance; DMARC generation, readiness, historical simulation and manually applied rollout tracking.
3. Opt-in RUF ingestion with encrypted storage and restricted permissions; TLS-RPT parsing and analytics; header analysis with trusted-evidence distinctions.
4. MTA-STS monitoring, policy generator and export; DANE/TLSA, BIMI, SMTP/TLS checks and optional bounded synthetic delivery tests.
5. Optional independently deployable MTA-STS host with approved authenticated publication, atomic versioning, rollback and external retrieval verification.

**Exit gate**

- Protocol fixtures and authoritative specification references validated.
- RUF disabled by default; malicious payload, retention and scoped-access tests pass.
- Configuration assistants do not write production DNS; simulation limits and delivery uncertainty visible.
- Optional MTA-STS service has no core DB/credential access and serves last policy during core outage; publication and rollback tested.

**Traceability:** 30 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.4 — DNS security and external attack surface

**Objective:** Extend DNS perspectives and discover exposure without expanding authorised scope.

**Implementation sequence**

1. Internal/public DNS views, custom resolvers, authoritative queries, multi-resolver and split-horizon comparison, propagation and delegation/glue checks.
2. DNSSEC chain validation, wildcard handling, dependency mapping and DNSSEC recommendations.
3. Passive subdomain/Certificate Transparency collection, asset provenance and relationship mapping; controlled active discovery only after explicit approval.
4. Authorised HTTP/HTTPS endpoint checks, certificate validity/expiry and registration expiry monitoring; dangling dependencies and versioned potential takeover fingerprints.

**Exit gate**

- DNSSEC fixtures distinguish secure, insecure, bogus and indeterminate; resolver failures and intended split horizon handled correctly.
- Discovery cannot expand scope; IPv4/IPv6, redirect, rebinding, rate and kill-switch tests pass.
- Takeover findings express potential risk and evidence; no exploitation or resource claiming.
- Inventory completeness and expiry availability limitations visible.

**Traceability:** 23 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.5 — Threat intelligence and security operations

**Objective:** Turn observations into prioritised, auditable operational workflows.

**Implementation sequence**

1. Optional reputation providers, RDAP/WHOIS, ASN/geographic enrichment, intelligence feeds and redistribution review; IOC provenance, expiry, revalidation and allowlists.
2. Typosquatting and IDN homograph detection with passive external analysis, notes and investigation history.
3. Advanced finding assignment, comments, evidence, deadlines, SLAs, bulk actions, risk acceptance and false-positive decisions; configurable approval workflows and cross-domain correlation.
4. Versioned configuration baselines and declarative custom checks with bounded evaluation; planned DNS changes, approved windows and unexpected-change findings.
5. Advanced technical posture/residual risk scoring, critical caps, criticality and configurable weights; saved views, global search, relationship graphs and timelines.
6. Notification routing, suppression/deduplication, digests and scoped notification/finding API.

**Exit gate**

- Provider terms and data provenance documented; missing or stale feed results do not imply safety.
- Approval expiry, four-eyes mode, severity override and false-positive lifecycle tests pass.
- Baseline and custom check versioning, scope and resource limits verified.
- Technical posture retains accepted weaknesses; score coverage and residual risk are distinct.

**Traceability:** 34 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.6 — Enterprise integrations

**Objective:** Connect existing infrastructure through supported, least-privilege interfaces.

**Implementation sequence**

1. Validate connector contract, supported versions and documented permission/network matrix; Microsoft 365/Exchange Online and on-premises Exchange management integrations.
2. Microsoft DNS, Cloudflare, Azure DNS, AWS Route 53, Google Cloud DNS, PowerDNS, BIND zone import, authorised zone transfer and constrained generic REST connectors.
3. OIDC/Entra ID, LDAP/AD and SAML; scoped group mapping, advanced domain permissions, emergency local access and identity failure recovery.
4. Microsoft Teams and Syslog notification delivery, retry and delivery health; end-to-end enterprise integration fixtures.

**Exit gate**

- Connector permissions are read-only where applicable; no dynamic DNS update capability.
- Supported transports and versions, credential rotation and failure handling documented and verified.
- External identity flows, invalid assertions, group scope, token/session revocation and local recovery tested.
- Live integration claims limited to actually tested systems; fixture-only coverage labelled.

**Traceability:** 14 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.7 — Reporting and operational maturity

**Objective:** Complete compliance, reporting and maintainability capabilities.

**Implementation sequence**

1. Executive/technical dashboards, role defaults, configurable widgets, source/change/expiry/health views, deterministic summaries and scheduled PDF exports.
2. Versioned BSI IT-Grundschutz, ISO 27001 and NIS2 mappings after rights review; custom frameworks, control status, manual/automatic evidence, auditor access and evidence packages.
3. Local/mounted/S3 backup destinations, retention schedules, failure notifications, UI restore management and scheduled isolated integrity validation.
4. Stable update discovery, release notes, compatibility checks, pre-update backup and signature verification; offline install/update packages, AMD64/ARM64 and IPv4/IPv6 matrix.
5. Expanded diagnostics, operational documentation and disconnected-mode usability.

**Exit gate**

- Reports and evidence exports are accurate, authorised, redacted and do not claim certification.
- All supported backup destinations and fresh-instance recovery tested; encryption key recovery documented.
- Offline installation/update and platform matrix verified; unavailable internet-dependent features clearly marked.
- Invalid release signatures rejected; upgrade/recovery procedure and operational docs accepted.

**Traceability:** 14 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v0.8 — Performance and hardening

**Objective:** Validate the integrated platform against approved workloads and release security criteria.

**Implementation sequence**

1. Approve workload fixtures, hardware, duration, report volumes, DNS perspectives, discovery, retention and performance thresholds; run small deployment and 1,000-domain tests.
2. Optimise measured bottlenecks in ingestion, database indexes/partitioning, query latency, scheduling, worker concurrency and queue recovery; avoid unproven infrastructure additions.
3. Run complete threat-model regressions, parser fuzzing, RBAC matrix, egress/scope, secret exposure, supply-chain and accessibility checks.
4. Exercise backup/restore, failed migrations, updates, offline releases, core outage and optional MTA-STS independence; review docs, licence inventory, SBOM and signed artifacts.

**Exit gate**

- Approved workload and performance criteria met or formally escalated; no unsupported capacity claim.
- All release-blocking security findings resolved and independently reviewed where warranted.
- Recovery, update, platform and offline test evidence accepted; no unreviewed migrations.
- Release candidate and remaining limitations documented against exact revision.

**Traceability:** 0 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

### v1.0 — Production-ready stable release

**Objective:** Release only after the confirmed product scope and release gates are satisfied.

**Implementation sequence**

1. Reconcile every requirement with accepted work packages and evidence; resolve outstanding failures and obtain authorised scope changes for any deferral.
2. Validate candidate reproducibility, signed images and SBOM, source/licence obligations, installation/update/recovery docs, release notes and known limitations.
3. PO reviews exact candidate revision and records acceptance; human owner authorises public distribution where required. Establish maintenance and vulnerability response backlog.

**Exit gate**

- All confirmed requirements accepted or explicitly deferred by authorised change; no unresolved release-blocking issues.
- All applicable NFR, SEC and TGT criteria have recorded evidence and approved thresholds.
- Signed artifacts, signature verification, SBOM, source availability, documentation and recovery evidence complete.
- F-018 closed through [WP-075](BACKLOG.md#wp-075--official-runtime-image-release-gate) with reviewed official-image evidence for the exact v1.0 candidate.
- PO acceptance recorded; publication not assumed or performed by this roadmap.

**Traceability:** 0 requirements assigned directly in REQUIREMENTS.md; see section 4. All applicable cross-cutting and earlier requirements remain binding.

## 4. Requirement-to-milestone traceability

The following index reproduces the initial milestone assignments in REQUIREMENTS.md. It is not a completion count. Cross-cutting NFR, SEC and TGT entries are tracked separately and apply throughout. Broad requirements may have incremental slices, but partial delivery cannot be recorded as full acceptance.

| Milestone | Assigned IDs | Count |
|---|---|---:|
| v0.1 | INT-001, ADM-001, ADM-002, ADM-004, ADM-005, ADM-008, ADM-012, ADM-013, ADM-014, ADM-015, ADM-016, ADM-018, ADM-019, ADM-020, ADM-021, ADM-022, CORE-012 | 17 |
| v0.2 | AST-001, AST-002, AST-003, AST-006, AST-007, AST-008, AST-009, AST-011, AST-014, AST-015, AST-016, EML-001, EML-002, EML-003, EML-004, EML-005, EML-006, EML-007, EML-008, EML-026, DNS-001, DNS-002, DNS-003, DNS-004, DNS-014, DNS-015, DNS-016, DNS-020, FND-001, FND-002, FND-003, FND-004, FND-005, ANA-001, ANA-002, ANA-003, ANA-009, INT-002, INT-003, INT-004, INT-005, INT-006, INT-018, NTF-001, ADM-007, CORE-001, CORE-002, CORE-003, CORE-006, CORE-007, CORE-008, CORE-009, CORE-010, CORE-011 | 54 |
| v0.3 | EML-009, EML-010, EML-011, EML-012, EML-013, EML-014, EML-015, EML-016, EML-017, EML-018, EML-019, EML-020, EML-021, EML-022, EML-023, EML-025, EML-027, EML-028, EML-029, CFG-001, CFG-002, CFG-003, CFG-004, CFG-005, CFG-006, CFG-007, CFG-008, CFG-009, CFG-010, CFG-012 | 30 |
| v0.4 | AST-005, AST-010, AST-012, DNS-005, DNS-006, DNS-007, DNS-008, DNS-009, DNS-010, DNS-011, DNS-012, DNS-013, EAS-001, EAS-002, EAS-003, EAS-004, EAS-005, EAS-006, EAS-007, EAS-008, EAS-009, EAS-010, CFG-011 | 23 |
| v0.5 | AST-013, EML-024, DNS-017, DNS-018, DNS-019, TI-001, TI-002, TI-003, TI-004, TI-005, TI-006, TI-007, TI-008, TI-009, TI-010, TI-011, CFG-013, FND-006, FND-007, FND-008, FND-009, FND-010, FND-011, ANA-004, ANA-005, ANA-010, ANA-011, NTF-003, NTF-004, NTF-005, NTF-006, ADM-006, CORE-004, CORE-005 | 34 |
| v0.6 | AST-004, INT-007, INT-008, INT-009, INT-010, INT-011, INT-012, INT-013, INT-014, INT-015, INT-016, INT-017, NTF-002, ADM-003 | 14 |
| v0.7 | ANA-006, ANA-007, ANA-008, CMP-001, CMP-002, CMP-003, CMP-004, CMP-005, CMP-006, CMP-007, ADM-009, ADM-010, ADM-011, ADM-017 | 14 |
| v0.8 | Cross-cutting validation and stable release gates | 0 |
| v1.0 | Cross-cutting validation and stable release gates | 0 |
| **Total** | Initial milestone-assigned requirements | **186** |

### 4.1 Cross-cutting verification schedule

| Requirement family | First applicable gate | Expanded/final evidence |
|---|---|---|
| NFR-001–002, 006–008, 010–014, 016–017, 019 | v0.1 foundation; repeat on changes | v0.7–v1.0 operational validation |
| NFR-005 | v0.1 core outage test (WP-010, SC-19) | v0.2 regression and v0.3 isolated MTA-STS outage test, repeated as applicable |
| NFR-018, 020 | v0.1 design; v0.2 functional tests | v0.3–v1.0 regression |
| NFR-003–004 | v0.2 early benchmarks | v0.8 full workload; v1.0 acceptance |
| NFR-009, 015 | Design from v0.1; test supported artifacts/workflows as delivered | v0.7 matrix; v0.8 accessibility and final validation |
| SEC-001–003, 005–010, 014 | v0.1 foundational controls and review | Every affected feature and release |
| SEC-004, 013 | Before ingestion/active assessment in v0.2 | v0.3–v0.8 expanded abuse tests |
| SEC-011–012 | Before optional MTA-STS/RUF in v0.3 | v0.8 regression and v1.0 acceptance |
| TGT-001, 004, 006–007 | v0.1 initial evidence; every candidate as applicable | v0.8–v1.0 verified targets |
| TGT-002–003, 005 | v0.2 onboarding, dashboard and ingestion | v0.8–v1.0 verified targets |

### 4.2 Dependency and scope reconciliation

- Graph collection, authenticated REST submission, in-app/email notifications, scoped exports and basic inventory search are assigned to v0.2 in REQUIREMENTS.md. Earlier vision language calls some prioritised additions; this roadmap treats the SRS assignments as the planning baseline and requires explicit PO resolution before any deferral.
- v0.2 onboarding requires baseline preview and explicit approval (AST-016); the full versioned baseline engine (CORE-005, CFG-013) follows in v0.5. Implement a bounded preview/approval representation early, with a migration path; do not imply full baseline support before acceptance.
- Establish domain scope and object permission checks in v0.1/v0.2, not v0.6. Enterprise identity and advanced group mapping extend, rather than introduce, isolation.
- Implement the DNS view identity and configured resolver foundation early to support public/internal distinctions; full perspective comparison and split-horizon behaviour remains v0.4.
- Early sender identification and aggregate report analytics precede advanced enrichment and approval workflows; v0.3 enrichment can use a minimal provider interface before v0.5 intelligence expansion.
- v0.2 lifecycle supports basic states; expiring risk acceptance, approval and false-positive suppression expand in v0.5. Do not expose unsafe unapproved suppression or self-approval in the interim.
- Initial scores require explicit unknown/stale coverage treatment from v0.2; advanced weighting, score caps and residual risk follow in v0.5.
- Release signature/SBOM obligations apply to public releases even before v0.7 in-app update verification. Use host-side verification until the advanced UI workflow is available.

## 5. Engineering decision gates

| Decision / validation | Required before | Owner and evidence |
|---|---|---|
| Exact AGPL variant (DEC-026) | Human approval recorded. Verify project licence metadata before WP-001 acceptance | Human owner selected AGPL-3.0-only on 2026-12-14 |
| Stack versions, compatibility, AGPL dependency review and repository/CI conventions (DEC-027) | WP-001 implementation readiness for the affected scope | DEV evidence and PO-approved decision/ADRs |
| Data schema, API/auth contracts, encryption key lifecycle, backup consistency | Relevant v0.1 work | ADR, migration/restore and permission tests |
| PostgreSQL job runner (DEC-090), durable job design | v0.1 job foundation | Integration and interruption tests |
| Egress, resolver and proxy policy (DEC-032) | WP-007 in v0.1. Extend for WP-014 in v0.2 and before later consumers | ADR and controlled validation fixtures |
| Asset identity, DNS view semantics, policy precedence and fingerprinting | v0.2 affected work | ADRs and negative fixtures |
| Initial scoring formula, evidence thresholds and representative workload | v0.2 scoring/benchmarks | Versioned scoring spec and benchmark plan |
| Protocol standards and RUF privacy controls; MTA-STS publication protocol | v0.3 affected work | Standards references, threat model and approval |
| DNSSEC trust model (DEC-042) | WP-031 in v0.3 for DANE. Extend at WP-038 in v0.4 | Trust-chain and failure fixtures |
| Active discovery limits (DEC-044) | WP-041 in v0.4, after WP-014 scope controls | Scope fixtures |
| Intelligence source terms, custom check schema and approval/scoring rules | v0.5 affected work | Rights review, bounded evaluation tests |
| Supported Exchange/DNS/identity interfaces and permissions | v0.6 affected work | Connector capability matrix |
| Release signing trust (DEC-050) | WP-010 or first public distribution, whichever is earlier. Expand at WP-068 | Trust model and signature verification evidence |
| Compliance content redistribution and offline package format | Before affected distribution, no later than their respective v0.7 gates | Rights and offline package verification |
| Final workload, RPO/RTO, security and accessibility pass thresholds | Before v0.8 formal validation | PO-approved test plan |

These are decision deadlines, not completed decisions. Significant changes require the decision log and ADR process in AGENTS.md.

## 6. Performance and operational validation

Proposed targets inherited from the vision/SRS: installation under 10 minutes with prerequisites and images available; domain registration under 2 minutes excluding asynchronous checks; small deployment 2–4 GB RAM; standard dashboard p95 under 2 seconds under defined load; 1,000 managed domains; default RPO 24 hours and standard recovery RTO 2 hours. These are not measured guarantees.

Start workload testing in v0.2. Define report arrival bursts, rows per report, query targets per domain, resolver perspectives, check frequency, discovery volume, retention, concurrent UI users, hardware and test duration. Use synthetic or sanitised fixtures. Record ingestion throughput, queue lag, memory/CPU, storage growth, query latency and recovery after interruption. Compare like-for-like benchmark revisions and document measurement limits. Formal release-scale testing occurs in v0.8; do not wait until then to identify architectural bottlenecks.

## 7. Release governance and evidence

A milestone progresses from Planned to In Progress, Ready for Review and Accepted only when the PO records evidence against an exact revision. Blocked is an explicit state; it is not acceptance. Use the work-package states and handoff format in AGENTS.md. PO may reject a milestone or return work to DEV; DEV cannot self-accept.

For every release candidate record:

- Candidate tag/commit, milestone scope, requirement IDs and accepted work packages.
- Applicable tests with actual passed, failed, skipped and unexecuted results; migration, recovery and security evidence.
- Dependency/licence review, SBOM, signed release artifacts and verification results; known limitations and residual risks.
- Installation, upgrade, rollback and release notes; PO acceptance or rejection against the exact revision.
- Human owner approval for material risk/scope changes or distribution as applicable.

A development milestone can be accepted without public publication. Do not present pre-stable releases as production-ready. No release may bypass the Definition of Done or hide failed security gates. Exceptions require documented authority; critical security exposure must be resolved rather than silently deferred.

## 8. Prioritisation and change control

DEC-066 permits each package to proceed and be accepted independently while WP-002 is open. Verify the deployment behaviours actually used. Prioritise WP-004 operator integration and the remaining v0.1 implementation. Pause speculative discovery beyond WP-015 until v0.1 implementation is complete. WP-010 still requires WP-002 acceptance and passing candidate gates before v0.1 approval.

PO maintains BACKLOG.md and selects the next smallest dependency-ready work package. Evaluate DEC-060 after every review, including Changes Requested and Blocked. With zero applicable open Critical or High findings, the PO may mark the next package Ready and assign it without waiting for prior package acceptance. Medium and Low findings stay with their owner and verification plan. Limit the assignment to work whose dependencies and approvals are satisfied. F-018 belongs to WP-075 and gates only acceptance and integration of the WP-075 implementation commit and the v1.0 release. Document disposition and follow-up for remaining Medium or Low findings, and retain applicable acceptance and release gates. DEV estimates complexity and reports blockers, test evidence and trade-offs. Prefer security and dependency blockers, then milestone-critical vertical slices, then operational improvements and lower-priority capabilities. Do not open unrelated future epics simply to increase visible activity.

Changes to milestone assignments require the affected requirement IDs, rationale, risk, dependency impact, new acceptance conditions and decision reference. Update REQUIREMENTS.md, ROADMAP.md, BACKLOG.md and acceptance criteria consistently where appropriate; preserve historical decisions. Human owner approval is required for material scope, licence or risk changes. Do not silently drop P2 or optional-to-enable features from stable scope.

## 9. Current execution status and next action

- Active milestone: v0.1 — implementation in progress.
- WP-001 accepted at `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. WP-003 shell/API and WP-002 deployment functionality independently accepted at `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4` under DEC-066/067.
- 26 December 2026 · DEC-095 · [PO-036](AGENT_COORDINATION.md#coord-20261226-po-036--wp-004-accepted-revision-6-lock). WP-004 accepted at 5cbc557. Revision 6 lock approved. Integration order: WP-006, WP-005, WP-008, WP-007. No release approval.
- Earlier on 26 December 2026 · DEC-085 · [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration). WP-004 In Progress. F-105/106 closed at baad031. Standard product integration assigned. Activation and revision 6 lock await actual product verification. WP-005 R15 design reviewed, implementation awaits WP-004.
- Earlier on 26 December 2026 · DEC-084 · [PO-003](AGENT_COORDINATION.md#coord-20261226-po-003--wp-004-scan-review-and-installation-proof). WP-004 Changes Requested at 6d5ec22. F-100/103/104 closed in scope. F-105 High scan evidence and F-106 Medium clean installation proof remain open. Revision 6 lock, product activation and WP-005 remain gated.
- Earlier on 26 December 2026 · DEC-083 · [PO-002](AGENT_COORDINATION.md#coord-20261226-po-002--wp-004-custody-corrections-and-integrated-candidate). WP-004 Changes Requested at f7cc9d5. F-101/102 closed in isolation. F-103 High, F-104 and F-100 Medium open. DEV corrects custody and case verification before proving the disposable integrated candidate. Revision 6 lock, product activation and WP-005 remain gated.
- Earlier on 26 December 2026 · DEC-082 · [PO-001](AGENT_COORDINATION.md#coord-20261226-po-001--wp-004-recovery-custody-and-verification). WP-004 Changes Requested. DEV-099 installer F-099 closed in isolation. F-100–102 remain Medium. DEV combines CI, fixture and setup corrections with isolated key custody, recovery and browser integration. No production activation, revision 6 lock or WP-005 implementation.
- Earlier on 25 December 2026 under [PO-012](AGENT_COORDINATION.md#coord-20261225-po-012--installer-and-ci-review). DEV-098 Changes Requested. PO-013 combines installer refusal tests, verification cost reduction and isolated setup. No product activation. Establish a clean integration candidate before main integration. Keep WP-010 and WP-075 obligations separate.
- 25 December 2026 under [PO-009](AGENT_COORDINATION.md#coord-20261225-po-009--isolated-session-acceptance). WP-004 isolated session storage accepted, F-097 closed. Next prove installer-managed invalidation before identity activation. WP-004–010 remain open for v0.1. No release approval.
- 25 December 2026 under [PO-007](AGENT_COORDINATION.md#coord-20261225-po-007--session-proof-review). DEC-075 approves WP-004 isolated session adoption. F-097 and integrated invalidation remain open. No product activation. WP-001–003 accepted in scope. v0.1 still requires operator access, remaining foundation packages and WP-010 candidate evidence.
- 25 December 2026 under [PO-005](AGENT_COORDINATION.md#coord-20261225-po-005--isolated-identity-review). WP-004 fixture evidence reviewed. Changes Requested on session storage and draft parity. No product route, contract lock or new issuance. WP-010 retains backup, recovery and image checks. WP-075 survey refreshed without a passing candidate.
- Earlier on 25 December 2026 under [PO-003](AGENT_COORDINATION.md#coord-20261225-po-003--edge-replacement-acceptance). WP-004 O1 proxy and installer prerequisite accepted. DEV advances to isolated identity runtime and contract verification. Product exposure, recovery, migration and the revision 6 lock remain gated. WP-010 retains application scans, WP-075 retains official image qualification. No milestone approval.
- Earlier on 25 December 2026 under [PO-001](AGENT_COORDINATION.md#coord-20261225-po-001--network-transition-review). WP-004 O1 Changes Requested. Readiness test corrected. One applicable High prevents new issuance. DEV corrects late container handling and network reconciliation instructions. WP-010 retains candidate checks. No milestone approval.
- 24 December 2026 under [PO-012](AGENT_COORDINATION.md#coord-20261224-po-012--provenance-and-recovery-review). WP-004 recovery evidence accepted for the current installer. DEV PO-013 implements DEC-071 and repeats recovery on the changed network lifecycle. F-091 High and F-093 Medium remain open. No new issuance or release approval.
- Earlier on 24 December 2026 under [PO-010](AGENT_COORDINATION.md#coord-20261224-po-010--network-correction-review). WP-004 remains v0.1. F-092 closed, F-091 High prevents new issuance. DEV corrects network attribution and readiness verification under PO-011. WP-010 retains release evidence. No milestone approval.
- Earlier on 24 December 2026 under [PO-008](AGENT_COORDINATION.md#coord-20261224-po-008--edge-and-job-review). WP-004 O1 Changes Requested. DEV corrects network ownership and topology validation before further integration. F-091 blocks new issuance. WP-015 offline corrections closed, runtime gated on WP-014. No milestone approval.
- Earlier on 24 December 2026 under [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). WP-004 proxy integration only is Ready. F-086–088 closed in models. WP-015 corrections retained, no WP-016 discovery. F-076 Low, O1, recovery, SC-19, exact-image scans, signing and v0.1 acceptance outstanding. WP-075 survey completed on 23 December without a passing candidate.
- Outstanding verification: integrate the accepted WP-001 tree via a reviewed main-target candidate. The v0.1 milestone and release gates remain outstanding.

This roadmap sets delivery order and release conditions. It does not create GitHub issues, commit code, assign calendar dates or assert completed implementation.
