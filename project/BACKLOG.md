# AEGIS — Prioritised Development Backlog

| Field | Value |
|---|---|
| Version | 1.0 |
| Status | WP-001–003 accepted in scope. WP-004 edge prerequisite accepted. WP-004 In Progress. DEC-085 and COORD-20261226-PO-004 govern the next combined outcome. Release approval outstanding. |
| Owner | Product Owner (PO) |
| Implementation | Developer (DEV) |
| Location | `project/BACKLOG.md` |
| Governing documents | [VISION.md](VISION.md), [REQUIREMENTS.md](REQUIREMENTS.md), [ROADMAP.md](ROADMAP.md), [AGENTS.md](../AGENTS.md) |

## 1. Execution rules

Follow [DEC-080 delivery](DELIVERY.md). WP-001 landed as f604d95. WP-002/003 remain drafts #7/#8. PR #5 integrated delivery controls into DEV. 26 December 2026 · DEC-085 · [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration). WP-004 In Progress. F-105/106 closed at baad031. Standard product integration assigned. Activation and revision 6 lock await actual product verification. WP-005 R15 design reviewed, implementation awaits WP-004.

This backlog translates the approved product scope into ordered, reviewable work packages. The PO owns readiness, priority, acceptance and changes; DEV owns implementation and evidence. Up to five streams are active under DEC-087. Entries remain **Proposed** until readiness prerequisites are met. The bounded WP-001 discovery assignment is recorded in [AGENT_COORDINATION.md](AGENT_COORDINATION.md).

Use `Proposed → Ready → In Progress → Ready for Review → Accepted`; additional states: Blocked, Changes Requested, Deferred, Cancelled. Evaluate DEC-060 after every review, including Changes Requested and Blocked. With zero applicable open Critical or High findings, the PO may mark the next package Ready and assign it without waiting for prior package acceptance. Medium and Low findings stay with their owner and verification plan. Limit the assignment to work whose dependencies and approvals are satisfied. Define acceptance criteria and record the PO disposition before assignment. Mandatory acceptance, security and dependency gates still apply. F-018 belongs to WP-075 and gates only acceptance and integration of the WP-075 implementation commit and the v1.0 release. Under DEC-077 DEV organises internal tasks freely within assigned scope. PO approval and stable IDs are needed for a formal package split. For every active package show the remaining criteria, what is authorised together and which decisions prevent completion. Dependencies below govern integration and acceptance. Isolated implementation may start earlier when the PO authorises it under DEC-087. DEC-066 authorises the verified WP-002 baseline for every package, directly and transitively. Its open status never blocks another package. Document concrete interface or evidence gaps separately. Prioritise WP-004 integration, then v0.1 implementation. Pause speculative discovery beyond WP-015 until v0.1 implementation is complete. All prior milestone gates apply. P0 = blocking foundation/security/release gate, P1 = planned capability, P2 = lower sequencing priority, not optional scope. No dates or effort estimates are assumed.

The WP identifiers in this document supersede the illustrative work-package numbering in the earlier conversation; requirement IDs and roadmap milestones are unchanged. Do not reuse IDs. Record changes in the decision log and update requirement/roadmap links together.

All packages inherit applicable NFR, SEC and TGT requirements and the Definition of Done. Cross-cutting links below identify explicit verification anchors, not exclusive ownership or permission to defer controls. Later integration, reporting and security gates do not postpone controls needed by earlier functionality. Tests and evidence must use authorised fixtures or explicitly approved environments; no live provider success is assumed.

## 2. Milestone overview

| Milestone | Packages | Direct requirements | State |
|---|---:|---:|---|
| v0.1 | 10 | 17 | In Progress |
| v0.2 | 16 | 54 | Planned |
| v0.3 | 10 | 30 | Planned |
| v0.4 | 8 | 23 | Planned |
| v0.5 | 10 | 34 | Planned |
| v0.6 | 9 | 14 | Planned |
| v0.7 | 6 | 14 | Planned |
| v0.8 | 4 | 0 | Planned |
| v1.0 | 2 | 0 | Planned |

Total: 75 work packages; 186 directly assigned requirements; 41 cross-cutting requirements/targets. All 227 requirement IDs are mapped.

## 3. Execution queue

| ID | Milestone | Package | Priority | Dependencies | State |
|---|---|---|---|---|---|
| WP-001 | v0.1 | Repository bootstrap and architecture validation | P0 | None | Accepted |
| WP-002 | v0.1 | Container deployment and controlled migrations | P0 | WP-001 | Accepted |
| WP-003 | v0.1 | Application shell, API and internationalisation | P0 | WP-002 baseline (DEC-066) | Accepted |
| WP-004 | v0.1 | Secure enrolment and local identity | P0 | WP-003 | In Progress |
| WP-005 | v0.1 | Scoped roles and service accounts | P0 | WP-004 | Changes Requested (isolated) |
| WP-006 | v0.1 | Audit and secrets foundation | P0 | WP-005 | Changes Requested (isolated) |
| WP-007 | v0.1 | Network configuration and connector contract | P0 | WP-006 | Changes Requested (isolated) |
| WP-008 | v0.1 | Worker and operational health foundation | P0 | WP-007 | Changes Requested (isolated) |
| WP-009 | v0.1 | Backup and recovery foundation | P0 | WP-008 | Blocked |
| WP-010 | v0.1 | Foundation release gate | P0 | WP-009 | Blocked |
| WP-011 | v0.2 | Asset identity and domain inventory | P0 | WP-010 | Blocked |
| WP-012 | v0.2 | Domain import and scoped inventory views | P0 | WP-011 | Blocked |
| WP-013 | v0.2 | Assessment contracts and evidence | P0 | WP-011 | Blocked |
| WP-014 | v0.2 | Policy resolution and active assessment guardrails | P0 | WP-013 | Blocked |
| WP-015 | v0.2 | Durable jobs and adaptive scheduling | P0 | WP-014 | Blocked (design reviewed) |
| WP-016 | v0.2 | DNS query inventory and change monitoring | P0 | WP-015 | Proposed |
| WP-017 | v0.2 | Findings engine and baseline DNS checks | P0 | WP-016 | Proposed |
| WP-018 | v0.2 | Email authentication and MX discovery | P0 | WP-017 | Proposed |
| WP-019 | v0.2 | Guided domain onboarding | P0 | WP-018, WP-012 | Proposed |
| WP-020 | v0.2 | Secure RUA processing and import | P0 | WP-017 | Proposed |
| WP-021 | v0.2 | Mailbox collectors and connector reliability | P0 | WP-020, WP-007 | Proposed |
| WP-022 | v0.2 | DMARC analytics and source investigation | P0 | WP-020 | Proposed |
| WP-023 | v0.2 | Initial scoring and dashboard | P0 | WP-019, WP-022 | Proposed |
| WP-024 | v0.2 | Scoped exports and notifications | P1 | WP-023 | Proposed |
| WP-025 | v0.2 | Retention and central settings | P0 | WP-021, WP-024 | Proposed |
| WP-026 | v0.2 | MVP benchmark and release gate | P0 | WP-025 | Proposed |
| WP-027 | v0.3 | Sender identity and enrichment | P1 | WP-026 | Proposed |
| WP-028 | v0.3 | SPF and DKIM configuration assistance | P1 | WP-027 | Proposed |
| WP-029 | v0.3 | DMARC rollout assistant | P1 | WP-027 | Proposed |
| WP-030 | v0.3 | Forensic and TLS report processing | P1 | WP-026 | Proposed |
| WP-031 | v0.3 | SMTP assessment and DANE prerequisites | P1 | WP-030, WP-014 | Proposed |
| WP-032 | v0.3 | MTA-STS monitoring and policy assistant | P1 | WP-031 | Proposed |
| WP-033 | v0.3 | Isolated MTA-STS hosting and publication | P1 | WP-032 | Proposed |
| WP-034 | v0.3 | BIMI and header analysis | P1 | WP-029 | Proposed |
| WP-035 | v0.3 | Synthetic delivery tests | P2 | WP-031 | Proposed |
| WP-036 | v0.3 | Advanced email release gate | P0 | WP-028, WP-029, WP-030, WP-033, WP-034, WP-035 | Proposed |
| WP-037 | v0.4 | DNS views and resolver comparison | P1 | WP-036 | Proposed |
| WP-038 | v0.4 | DNSSEC, delegation and remediation | P1 | WP-037 | Proposed |
| WP-039 | v0.4 | Asset relationships and DNS dependencies | P1 | WP-037 | Proposed |
| WP-040 | v0.4 | Passive discovery and certificate transparency | P1 | WP-039 | Proposed |
| WP-041 | v0.4 | Controlled active discovery | P1 | WP-040, WP-014 | Proposed |
| WP-042 | v0.4 | Endpoint and certificate monitoring | P1 | WP-041 | Proposed |
| WP-043 | v0.4 | Dangling dependencies and takeover risk | P1 | WP-042 | Proposed |
| WP-044 | v0.4 | DNS and attack surface release gate | P0 | WP-038, WP-043 | Proposed |
| WP-045 | v0.5 | Threat intelligence providers and enrichment | P1 | WP-044 | Proposed |
| WP-046 | v0.5 | Lookalike and homograph monitoring | P1 | WP-045 | Proposed |
| WP-047 | v0.5 | Indicator lifecycle and investigation | P1 | WP-046 | Proposed |
| WP-048 | v0.5 | Approval workflows and findings operations | P1 | WP-044 | Proposed |
| WP-049 | v0.5 | Finding correlation and advanced scoring | P1 | WP-047, WP-048 | Proposed |
| WP-050 | v0.5 | Baseline and planned change management | P1 | WP-048 | Proposed |
| WP-051 | v0.5 | Declarative check authoring | P1 | WP-050 | Proposed |
| WP-052 | v0.5 | Search, timelines and investigation navigation | P1 | WP-049, WP-050 | Proposed |
| WP-053 | v0.5 | Notification routing and digests | P1 | WP-049 | Proposed |
| WP-054 | v0.5 | Threat intelligence and operations release gate | P0 | WP-051, WP-052, WP-053 | Proposed |
| WP-055 | v0.6 | Enterprise identity providers | P1 | WP-054 | Proposed |
| WP-056 | v0.6 | Microsoft email infrastructure connectors | P1 | WP-055 | Proposed |
| WP-057 | v0.6 | DNS provider connectors: Microsoft and Cloudflare | P1 | WP-056 | Proposed |
| WP-058 | v0.6 | DNS provider connectors: Azure and AWS | P1 | WP-057 | Proposed |
| WP-059 | v0.6 | DNS provider connectors: Google and PowerDNS | P1 | WP-058 | Proposed |
| WP-060 | v0.6 | Zone import and transfer | P1 | WP-059 | Proposed |
| WP-061 | v0.6 | Constrained generic REST connector and discovery | P1 | WP-060 | Proposed |
| WP-062 | v0.6 | Teams and Syslog notifications | P1 | WP-061 | Proposed |
| WP-063 | v0.6 | Enterprise integrations release gate | P0 | WP-062 | Proposed |
| WP-064 | v0.7 | Advanced dashboards and scheduled reporting | P1 | WP-063 | Proposed |
| WP-065 | v0.7 | Compliance frameworks and control mapping | P1 | WP-063 | Proposed |
| WP-066 | v0.7 | Compliance evidence and audit exports | P1 | WP-065 | Proposed |
| WP-067 | v0.7 | Advanced backup destinations and recovery UI | P1 | WP-063 | Proposed |
| WP-068 | v0.7 | Release update and offline distribution | P1 | WP-067 | Proposed |
| WP-069 | v0.7 | Operational maturity release gate | P0 | WP-064, WP-066, WP-068 | Proposed |
| WP-070 | v0.8 | Representative workload and scalability validation | P0 | WP-069 | Proposed |
| WP-071 | v0.8 | Security regression and independent review gate | P0 | WP-070 | Proposed |
| WP-072 | v0.8 | Recovery, migration and accessibility validation | P0 | WP-071 | Proposed |
| WP-073 | v0.8 | Hardening release gate | P0 | WP-072 | Proposed |
| WP-074 | v1.0 | Final stable release candidate and acceptance | P0 | WP-073, WP-075 | Proposed |
| WP-075 | v1.0 | Official runtime image release gate | P0 | WP-002, exact candidate | Blocked (F-018) |

## 4. Work package definitions

### WP-001 — Repository bootstrap and architecture validation

- **Milestone:** v0.1
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-006, SEC-009, SEC-010, SEC-014
- **Owner:** DEV (PO owns governance, readiness and acceptance)
- **Priority:** P0
- **Status:** Accepted by PO at `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. F-006, F-007, F-008 and F-009 are resolved for WP-001.
- **Dependencies:** No upstream WP. Discovery needs repository and source access. Runtime probes require an authorised disposable environment. DEC-026 is accepted. PO approved corrected DEC-027 evidence and ADR-003 for bootstrap. WP-002 still requires WP-001 acceptance.
- **In scope:**
  - Discovery checkpoint. Validate the candidate foundation stack and prepare repository, CI, dependency and licence proposals for PO review.
  - After readiness approval. Establish approved repository conventions, reproducible tooling, dependency policy and initial CI controls. PO maintains governance files. DEV owns technical documentation.
- **Out of scope:** Production Compose topology and controlled migrations (WP-002), application shell/public API (WP-003), identity, job and recovery implementation, product modules and publication.
- **Acceptance criteria:**
  - [x] Discovery evidence identifies candidate supported versions, compatibility and source/licence obligations for the proposed bootstrap scope, including relevant transitive packages and images. It records versions tested, results, unknowns, alternatives and phase-specific review gates.
  - [x] PO records DEC-027 and applicable ADR dispositions against the reviewed proposal. The repository licence metadata matches the human owner's accepted DEC-026 decision.
  - [x] After readiness approval, a clean checkout runs documented bootstrap checks. CI runs its approved checks with minimum permissions and an evidenced failure path. Handoff identifies where dependency/image scans, SBOM and release signing apply as artifacts become available.
- **Required approvals / ADRs:** [Decision log](DECISION_LOG.md) DEC-026, DEC-027 and DEC-052. ADR-001 is accepted at design level. ADR-003 is accepted for the Python/Django bootstrap line and locking method. Screen ADR-004/005/006 during discovery with adoption gates at WP-003/002/008 respectively. ADR-019 and ADR-028 describe binding product constraints. Deployment validation belongs to WP-002.
- **Implementation reference:** [PR #3](https://github.com/Patgart/AEGIS/pull/3), accepted head `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. See [acceptance record](AGENT_COORDINATION.md#coord-20261214-po-007--wp-001-acceptance-and-wp-002-design-assignment).
- **Verification evidence:** Corrected discovery, clean-checkout bootstrap, exact-head green hosted CI, earlier intentional red run on the unchanged workflow, and replay guard and namespace regression logs. PO performed source, hash, log and hosted CI checks. See COORD-20261214-PO-007.
- **Review decision and revision:** Accepted by PO on 2026-12-14 at `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. Acceptance applies to the bootstrap package. Integration into main and release acceptance are separate.
- **Remaining risks / blockers:** Bootstrap acceptance has no open corrective finding. Keep replay limited to an isolated disposable Docker daemon. Default-branch controls, deployment security, image supply chain and independent review remain at their owning gates.

### WP-002 — Container deployment and controlled migrations

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-012, ADM-016
- **Cross-cutting verification anchors:** NFR-001, NFR-009, NFR-010, NFR-013, SEC-009
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Accepted for deployment and migration functionality under DEC-066. SEC-009 release failures remain open at WP-010.
- **Dependencies:** WP-001 accepted at `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. Main integration is tracked separately.
- **In scope:**
  - ADM-012: Use documented host-side administrator-initiated update with controlled migrations and recovery; no unrestricted Docker socket.
  - ADM-016: Support integrated or existing reverse proxy, custom HTTPS certificates and optional ACME.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [x] ADM-012 — D/T: supported upgrade and rollback.
  - [x] ADM-016 — D: both deployment modes.
  - [x] Approve deployment and migration ADR; verify clean install, private ports and failure recovery.
  - [x] Applicable package security, regression, documentation and operational checks verified at the reviewed revision. DEC-066 release gates tracked separately.
- **Required approvals / ADRs:** ADR-005 and ADR-033 accepted at design level. Gunicorn approved under DEC-053. DEC-028 approved for WP-002 migration ownership and recovery. Material deviations require renewed review.
- **Implementation reference:** [Reviewed tree](https://github.com/Patgart/AEGIS/tree/8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4). Earlier submission: [DEV-037](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7887651413), tested `89ef6534e0100f7726f51c8a2c3a1e520a7b2651a75b81a4b20cfc13aa4fc03e`, submitted `6dc0290e99b9c164dcec7dd14e871cb95bf1a376e74487982a89c1cf11d892d7`.
- **Verification evidence:** ADR-005/033, installation, upgrades, interruption, recovery, both proxy modes, IPv6, container isolation and scan execution reviewed. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). Earlier evidence: [readiness packet](https://github.com/Patgart/AEGIS/blob/6dc0290e99b9c164dcec7dd14e871cb95bf1a376e74487982a89c1cf11d892d7/docs/architecture/wp-002-evidence/exact-candidate-readiness.md). CI and PostgreSQL comparison passed. The primary deployment logs show 760 matches and two official-image scan failures per architecture. PO passed 20 filesystem fixtures. The focused recovery replay passed on both architectures. One separate arm64 PR attempt had an additional WP-003 throttle test mismatch (F-042).
- **Review decision and revision:** Accepted at `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4` under DEC-067. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review).
- **Remaining risks / blockers:** WP-010 retains F-076 Low, both copies, scanner miss, vendor remediation and candidate retest. F-018 only WP-075 commit and v1.0.

### WP-003 — Application shell, API and internationalisation

- **Milestone:** v0.1
- **Requirement / epic references:** CORE-012, ADM-018
- **Cross-cutting verification anchors:** NFR-002, NFR-007, NFR-015, NFR-016
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Accepted for the application shell, locked revision 5 API contract and public metadata integration.
- **Dependencies:** Use the reviewed WP-002 implementation and keep its deployment controls. Branch-local integration may proceed under DEC-059. v0.1 acceptance requires WP-002 and exact candidate evidence. WP-075 completion is required for v1.0. WP-004/005 own production identity and permissions; WP-008/015 own jobs under ADR-014.
- **In scope:**
  - CORE-012: Provide public documented versioned REST API, pagination, filters, consistent errors and async job references.
  - ADM-018: Support English-first internationalisation, light/dark/system appearance and consistent navigation.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [x] CORE-012 — T: OpenAPI contract and permission tests.
  - [x] ADM-018 — T/I: translatable UI and preference persistence.
  - [x] Approve API contract and same-origin authentication design before exposing protected endpoints.
  - [x] Applicable package security, regression, documentation and operational checks verified at the reviewed revision. DEC-066 release gates tracked separately.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** [Reviewed tree](https://github.com/Patgart/AEGIS/tree/8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4). Earlier submission: [DEV-039](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7890214230), tested `7ff5ac13099bc85539e4aea921e95b9759b12f2ca9898119718fc3651dcacd8e`, submitted `913ff755cf54ae5ecdb7749462e43419d0274ea4cf4d1f440f249a05b0266661`.
- **Verification evidence:** ADR-004/014, frontend build and appearance tests, contract digest, boundary tests and packaged preview reviewed. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). Earlier evidence: [exact-image evidence](https://github.com/Patgart/AEGIS/blob/913ff755cf54ae5ecdb7749462e43419d0274ea4cf4d1f440f249a05b0266661/docs/architecture/wp-003-evidence/sec009-exact-image-record.md). PO passed 20 fixtures. CI and PostgreSQL comparison passed. Both push deployment summaries recorded 807 matches and two official-image scan failures per architecture. Sections 35, 37 and 38 had zero mismatches.
- **Review decision and revision:** Accepted at `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4` under DEC-067. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review).
- **Remaining risks / blockers:** Protected identity and jobs remain WP-004 and WP-008/015. Revision 6 is an unlocked draft.
### WP-004 — Secure enrolment and local identity

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-001, ADM-002, ADM-020
- **Cross-cutting verification anchors:** NFR-001, SEC-007
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** In Progress. I1–I3c and O1 remain accepted in isolation. See DEC-085 and [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration).
- **Remaining delivery plan (DEC-077):**
  1. Complete [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration) in one handoff on the standard product build, including all remaining approved WP-004 criteria.
  2. PO reviews product registration, setup, paired recovery, regression coverage, activation and revision 6 lock together under DEC-079. Release scans remain with WP-010.
  3. Assess ADM-001/002/020 and DoD on the integrated revision before package acceptance.
- **Dependencies:** WP-002/003 accepted baselines and DEC-073 installer prerequisite. Public activation requires separate approval.
- **In scope:**
  - ADM-001: Provide secure first-start enrolment, automatic service initialisation and browser setup wizard.
  - ADM-002: Support local accounts, TOTP MFA, password/session policies and emergency local administrator independent of SSO.
  - ADM-020: Restrict administrative access by configured source IP and rate-limit login attempts.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-001 — T: clean install and enrolment race test.
  - [ ] ADM-002 — T: login, MFA, revocation and recovery.
  - [ ] ADM-020 — T: trusted proxy and spoofed header cases.
  - [ ] Approve enrolment/session design; test setup race, MFA recovery and source-IP handling.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** DEV-102 candidate 43506b3 and handoff baad031. DEV-098 installer `0c55722c53cdc9240e665fa5b542671179b08d8bf9d72c6ec0dddbd6bfa11974`. Earlier DEV-097 isolated sessions `1ec7c78940aa73355b7b459e8885b6aa4b6d514edb679c998e6fdb31df713a72`. Earlier DEV-096 disposable proof `2f94714b22e872af900d069b3bcf6c085fb79220e1806707f6a7b683922b0582`. Earlier DEV-095 test fixture `cd0f49567e52fbe4b2aeffadac937b835a261d93481ddc5263272b463f2c33fb`. Earlier DEV-094 `4fcea0d4394b15fb6ba95550a798e13e9d55ed31fbcf891cc01dbb1a84670db5`. Earlier DEV-093 `ea29a9aff8ca98991853c3af0c9d91b852df06cef7e172427471067ee5634e71`. Earlier DEV-092 tests and design `807a920bcffefb55bded2796ca04f3e824c75f955daf111c0d4e1de554fdc61d`, installer unchanged from DEV-091 `835525a223d1f69276fe75300c7190394f7942a611775426f50bb796f1aec03c` correcting DEV-089 O1 `8b3555acf3b59e4b33cc29792acbab15bc1575f9ff75bb82ca62fb3e9ddd915e`. Earlier [DEV-044](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7906448692), tested `c2ea8625300d4a6a4f6c1ab547f4fbfcac49f223194a653dab31d9d75eff5014`, submitted `a90223e0296bd1411248ccf0871918515d88b6aeb484c5a619a2b4fe3eae9674`.
- **Verification evidence:** [Candidate run](https://github.com/Patgart/AEGIS/actions/runs/51933069264), [Installer evidence](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/architecture/wp-004-evidence/po010/README.md), [deployment accounting](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/architecture/deploy-accounting/dev-098.md). Earlier [Isolated adoption](https://github.com/Patgart/AEGIS/blob/8e47c2dda7246d190905c3b7f5f86be1f185f741617161c7e3b116191a90b63f/docs/architecture/wp-004-evidence/po008/README.md) and [deployment accounting](https://github.com/Patgart/AEGIS/blob/8e47c2dda7246d190905c3b7f5f86be1f185f741617161c7e3b116191a90b63f/docs/architecture/deploy-accounting/dev-097.md). Earlier [Session proof](https://github.com/Patgart/AEGIS/blob/39d37eba6871a082328a5cc111d28e3af735c9ae8bca73043d33741abff9c7a9/docs/architecture/wp-004-evidence/po006/README.md) and [failed deployment accounting](https://github.com/Patgart/AEGIS/blob/39d37eba6871a082328a5cc111d28e3af735c9ae8bca73043d33741abff9c7a9/docs/architecture/deploy-accounting/dev-096.md). D7 fixture correction previously accepted. F-073 cases rerun 28/28. F-081 closed. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). Earlier evidence: [I1 evidence](https://github.com/Patgart/AEGIS/blob/a90223e0296bd1411248ccf0871918515d88b6aeb484c5a619a2b4fe3eae9674/docs/architecture/wp-004-evidence/i1/README.md). PO compiled all four changed Python files and independently checked the context signature. Retained CI shows 66 identity tests, 27 migration checks and revision 6 draft validation passed.
- **Review decision and revision:** DEV-102 corrections accepted in isolation at baad031 under DEC-085. See [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration). Earlier Changes Requested on DEV-101 at 6d5ec22 under DEC-084. See [PO-003](AGENT_COORDINATION.md#coord-20261226-po-003--wp-004-scan-review-and-installation-proof). Earlier Changes Requested on DEV-100 at f7cc9d5 under DEC-083. See [PO-002](AGENT_COORDINATION.md#coord-20261226-po-002--wp-004-custody-corrections-and-integrated-candidate). Earlier Changes Requested on DEV-099 at 4c5dd05 and follow-up c30b38a under DEC-082. See [PO-001](AGENT_COORDINATION.md#coord-20261226-po-001--wp-004-recovery-custody-and-verification). Earlier Changes Requested on DEV-098 `0c55722c53cdc9240e665fa5b542671179b08d8bf9d72c6ec0dddbd6bfa11974`, [PO-012](AGENT_COORDINATION.md#coord-20261225-po-012--installer-and-ci-review). F-098 corrected. F-099/100 open. Earlier review accepted isolated store and F-097 correction only at `1ec7c78940aa73355b7b459e8885b6aa4b6d514edb679c998e6fdb31df713a72` under DEC-076, [PO-009](AGENT_COORDINATION.md#coord-20261225-po-009--isolated-session-acceptance). WP-004 remains open. Prior review history follows. Discovery reviewed on DEV-096 `2f94714b22e872af900d069b3bcf6c085fb79220e1806707f6a7b683922b0582` under DEC-075, [PO-007](AGENT_COORDINATION.md#coord-20261225-po-007--session-proof-review). F-095 corrected in disposable profile only, F-096 closed for draft. WP-004 Changes Requested pending integrated proof and deterministic admission evidence. Earlier Changes Requested on DEV-095 `cd0f49567e52fbe4b2aeffadac937b835a261d93481ddc5263272b463f2c33fb` under DEC-074. [PO-005](AGENT_COORDINATION.md#coord-20261225-po-005--isolated-identity-review) records F-095/096 and D-1–6. DEC-073 installer prerequisite remains accepted at its original revision. No activation or revision 6 lock.
- **I2 review:** [DEV-046](https://github.com/Patgart/AEGIS/blob/794486991cfd5f0794e3da9dc2020762882261285ddfdddee427fe89b53457b5/docs/architecture/wp-004-evidence/i2/corrections/README.md), tested `392da3b207f7c9d623d903842ae7b3e6bc843d0254b2797d7c50110971f1a019`, submitted `794486991cfd5f0794e3da9dc2020762882261285ddfdddee427fe89b53457b5`. Accepted in isolation. F-050/F-051 closed after contention and malformed-ring regressions. See [COORD-20261221-PO-006](AGENT_COORDINATION.md#coord-20261221-po-006--wp-004-internal-host-recovery).
- **I3a review:** [DEV-049](https://github.com/Patgart/AEGIS/blob/7c7ab9375769385023eec11557d6a63403172f8b0200b28e5d82e19cbb4a51c6/docs/architecture/wp-004-evidence/i3a/corrections-2/README.md), tested `9e2abc18e0e711f7461921cec229a8749e6dc83d863d4daf361f4343e773491d`, submitted `7c7ab9375769385023eec11557d6a63403172f8b0200b28e5d82e19cbb4a51c6`. Accepted in isolation. F-052–055 closed. See [COORD-20261221-PO-010](AGENT_COORDINATION.md#coord-20261221-po-010--wp-004-internal-client-address-and-source-policy).
- **I3b review:** [DEV-051](https://github.com/Patgart/AEGIS/blob/00048153e913e4b7d7665a5c5f245cb5c8cdf60e22433e321a63f2633792c590/docs/architecture/wp-004-evidence/i3b/corrections/README.md), tested `4150fff9a53bbea83ca5900a39ef4789e98b100f1c46c1e2b118479b069bfae4`, submitted `00048153e913e4b7d7665a5c5f245cb5c8cdf60e22433e321a63f2633792c590`. Accepted in isolation. F-056/F-057 closed. See [COORD-20261221-PO-012](AGENT_COORDINATION.md#coord-20261221-po-012--wp-004-i3b-acceptance-and-key-ring-reset-discovery) for test limitations and O1 follow-up.
- **Remaining risks / blockers:** No protected exposure. DEV must prove installer refusal paths and complete verification coverage. Require actual deployment trust evidence, operator recovery, migration controls, K1 inventory, revision 6 parity and explicit PO lock before activation.

### WP-005 — Scoped roles and service accounts

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-004, ADM-005
- **Cross-cutting verification anchors:** SEC-006, SEC-007
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Ready for isolated implementation under DEC-087 and [PO-012](AGENT_COORDINATION.md#coord-20261226-po-012--wp-005-isolated-implementation). Integration waits for WP-004 acceptance. DEV-501 R15 design reviewed at 0b6fc7c under DEC-085, see [PO-005](AGENT_COORDINATION.md#coord-20261226-po-005--wp-005-r15-design-response). DEV-063 F-066 design correction accepted under [PO-013 through PO-015](AGENT_COORDINATION.md#coord-20261222-po-013--correction-review-and-readiness).
- **Dependencies:** WP-004 for implementation. DEC-060 permits design against reviewed I1/I2 because the permission matrix and token lifecycle do not require completed recovery.
- **In scope:** PO-012 defines the current isolated assignment. Full package scope follows.
  - ADM-004: Enforce granular RBAC, default roles, custom roles and domain-group scope in all UI/API/data paths.
  - ADM-005: Support scoped non-interactive API service accounts and token revocation.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-004 — T: negative permission matrix.
  - [ ] ADM-005 — T: scope and revoked token.
  - [ ] Approve object permission contract; test default-deny across list/detail and token revocation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** 135 matrix checks and ten mutations passed. Repair 26 scenarios and eight mutations passed. No runtime tests.
- **Review decision and revision:** DEV-055 `c40515f441807ea2fc9968905465256076226bb31993d85868323800eafca234` F-059 closed. ADR-018 design approved per DEC-030. R15 evidence reviewed at `9d06af845b328dc820ebdf5983a4f68a0835a5ba984e6adf87eb0fec6a46294b`. F-066 closed at `8ae817b9dc36f80a6313f7ae460a17d9649066763363e9761d3360ee4123f465`. Migration and repair implementation gated.
- **Remaining risks / blockers:** Cross-group disclosure, privilege expansion and stale tokens. Address in the design and verification matrix.

### WP-006 — Audit and secrets foundation

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-019, ADM-021
- **Cross-cutting verification anchors:** NFR-011, SEC-001, SEC-002, SEC-003
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Ready for isolated implementation under DEC-087 and [PO-013](AGENT_COORDINATION.md#coord-20261226-po-013--wp-006-isolated-implementation). Integration waits for WP-005. DEV-060 SQL discovery reviewed under [PO-011 and PO-012](AGENT_COORDINATION.md#coord-20261222-po-011--reset-and-foundation-review).
- **Dependencies:** WP-005 for implementation. Inventory of existing producers is independent.
- **In scope:**
  - ADM-019: Provide comprehensive audit events for administrative and security-sensitive actions.
  - ADM-021: Provide encrypted integration credentials and protected sensitive report data.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-019 — T: actor, action, target, time and outcome recorded.
  - [ ] ADM-021 — T/I: storage, access and key recovery.
  - [ ] Approve key lifecycle; test encryption, rotation/recovery and redaction.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Inventory and disposable SQL proof passed CI at `38ff4f3de4d8b5d12c0daa9636534baff64234976157c0e4fba93bd3946b54d2`. Forged enrolment remains possible.
- **Review decision and revision:** DEV-056 `c40515f441807ea2fc9968905465256076226bb31993d85868323800eafca234` inventory reviewed. DEV-058 audit design reviewed at `9d06af845b328dc820ebdf5983a4f68a0835a5ba984e6adf87eb0fec6a46294b` per DEC-030.
- **Remaining risks / blockers:** G1, G3–G7, protected marker, WP-005 and DEC-031.

### WP-007 — Network configuration and connector contract

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-015, ADM-022, INT-001
- **Cross-cutting verification anchors:** NFR-008, NFR-017, NFR-019, SEC-005, TGT-007
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Ready for isolated implementation under DEC-087 and [PO-014](AGENT_COORDINATION.md#coord-20261226-po-014--wp-007-isolated-implementation). Integration waits for WP-006 and connector contract approval. F-067/068 closed in design under [PO-013 through PO-015](AGENT_COORDINATION.md#coord-20261222-po-013--correction-review-and-readiness).
- **Dependencies:** WP-006 for implementation. Existing network behaviour can be mapped independently.
- **In scope:**
  - ADM-015: Support HTTP/HTTPS proxy, custom DNS resolvers and trusted CA certificates.
  - ADM-022: Provide configurable outbound destination allowlists and restricted-network operation.
  - INT-001: Provide common connector contract for validation, connection/authentication tests, capabilities, discovery, collection, normalisation and health.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-015 — T: custom CA and proxy tests.
  - [ ] ADM-022 — T: prohibited egress and unavailable provider behaviour.
  - [ ] INT-001 — T: adapter conformance suite.
  - [ ] Approve egress and connector contract; test proxy, CA and restricted operation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** DEV-060 `38ff4f3de4d8b5d12c0daa9636534baff64234976157c0e4fba93bd3946b54d2` N-1–10 reviewed. DEV-063 `8ae817b9dc36f80a6313f7ae460a17d9649066763363e9761d3360ee4123f465` corrected deadline and fixture controls (69 client and 14 Caddy checks).
- **Review decision and revision:** DEV-058 `9d06af845b328dc820ebdf5983a4f68a0835a5ba984e6adf87eb0fec6a46294b` inventory reviewed per DEC-032.
- **Remaining risks / blockers:** RSK-007/022, WP-006 and connector approval.

### WP-008 — Worker and operational health foundation

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-013, ADM-014
- **Cross-cutting verification anchors:** NFR-006, NFR-014, SEC-003, SEC-008
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Ready for isolated implementation under DEC-087 and [PO-015](AGENT_COORDINATION.md#coord-20261226-po-015--wp-008-isolated-implementation). Integration waits for WP-007 and worker dependency approval. DEV-060 discovery reviewed. F-064 closed under [PO-013 through PO-015](AGENT_COORDINATION.md#coord-20261222-po-013--correction-review-and-readiness).
- **Dependencies:** WP-007 for implementation. Inventory is independent.
- **In scope:**
  - ADM-013: Expose system health, liveness/readiness, worker/job status, integration health and storage metrics.
  - ADM-014: Provide sanitised diagnostic bundles and Prometheus-compatible metrics.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-013 — T: component failure reporting.
  - [ ] ADM-014 — T: secret redaction and metric scrape.
  - [ ] Validate the PostgreSQL job runner (DEC-090), worker interruption, readiness and sanitised diagnostics.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** DEV-061 log and health probe 11/11. M-4 and M-6 resolved.
- **Review decision and revision:** Inventory reviewed at `38ff4f3de4d8b5d12c0daa9636534baff64234976157c0e4fba93bd3946b54d2`. DEC-033.
- **Remaining risks / blockers:** M-1–3, M-5 remainder, M-7–12, WP-007 and worker approval.

### WP-009 — Backup and recovery foundation

- **Milestone:** v0.1
- **Requirement / epic references:** ADM-008
- **Cross-cutting verification anchors:** NFR-002, NFR-012, SEC-001, TGT-004
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked for implementation. F-077 closed in discovery. See DEC-063.
- **Dependencies:** WP-008 and DEC-034 for implementation. Existing backup inputs can be inventoried independently.
- **In scope:**
  - ADM-008: Provide full, database and configuration backup; encrypt archives and restore to a fresh installation.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-008 — D/T: restore including credentials and files.
  - [ ] Approve consistent DB/file/key backup design; restore on fresh installation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** Human owner approved age under DEC-031/034 D3, [COORD-20261223-PO-004](AGENT_COORDINATION.md#coord-20261223-po-004--age-dependency-approved). DEC-063 approves delivery direction only.
- **Implementation reference:** Pending.
- **Verification evidence:** 39 fixtures and 27/42/69/93 mutation suites passed. No live restore.
- **Review decision and revision:** Discovery reviewed at `bcf365bfb0de7364ff58e43dee3d6f278809592dab3980c09c56dedee05cd6f5`. See [PO-007](AGENT_COORDINATION.md#coord-20261223-po-007--evidence-and-import-review).
- **Remaining risks / blockers:** WP-008 quiescence, O1 paths, delivery verification, pin and full design approval.

### WP-010 — Foundation release gate

- **Milestone:** v0.1
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-001, NFR-005, SEC-009, TGT-001, TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked for formal gate. F-074 closed for index only under [PO-001–003](AGENT_COORDINATION.md#coord-20261223-po-001--corrections-and-asset-discovery). WP-002/003 accepted in scope under [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). SEC-009 candidate scans, remediation and signing still required.
- **Dependencies:** WP-009 for formal gate. Existing evidence may be indexed now.
- **In scope:**
  - PO reviews every v0.1 requirement, applicable cross-cutting controls and recovery evidence.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] PO reviews every v0.1 requirement and applicable cross-cutting controls. Evidence covers fresh-instance recovery and core-only SC-19 with independent lab mail and DNS services.
  - [ ] DEC-050 signing trust is approved by this gate or before first public distribution, whichever occurs first. Release candidates satisfy applicable signed-artifact, SBOM and verification gates. For the exact distributed image on each platform, associate the reviewed merged SBOM and its verification evidence with the signed candidate and verify the binding.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** 37/37 substantive rows and 8/8 self-tests. No candidate execution.
- **Review decision and revision:** DEV-074 index accepted at `57320fa041d789f53f1e4479ccbd9dbfbdc5f73c2a9277d95b2c2820ea91bb3a` through submission. G-3 investigation accepted.
- **Remaining risks / blockers:** SEC-009 scan evidence (F-076 Low), WP-009, candidate verification, signing trust and milestone review outstanding.

### WP-011 — Asset identity and domain inventory

- **Milestone:** v0.2
- **Requirement / epic references:** AST-001, AST-006, AST-007, AST-008, AST-014
- **Cross-cutting verification anchors:** SEC-013
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked for implementation. DEC-064 registration restrictions verified in model.
- **Dependencies:** WP-010 for implementation. Synthetic case design is independent.
- **In scope:**
  - AST-001: Register domains manually with normalised names and stable identifiers.
  - AST-006: Support domain groups, tags and group membership.
  - AST-007: Assign domain-specific responsible persons.
  - AST-008: Support domain criticality and multiple classifications: sending, receiving-only, non-mail/parked, web, internal, defensive and external.
  - AST-014: Distinguish managed, discovered, external, archived and excluded assets; separate ownership from scan authorisation.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-001 — T: duplicate and IDN fixtures resolve correctly.
  - [ ] AST-006 — T: filtering and assignment persist.
  - [ ] AST-007 — T: owner assignment and audit.
  - [ ] AST-008 — T: applicability follows confirmed classifications.
  - [ ] AST-014 — T: state transitions cannot grant scan permission.
  - [ ] Approve identity, DNS perspective and scope semantics; test IDN canonicalisation and ownership separation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Registration denial, scoped management and missing versus hidden checks passed.
- **Review decision and revision:** Discovery reviewed at `87a9cf3b71f8e9c04255c2717c1829ff9b6a60d51541590da20182caa65b3f89`. See [PO-001](AGENT_COORDINATION.md#coord-20261224-po-001--window-replay-and-policy-review).
- **Remaining risks / blockers:** WP-010 completion, IDNA and PO implementation approval.

### WP-012 — Domain import and scoped inventory views

- **Milestone:** v0.2
- **Requirement / epic references:** AST-002, AST-015
- **Cross-cutting verification anchors:** SEC-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked for implementation. DEC-064 corrections verified.
- **Dependencies:** WP-011 for implementation. DEC-061 supports independent synthetic case design.
- **In scope:**
  - AST-002: Import domains via CSV and JSON with per-row validation and error reporting.
  - AST-015: Search and filter inventory and export authorised results.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-002 — T: mixed valid/invalid batch.
  - [ ] AST-015 — T: scope enforced in search and export.
  - [ ] Verify mixed valid/invalid imports, scope-aware filtering and export.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** F-082/085 closed for model. Snapshot revocation and seed controls passed.
- **Review decision and revision:** Discovery reviewed at `87a9cf3b71f8e9c04255c2717c1829ff9b6a60d51541590da20182caa65b3f89`. See [PO-001](AGENT_COORDINATION.md#coord-20261224-po-001--window-replay-and-policy-review).
- **Remaining risks / blockers:** WP-011 completion, expiry and runtime permission verification.

### WP-013 — Assessment contracts and evidence

- **Milestone:** v0.2
- **Requirement / epic references:** CORE-001, CORE-010
- **Cross-cutting verification anchors:** NFR-017, NFR-020
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked for implementation. A-7b redaction verified in offline model.
- **Dependencies:** WP-011 for implementation. Synthetic identities suffice for discovery.
- **In scope:**
  - CORE-001: Use a common versioned assessment contract and result states PASS, FAIL, WARNING, INFO, UNKNOWN, ERROR, NOT_APPLICABLE and SKIPPED.
  - CORE-010: Maintain evidence provenance, timestamps, DNS perspective, check version and confidence; distinguish historical observations from current state.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CORE-001 — T: state handling and result schema.
  - [ ] CORE-010 — T: historical reproducibility.
  - [ ] Approve versioned result/evidence schema and applicable protocol fixtures.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Replay, lifecycle, deterministic controls and opaque viewer handles reviewed. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review).
- **Review decision and revision:** Discovery reviewed at `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4` under DEC-067. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review).
- **Remaining risks / blockers:** WP-011 completion, production authorisation and contract approval.

### WP-014 — Policy resolution and active assessment guardrails

- **Milestone:** v0.2
- **Requirement / epic references:** CORE-002, CORE-003, CORE-008, CORE-009, AST-011
- **Cross-cutting verification anchors:** SEC-005, SEC-013
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked for implementation. F-086–088 closed in model.
- **Dependencies:** WP-013 for implementation. Synthetic policy inputs suffice for design.
- **In scope:**
  - CORE-002: Support built-in and custom monitoring policies, organisation/group/domain inheritance, individual overrides, check enablement, intervals and severity.
  - CORE-003: Prevent lower-level policies from weakening global security restrictions.
  - CORE-008: Provide explicit active scope, global kill switch, per-domain enablement, separate active discovery approval, allowlisted internal ranges, assessment windows and audit.
  - CORE-009: Block sensitive destinations by default, validate redirects and actual connection destinations, and prevent discovery from expanding authorisation.
  - AST-011: Assign monitoring policies and individual overrides.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CORE-002 — T: policy precedence and effective policy.
  - [ ] CORE-003 — T: denied override.
  - [ ] CORE-008 — T: deny unauthorised target and stop queued/running work within documented bounds.
  - [ ] CORE-009 — T: SSRF/rebinding/redirect fixtures.
  - [ ] AST-011 — T: effective policy is resolved and displayed.
  - [ ] Approve precedence and egress model; verify kill switch, actual destinations, redirects and no implicit scope expansion.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Corrected destination binding, final cancellation check, capacity and typed restriction evidence verified. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review).
- **Review decision and revision:** Discovery reviewed at `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4` under DEC-067. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review).
- **Remaining risks / blockers:** WP-013 completion, runtime guard approval and measured stop evidence.

### WP-015 — Durable jobs and adaptive scheduling

- **Milestone:** v0.2
- **Requirement / epic references:** CORE-006, CORE-007
- **Cross-cutting verification anchors:** SEC-008
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Blocked on WP-014 for implementation. Offline corrections reviewed.
- **Dependencies:** WP-014 for implementation. Synthetic guard outcomes suffice for discovery.
- **In scope:**
  - CORE-006: Support on-demand and adaptive scheduled checks, jitter, retries, backoff, dependency triggers and rate limits.
  - CORE-007: Track jobs durably and make processing idempotent and recoverable after worker/broker interruption.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CORE-006 — T: scheduling and failure recovery.
  - [ ] CORE-007 — T: crash/retry without duplicate results.
  - [ ] Verify replay, worker/broker interruption, backoff, limits and schedule reconciliation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** PO reproduced failures before and fixes after, including independent stop and fencing checks. See [PO-008](AGENT_COORDINATION.md#coord-20261224-po-008--edge-and-job-review).
- **Review decision and revision:** Discovery reviewed at `670340c0a0a31fe2a620037eef2ebae8aad3232f6e8df10cb4585318c0e8340c` under DEC-069. F-089/090 closed in the model only.
- **Remaining risks / blockers:** WP-014 implementation and measured live queue, lease and stop bounds. Resolve F-029 before cancellation exposure. Verify lock identity and independent key contention against ADR-014.

### WP-016 — DNS query inventory and change monitoring

- **Milestone:** v0.2
- **Requirement / epic references:** DNS-001, DNS-002, DNS-003, DNS-004, DNS-014, DNS-016, DNS-020
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-015
- **In scope:**
  - DNS-001: Maintain DNS record inventory with source, query time, TTL, owner, type and perspective.
  - DNS-002: Query standard and arbitrary supported record types, preserving unknown types safely.
  - DNS-003: Schedule DNS monitoring with configurable intervals.
  - DNS-004: Store historical snapshots and compare additions, removals and modifications.
  - DNS-014: Detect MX and NS infrastructure changes.
  - DNS-016: Distinguish provider/zone inventory from query-discovered records and show completeness limitations.
  - DNS-020: Trigger dependent reassessments on relevant record changes.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] DNS-001 — T: normalised record fixtures.
  - [ ] DNS-002 — T: standard and unknown RR type fixtures.
  - [ ] DNS-003 — T: scheduler runs due checks.
  - [ ] DNS-004 — T: order-independent RRset comparison.
  - [ ] DNS-014 — T: changed endpoint triggers relevant checks.
  - [ ] DNS-016 — I/T: query-only inventory not labelled complete.
  - [ ] DNS-020 — T: MX change schedules dependent checks.
  - [ ] Test TTL-only changes, failures vs absence, provenance and dependent reassessment.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-017 — Findings engine and baseline DNS checks

- **Milestone:** v0.2
- **Requirement / epic references:** FND-001, FND-002, FND-003, FND-004, FND-005, DNS-015
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-016
- **In scope:**
  - FND-001: Maintain central findings inventory with Critical, High, Medium, Low and Informational severity.
  - FND-002: Generate findings using stable fingerprints and preserve first/last seen, occurrence count and evidence.
  - FND-003: Support New, Acknowledged, In Progress, Resolved, Risk Accepted, False Positive and Reopened lifecycle states.
  - FND-004: Automatically resolve only after verified remediation and reopen recurring issues; errors never resolve findings.
  - FND-005: Provide actionable remediation instructions and references.
  - DNS-015: Identify DNS misconfigurations and produce evidence-based findings.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] FND-001 — T: findings from email and DNS share schema.
  - [ ] FND-002 — T: repeated failure updates one finding.
  - [ ] FND-003 — T: state transitions and audit.
  - [ ] FND-004 — T: fail/error/pass/fail sequence.
  - [ ] FND-005 — I: evidence-linked instructions.
  - [ ] DNS-015 — T: missing versus timeout fixture.
  - [ ] Approve fingerprint and lifecycle rules; test fail/error/pass/fail and scoped evidence.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-018 — Email authentication and MX discovery

- **Milestone:** v0.2
- **Requirement / epic references:** EML-001, EML-002, EML-003, EML-026
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-017
- **In scope:**
  - EML-001: Validate DMARC record presence, syntax, applicability and policy.
  - EML-002: Validate SPF syntax, mechanisms, dependencies and applicable DNS lookup limits.
  - EML-003: Validate known DKIM selectors and public key properties; support manual registration.
  - EML-026: Discover MX endpoints and relevant sending infrastructure.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-001 — T: valid, invalid, missing and unavailable DNS fixtures.
  - [ ] EML-002 — T: nested, invalid and excessive lookup fixtures.
  - [ ] EML-003 — T: known, revoked, missing and weak key fixtures.
  - [ ] EML-026 — T: MX fixture and related assets.
  - [ ] Test protocol fixtures, lookup budgets, missing known selectors and indeterminate DNS.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-019 — Guided domain onboarding

- **Milestone:** v0.2
- **Requirement / epic references:** AST-003, AST-009, AST-016
- **Cross-cutting verification anchors:** TGT-002
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-018, WP-012
- **In scope:**
  - AST-003: Provide guided onboarding with initial discovery, assessment preview and explicit monitoring activation.
  - AST-009: Suggest classifications with manual confirmation.
  - AST-016: Preview proposed baselines, remediation priorities and integration suggestions during onboarding; require approval before observed state becomes desired state.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-003 — D: new domain from registration to activation.
  - [ ] AST-009 — D: suggestions do not silently become approved.
  - [ ] AST-016 — D: review and activate with explicit baseline approval.
  - [ ] Demonstrate preview, manual classification, baseline approval and explicit activation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-020 — Secure RUA processing and import

- **Milestone:** v0.2
- **Requirement / epic references:** EML-004, EML-007, INT-004, INT-005, CORE-011
- **Cross-cutting verification anchors:** SEC-002, SEC-004, SEC-008, TGT-005
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-017
- **In scope:**
  - EML-004: Collect and parse DMARC aggregate (RUA) reports from supported sources.
  - EML-007: Deduplicate reports across sources, detect conflicting duplicates and avoid double counting.
  - INT-004: Support manual and bulk historical uploads and authenticated REST report submission.
  - INT-005: Process compressed attachments safely and isolate malformed reports without blocking subsequent ingestion.
  - CORE-011: Preserve report processing integrity, bounded payloads, safe XML/JSON/archive parsing and quarantine of failed ingestion data.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-004 — T: valid and malformed XML fixtures.
  - [ ] EML-007 — T: repeated and conflicting imports.
  - [ ] INT-004 — T: upload limits and API authorisation.
  - [ ] INT-005 — T: archive and parser abuse fixtures.
  - [ ] CORE-011 — T: malicious fixtures; no email quarantine feature.
  - [ ] Test XML/archive security, duplicate/conflict handling, historical import and authenticated submission.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-021 — Mailbox collectors and connector reliability

- **Milestone:** v0.2
- **Requirement / epic references:** INT-002, INT-003, INT-006, INT-018
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-020, WP-007
- **In scope:**
  - INT-002: Collect reports via IMAP over TLS from multiple configured mailboxes.
  - INT-003: Collect reports via Microsoft Graph OAuth 2.0 with scoped permissions.
  - INT-006: Preserve collection mailbox contents; no automatic deletion in initial scope.
  - INT-018: Support timeouts, retries, rate limits, proxy/CA configuration where applicable, health status and documented permissions for connectors.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-002 — T: TLS verification and incremental collection.
  - [ ] INT-003 — T: token expiry and mailbox scope.
  - [ ] INT-006 — T: read-only collector behaviour.
  - [ ] INT-018 — T: failure and backoff fixtures.
  - [ ] Verify IMAP TLS and Graph OAuth with scoped credentials, multiple mailboxes and no deletion.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-022 — DMARC analytics and source investigation

- **Milestone:** v0.2
- **Requirement / epic references:** EML-005, EML-006, EML-008
- **Cross-cutting verification anchors:** SEC-006, TGT-005
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-020
- **In scope:**
  - EML-005: Aggregate DMARC message counts, SPF/DKIM authentication and alignment by time, domain and sender.
  - EML-006: Allow drill-down to individual aggregate records and original evidence where retained.
  - EML-008: Show source IP and known sender identification with provenance and confidence.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-005 — T: expected counts and alignment from fixtures.
  - [ ] EML-006 — D: aggregate to record with access controls.
  - [ ] EML-008 — T: ambiguous sender stays uncertain.
  - [ ] Reconcile message counts and alignment; test uncertain classification and scoped drill-down.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-023 — Initial scoring and dashboard

- **Milestone:** v0.2
- **Requirement / epic references:** ANA-001, ANA-002, ANA-003
- **Cross-cutting verification anchors:** NFR-020
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-019, WP-022
- **In scope:**
  - ANA-001: Provide organisation and domain dashboards with posture, findings, DMARC trends and coverage.
  - ANA-002: Provide scores by category, domain, group and organisation with historical trends.
  - ANA-003: Show critical findings, assessment freshness, confidence and coverage separately from score.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ANA-001 — D: dashboard matches stored fixtures.
  - [ ] ANA-002 — T: reproducible versioned scores.
  - [ ] ANA-003 — T: stale/unknown data clearly displayed.
  - [ ] Approve versioned scoring, coverage thresholds and freshness semantics; test unknown and critical findings.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-024 — Scoped exports and notifications

- **Milestone:** v0.2
- **Requirement / epic references:** ANA-009, NTF-001
- **Cross-cutting verification anchors:** SEC-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-023
- **In scope:**
  - ANA-009: Export filtered data in CSV/JSON with scope enforcement and safe spreadsheet handling.
  - NTF-001: Provide in-app notification inbox and email notifications.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ANA-009 — T: cross-scope and formula injection cases.
  - [ ] NTF-001 — T: delivery and authorised inbox.
  - [ ] Test CSV formula safety, access control, delivery failure and notification deduplication foundation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-025 — Retention and central settings

- **Milestone:** v0.2
- **Requirement / epic references:** ADM-007
- **Cross-cutting verification anchors:** NFR-002, NFR-018
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-021, WP-024
- **In scope:**
  - ADM-007: Provide central web configuration and configurable category-specific retention.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-007 — T: settings persist; expiry jobs.
  - [ ] Verify deletion across raw/normalised data, evidence and export lifecycle; protect historical aggregates.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-026 — MVP benchmark and release gate

- **Milestone:** v0.2
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-003, NFR-004, NFR-005, TGT-002, TGT-003, TGT-005, TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-025
- **In scope:**
  - Approve workload fixture; benchmark ingestion and DNS, verify all collector paths, recovery and core outage independence.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Approve workload fixture; benchmark ingestion and DNS, verify all collector paths, recovery and core outage independence.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-027 — Sender identity and enrichment

- **Milestone:** v0.3
- **Requirement / epic references:** EML-009, EML-010, EML-011, EML-012, EML-013, EML-014, EML-015, EML-025
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-026
- **In scope:**
  - EML-009: Enrich senders with ASN, geographical and provider information where available.
  - EML-010: Maintain approved, unknown, suspicious and unauthorised sender classifications; separate service identification from approval.
  - EML-011: Support custom sender identities, classification rules and organisation/domain-specific approvals.
  - EML-012: Detect new senders, approved senders with authentication failures and previously approved senders not observed within a configured period.
  - EML-013: Correlate sending infrastructure across domains.
  - EML-014: Analyse forwarding and indirect mailflow where evidence permits; explicitly flag uncertainty.
  - EML-015: Show DMARC report coverage, data quality and authentication trends; avoid equating authentication with delivery.
  - EML-025: Detect suspicious sending observations and potential spoofing with evidence and uncertainty.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-009 — T: enrichment fixture and unavailable-provider case.
  - [ ] EML-010 — T: classification never implicitly authorises.
  - [ ] EML-011 — T: rule precedence and scoped approval.
  - [ ] EML-012 — T: historical report fixtures; absence is not proof of disuse.
  - [ ] EML-013 — T: shared sender investigation.
  - [ ] EML-014 — T: insufficient evidence remains unknown.
  - [ ] EML-015 — I/T: incomplete-report fixtures and UI wording.
  - [ ] EML-025 — T: unknown sender is not automatically malicious.
  - [ ] Verify confidence, explicit approval, evidence limits and cross-domain scoping.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-028 — SPF and DKIM configuration assistance

- **Milestone:** v0.3
- **Requirement / epic references:** CFG-001, CFG-002, CFG-007, EML-029
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-027
- **In scope:**
  - CFG-001: Generate and validate SPF records, analyse lookup limits and visualise dependencies.
  - CFG-002: Recommend SPF flattening only with explicit stale-address, maintenance and provider-change warnings.
  - CFG-007: Provide DKIM selector and key assessment guidance.
  - EML-029: Attempt DKIM selector discovery using known evidence; do not claim exhaustive discovery.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CFG-001 — T: nested mechanism and budget fixtures.
  - [ ] CFG-002 — I/T: recommendation and warnings.
  - [ ] CFG-007 — D: invalid selector remediation.
  - [ ] EML-029 — T: discovered selector and unknown-selector coverage.
  - [ ] Test generated records, lookup limits, flattening warnings and non-exhaustive discovery.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-029 — DMARC rollout assistant

- **Milestone:** v0.3
- **Requirement / epic references:** CFG-003, CFG-004, CFG-005, CFG-006, CFG-012
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-027
- **In scope:**
  - CFG-003: Generate and validate DMARC records and policy changes.
  - CFG-004: Assess DMARC rollout readiness using observed alignment failures, approved and unknown senders and coverage.
  - CFG-005: Simulate proposed DMARC policy effects on historical data, identify affected legitimate senders and state limitations.
  - CFG-006: Suggest staged rollout, track milestones and reassess after manually applied changes.
  - CFG-012: Preview before/after configurations and export proposed changes for manual application.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CFG-003 — T: proposed record validation.
  - [ ] CFG-004 — T: incomplete evidence prevents confident readiness claim.
  - [ ] CFG-005 — T: deterministic historical scenario.
  - [ ] CFG-006 — D: complete staged workflow.
  - [ ] CFG-012 — T: export contains no automatic write action.
  - [ ] Verify historical simulation, coverage warnings, staged rollout and manual-only changes.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-030 — Forensic and TLS report processing

- **Milestone:** v0.3
- **Requirement / epic references:** EML-016, EML-017
- **Cross-cutting verification anchors:** NFR-018, SEC-002, SEC-004, SEC-012
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-026
- **In scope:**
  - EML-016: Support opt-in DMARC forensic (RUF) ingestion with restricted access and configurable retention.
  - EML-017: Collect, parse and aggregate TLS-RPT reports and transport failures.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-016 — T: disabled by default; authorised access and expiry.
  - [ ] EML-017 — T: valid, malformed and duplicate JSON reports.
  - [ ] Approve RUF privacy model; test opt-in, encryption, retention and parser safety.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-031 — SMTP assessment and DANE prerequisites

- **Milestone:** v0.3
- **Requirement / epic references:** EML-027, EML-021, CFG-009
- **Cross-cutting verification anchors:** SEC-005
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-030, WP-014
- **In scope:**
  - EML-027: Assess authorised SMTP endpoint availability, TLS configuration and certificates.
  - EML-021: Validate SMTP DANE TLSA records in the context of DNSSEC and certificate associations.
  - CFG-009: Generate TLS-RPT records and DANE TLSA records with dependency validation.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-027 — T: controlled endpoint tests.
  - [ ] EML-021 — T: secure, bogus and mismatched fixtures.
  - [ ] CFG-009 — T: record fixtures.
  - [ ] Approve DNSSEC validation approach early; implement trust-chain prerequisite for DANE without claiming full v0.4 DNSSEC coverage.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-032 — MTA-STS monitoring and policy assistant

- **Milestone:** v0.3
- **Requirement / epic references:** EML-018, CFG-008
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-031
- **In scope:**
  - EML-018: Monitor MTA-STS DNS records, HTTPS policy contents, certificate and policy accessibility.
  - CFG-008: Generate MTA-STS policies and DNS records and support external web-server export.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-018 — T: policy syntax, unavailable host and mismatch fixtures.
  - [ ] CFG-008 — T: valid policy generation.
  - [ ] Verify HTTPS retrieval, policy syntax, certificate and MX matches with egress controls.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-033 — Isolated MTA-STS hosting and publication

- **Milestone:** v0.3
- **Requirement / epic references:** EML-019, EML-020
- **Cross-cutting verification anchors:** NFR-005, SEC-011
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-032
- **In scope:**
  - EML-019: Support optional isolated multi-domain MTA-STS hosting, manual export and authenticated administrator-initiated publishing.
  - EML-020: Preserve last deployed MTA-STS policy independently of core availability; support atomic publication and rollback.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-019 — D/T: publish approved version and verify external retrieval.
  - [ ] EML-020 — T: core outage and failed deployment.
  - [ ] Approve publication protocol and isolation; test atomic deploy, rollback and core outage.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-034 — BIMI and header analysis

- **Milestone:** v0.3
- **Requirement / epic references:** EML-022, EML-023, CFG-010
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-029
- **In scope:**
  - EML-022: Validate BIMI records and relevant dependencies without promising client display.
  - EML-023: Analyse supplied email headers, distinguishing claimed headers from trusted evidence.
  - CFG-010: Provide BIMI validation and configuration guidance.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-022 — T: valid and invalid fixture.
  - [ ] EML-023 — T: malformed and forged-header fixtures.
  - [ ] CFG-010 — T: required dependencies missing.
  - [ ] Validate dependencies and forged headers; no client display guarantee.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-035 — Synthetic delivery tests

- **Milestone:** v0.3
- **Requirement / epic references:** EML-028
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P2
- **Status:** Proposed
- **Dependencies:** WP-031
- **In scope:**
  - EML-028: Support optional synthetic email delivery tests with explicitly configured destinations and bounded volume; distinguish delivery from inbox placement.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EML-028 — D: consented test mailbox and failure handling.
  - [ ] Explicit recipients, rate bounds and delivery vs inbox distinction.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-036 — Advanced email release gate

- **Milestone:** v0.3
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-028, WP-029, WP-030, WP-033, WP-034, WP-035
- **In scope:**
  - Verify all v0.3 requirements and sensitive report/hosting controls.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Verify all v0.3 requirements and sensitive report/hosting controls.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-037 — DNS views and resolver comparison

- **Milestone:** v0.4
- **Requirement / epic references:** AST-010, DNS-005, DNS-006, DNS-007, DNS-008, DNS-009
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-036
- **In scope:**
  - AST-010: Support internal and public namespaces with separate DNS perspectives.
  - DNS-005: Query authorised authoritative nameservers directly.
  - DNS-006: Compare multiple configured resolvers and preserve separate perspectives.
  - DNS-007: Detect split-horizon differences without treating intended differences as automatic failures.
  - DNS-008: Support configured internal and external DNS resolvers and TCP fallback.
  - DNS-009: Monitor propagation across selected resolvers with explicit observation limits.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-010 — T: identical name with distinct observations.
  - [ ] DNS-005 — T: delegation and timeout cases.
  - [ ] DNS-006 — T: differing answers remain distinct.
  - [ ] DNS-007 — T: expected internal/public divergence.
  - [ ] DNS-008 — T: truncation and resolver configuration.
  - [ ] DNS-009 — T: staggered response fixture.
  - [ ] Test split-horizon expectations, TCP fallback and resolver provenance.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-038 — DNSSEC, delegation and remediation

- **Milestone:** v0.4
- **Requirement / epic references:** DNS-010, DNS-011, CFG-011
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-037
- **In scope:**
  - DNS-010: Validate DNSSEC chain of trust and distinguish secure, insecure, bogus and indeterminate results.
  - DNS-011: Assess delegation, glue and nameserver health.
  - CFG-011: Provide DNSSEC remediation recommendations.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] DNS-010 — T: signed test zones and failure fixtures.
  - [ ] DNS-011 — T: inconsistent delegation fixture.
  - [ ] CFG-011 — D: broken trust chain recommendation.
  - [ ] Verify trust chain states, glue and delegation fixtures; reuse DANE prerequisite.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-039 — Asset relationships and DNS dependencies

- **Milestone:** v0.4
- **Requirement / epic references:** AST-012, DNS-013, DNS-012, EAS-009
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-037
- **In scope:**
  - AST-012: Maintain typed asset relationships and provenance.
  - DNS-013: Map DNS dependencies including MX, NS and CNAME relationships.
  - DNS-012: Detect wildcard DNS responses and account for them in discovery.
  - EAS-009: Map endpoints, IPs, providers, certificates and domain relationships.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-012 — T: shared IP linked to multiple domains.
  - [ ] DNS-013 — D: navigate dependency graph.
  - [ ] DNS-012 — T: wildcard and explicit-record fixture.
  - [ ] EAS-009 — D: related asset navigation.
  - [ ] Test typed edges, wildcard responses and scoped dependency graphs.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-040 — Passive discovery and certificate transparency

- **Milestone:** v0.4
- **Requirement / epic references:** AST-005, EAS-001, EAS-002
- **Cross-cutting verification anchors:** SEC-013
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-039
- **In scope:**
  - AST-005: Discover subdomains and related assets without automatically expanding active scope.
  - EAS-001: Discover subdomains passively and record discovery provenance.
  - EAS-002: Collect Certificate Transparency observations and map associated names.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-005 — T: discovered external asset remains unauthorised.
  - [ ] EAS-001 — T: passive source fixture.
  - [ ] EAS-002 — T: duplicate certificate and SAN fixture.
  - [ ] Record provenance; discovered assets never automatically grant active scope.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-041 — Controlled active discovery

- **Milestone:** v0.4
- **Requirement / epic references:** EAS-003, EAS-010
- **Cross-cutting verification anchors:** SEC-008, SEC-013
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-040, WP-014
- **In scope:**
  - EAS-003: Provide controlled active DNS enumeration only for separately authorised scope.
  - EAS-010: Enforce per-domain scope, rate limits and assessment windows via common controls.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EAS-003 — T: out-of-scope targets rejected.
  - [ ] EAS-010 — T: scope and rate tests.
  - [ ] Approve enumeration limits and authorisation; test windows, rate limits and kill switch.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-042 — Endpoint and certificate monitoring

- **Milestone:** v0.4
- **Requirement / epic references:** EAS-004, EAS-005, EAS-006
- **Cross-cutting verification anchors:** SEC-005
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-041
- **In scope:**
  - EAS-004: Assess authorised HTTP/HTTPS availability and TLS properties.
  - EAS-005: Track certificate validity, expiry, issuer and hostname matching.
  - EAS-006: Monitor domain registration expiry where available and mark missing data unknown.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EAS-004 — T: controlled endpoints, redirects and failures.
  - [ ] EAS-005 — T: expired and mismatched certificates.
  - [ ] EAS-006 — T: RDAP expiry absent and present.
  - [ ] Verify TLS, expiry and unavailable registration data; use shared scope controls.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-043 — Dangling dependencies and takeover risk

- **Milestone:** v0.4
- **Requirement / epic references:** EAS-007, EAS-008
- **Cross-cutting verification anchors:** SEC-013
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-042
- **In scope:**
  - EAS-007: Detect dangling DNS dependencies with evidence.
  - EAS-008: Detect potential cloud/SaaS takeover conditions using versioned fingerprints; never claim resources or exploit.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] EAS-007 — T: unresolved versus transient error.
  - [ ] EAS-008 — T: fingerprint and ambiguous response fixtures.
  - [ ] Test versioned fingerprints and confidence; no exploitation or resource claiming.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-044 — DNS and attack surface release gate

- **Milestone:** v0.4
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-038, WP-043
- **In scope:**
  - Verify all v0.4 requirements and scope regression evidence.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Verify all v0.4 requirements and scope regression evidence.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-045 — Threat intelligence providers and enrichment

- **Milestone:** v0.5
- **Requirement / epic references:** TI-001, TI-002, TI-003, TI-006, TI-011, EML-024
- **Cross-cutting verification anchors:** NFR-008, SEC-010, TGT-007
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-044
- **In scope:**
  - TI-001: Support optional DNS-based IP and domain reputation providers.
  - TI-002: Collect RDAP/WHOIS and ASN enrichment with provenance and availability indicators.
  - TI-003: Support approximate geographic IP enrichment without implying exact physical location.
  - TI-006: Consume configurable phishing and malicious-domain feeds and custom intelligence feeds.
  - TI-011: Respect provider rate limits, usage and redistribution restrictions; no mandatory paid API.
  - EML-024: Monitor sending IP/domain reputation through optional blocklist providers.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] TI-001 — T: provider adapter fixtures.
  - [ ] TI-002 — T: missing and rate-limited data.
  - [ ] TI-003 — I/T: display attribution and uncertainty.
  - [ ] TI-006 — T: import, deduplicate and handle failed feed.
  - [ ] TI-011 — I/T: provider licence and backoff review.
  - [ ] EML-024 — T: listed, unlisted, rate-limited and unavailable responses.
  - [ ] Review data rights and provider limits; reuse early enrichment contracts.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-046 — Lookalike and homograph monitoring

- **Milestone:** v0.5
- **Requirement / epic references:** TI-004, TI-005
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-045
- **In scope:**
  - TI-004: Generate and detect lookalike domains including typosquatting and IDN homographs.
  - TI-005: Use passive analysis for external lookalike domains by default.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] TI-004 — T: Unicode and permutation fixtures.
  - [ ] TI-005 — T: no active connection to unauthorised external host.
  - [ ] Verify IDN handling and passive external analysis.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-047 — Indicator lifecycle and investigation

- **Milestone:** v0.5
- **Requirement / epic references:** TI-007, TI-008, TI-009, TI-010
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-046
- **In scope:**
  - TI-007: Maintain IOC inventory with expiration, revalidation, source reliability and confidence.
  - TI-008: Correlate indicators with managed assets and findings.
  - TI-009: Support analyst notes, investigation history, benign/false-positive classifications and custom allow/block lists.
  - TI-010: Export indicators as CSV/JSON and provide external reputation lookup links.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] TI-007 — T: expiry and conflicting source fixtures.
  - [ ] TI-008 — T: matching indicator linked with evidence.
  - [ ] TI-009 — D/T: classification audit and scope.
  - [ ] TI-010 — T: scoped exports and safe links.
  - [ ] Test expiry, revalidation, notes, provenance and scoped exports.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-048 — Approval workflows and findings operations

- **Milestone:** v0.5
- **Requirement / epic references:** ADM-006, FND-006, FND-007, FND-008, FND-009, FND-010
- **Cross-cutting verification anchors:** NFR-011
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-044
- **In scope:**
  - ADM-006: Provide configurable approvals for risk acceptance, policy changes and sensitive operations; prevent self-approval when four-eyes enabled.
  - FND-006: Support finding ownership, comments, notes and evidence attachments.
  - FND-007: Support due dates, configurable severity SLAs and bulk operations.
  - FND-008: Support expiring risk acceptance with configurable approval and documented rationale.
  - FND-009: Support false-positive suppression with retained evidence and auditable decisions.
  - FND-010: Support configurable severity overrides with audit and approval where required.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-006 — T: single-admin and dual-approval modes.
  - [ ] FND-006 — T: assignment and authorised retrieval.
  - [ ] FND-007 — T: deadline and scoped bulk changes.
  - [ ] FND-008 — T: expiry and self-approval prevention when enabled.
  - [ ] FND-009 — T: suppression and revocation.
  - [ ] FND-010 — T: original severity preserved.
  - [ ] Approve separation-of-duties rules; test expiry, self-approval prevention and audit.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-049 — Finding correlation and advanced scoring

- **Milestone:** v0.5
- **Requirement / epic references:** FND-011, ANA-004, ANA-005
- **Cross-cutting verification anchors:** NFR-020
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-047, WP-048
- **In scope:**
  - FND-011: Correlate related findings across domains and modules without losing individual evidence.
  - ANA-004: Support domain criticality and configurable category weights; exclude non-applicable checks.
  - ANA-005: Apply approved critical finding score limits; retain accepted risks in technical posture and distinguish residual risk.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] FND-011 — T: shared dependency findings.
  - [ ] ANA-004 — T: weighted fixtures.
  - [ ] ANA-005 — T: accepted critical finding remains visible.
  - [ ] Approve weighting and critical caps; preserve technical weaknesses despite risk acceptance.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-050 — Baseline and planned change management

- **Milestone:** v0.5
- **Requirement / epic references:** CORE-005, CFG-013, DNS-017, DNS-018, DNS-019
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-048
- **In scope:**
  - CORE-005: Support built-in and custom baselines at organisation, group and domain scope; expected records, MX/NS, senders, DMARC, TLS, CAs and external dependencies.
  - CFG-013: Provide versioned baseline authoring and comparison tools.
  - DNS-017: Support expected DNS values, approved providers and dependencies through versioned baselines.
  - DNS-018: Record planned DNS changes, approved windows and administrator-confirmed expected changes.
  - DNS-019: Generate findings for unexpected changes without claiming proof of unauthorised activity.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CORE-005 — T: versioned baseline fixture.
  - [ ] CFG-013 — D: proposed baseline review.
  - [ ] DNS-017 — T: valid record violates expected baseline.
  - [ ] DNS-018 — D: planned versus observed comparison.
  - [ ] DNS-019 — T: unplanned change with provenance.
  - [ ] Test versioning, expected changes and uncertainty of authorisation claims.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-051 — Declarative check authoring

- **Milestone:** v0.5
- **Requirement / epic references:** CORE-004
- **Cross-cutting verification anchors:** NFR-017, SEC-004, SEC-008
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-050
- **In scope:**
  - CORE-004: Support versioned declarative JSON/YAML checks, DNS validation, bounded regex, custom thresholds and import/export; no arbitrary executable code.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CORE-004 — T: invalid schema, regex limit and execution rejection.
  - [ ] Approve bounded schema and safe regex; reject executable code and unsafe YAML.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-052 — Search, timelines and investigation navigation

- **Milestone:** v0.5
- **Requirement / epic references:** AST-013, ANA-010, ANA-011
- **Cross-cutting verification anchors:** SEC-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-049, WP-050
- **In scope:**
  - AST-013: Present asset timelines and historical observations.
  - ANA-010: Provide global search across domains, IP, ASN, certificates, senders, findings and checks; advanced filters and saved views.
  - ANA-011: Provide cross-module navigation, DNS dependency and email infrastructure graphs, and asset activity timelines.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] AST-013 — D: navigate from observation to history.
  - [ ] ANA-010 — T: scoped search and saved filter.
  - [ ] ANA-011 — D: investigation across modules.
  - [ ] Test cross-module links, saved views and object-scope filtering.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-053 — Notification routing and digests

- **Milestone:** v0.5
- **Requirement / epic references:** NTF-003, NTF-004, NTF-005, NTF-006
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-049
- **In scope:**
  - NTF-003: Route notifications by severity and domain group.
  - NTF-004: Deduplicate/correlate notifications and support maintenance windows without suppressing underlying evidence.
  - NTF-005: Provide daily/weekly digests and notification delivery history.
  - NTF-006: Expose relevant notification and finding data through authenticated REST API; no generic outgoing webhooks required.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] NTF-003 — T: routing rules and access scope.
  - [ ] NTF-004 — T: repeated finding and maintenance fixture.
  - [ ] NTF-005 — T: scheduled digest and failure reporting.
  - [ ] NTF-006 — T: scoped API access.
  - [ ] Verify deduplication, maintenance windows, delivery history and API scope.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-054 — Threat intelligence and operations release gate

- **Milestone:** v0.5
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-051, WP-052, WP-053
- **In scope:**
  - Verify all v0.5 requirements and provider rights.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Verify all v0.5 requirements and provider rights.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-055 — Enterprise identity providers

- **Milestone:** v0.6
- **Requirement / epic references:** ADM-003
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-054
- **In scope:**
  - ADM-003: Support OIDC including Microsoft Entra ID, LDAP/AD and SAML 2.0.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-003 — T: provider flows and invalid assertions.
  - [ ] Approve identity mapping and account linking; test OIDC/Entra, LDAP and SAML separately, local recovery and scoped RBAC.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-056 — Microsoft email infrastructure connectors

- **Milestone:** v0.6
- **Requirement / epic references:** INT-007, INT-008
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-055
- **In scope:**
  - INT-007: Integrate Microsoft 365 / Exchange Online for accepted domains and relevant configuration/authentication assessment using supported Graph and Exchange interfaces.
  - INT-008: Integrate on-premises Exchange using supported PowerShell interfaces for accepted domains, connectors, certificates and TLS configuration.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-007 — T/I: documented permission and live or controlled connector tests.
  - [ ] INT-008 — T/I: supported transport and least privilege.
  - [ ] Approve supported management transport and least privilege; verify Graph plus Exchange interfaces.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-057 — DNS provider connectors: Microsoft and Cloudflare

- **Milestone:** v0.6
- **Requirement / epic references:** INT-009, INT-010
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-056
- **In scope:**
  - INT-009: Integrate Cloudflare DNS using read-only API permissions.
  - INT-010: Integrate Microsoft DNS Server for authorised inventory.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-009 — T: zone inventory and permission scope.
  - [ ] INT-010 — T: scoped zone collection.
  - [ ] Test read-only inventory and permission errors.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-058 — DNS provider connectors: Azure and AWS

- **Milestone:** v0.6
- **Requirement / epic references:** INT-013, INT-014
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-057
- **In scope:**
  - INT-013: Integrate Azure DNS using scoped read-only permissions.
  - INT-014: Integrate AWS Route 53 using scoped read-only permissions.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-013 — T: zone fixture.
  - [ ] INT-014 — T: zone fixture.
  - [ ] Test scoped credentials, paging and provider throttling.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-059 — DNS provider connectors: Google and PowerDNS

- **Milestone:** v0.6
- **Requirement / epic references:** INT-012, INT-015
- **Cross-cutting verification anchors:** Applicable controls inherited
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-058
- **In scope:**
  - INT-012: Integrate PowerDNS using read-only interfaces.
  - INT-015: Integrate Google Cloud DNS using scoped read-only permissions.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-012 — T: zone fixture.
  - [ ] INT-015 — T: zone fixture.
  - [ ] Test normalisation and read-only permission boundaries.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-060 — Zone import and transfer

- **Milestone:** v0.6
- **Requirement / epic references:** INT-011, INT-017
- **Cross-cutting verification anchors:** SEC-004
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-059
- **In scope:**
  - INT-011: Integrate BIND through zone-file import.
  - INT-017: Support explicitly authorised AXFR/IXFR zone transfer; exclude RFC 2136 dynamic updates.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-011 — T: zone parser fixtures.
  - [ ] INT-017 — T: allowed transfer and denied write.
  - [ ] Verify authorised AXFR/IXFR and safe zone parsing; no dynamic updates.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-061 — Constrained generic REST connector and discovery

- **Milestone:** v0.6
- **Requirement / epic references:** INT-016, AST-004
- **Cross-cutting verification anchors:** SEC-005
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-060
- **In scope:**
  - INT-016: Provide generic REST connector with constrained destinations, methods, schema and credential handling.
  - AST-004: Discover domains through configured integrations.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] INT-016 — T: prohibited destination and write rejected.
  - [ ] AST-004 — T: connector fixture imports without duplication.
  - [ ] Test destination/method restrictions, deduplication and provenance.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-062 — Teams and Syslog notifications

- **Milestone:** v0.6
- **Requirement / epic references:** NTF-002
- **Cross-cutting verification anchors:** SEC-003
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-061
- **In scope:**
  - NTF-002: Support Microsoft Teams and configurable Syslog delivery.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] NTF-002 — T: controlled destination and delivery status.
  - [ ] Test delivery, failure and redaction without leaking credentials.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-063 — Enterprise integrations release gate

- **Milestone:** v0.6
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-062
- **In scope:**
  - Verify all v0.6 requirements using supported interfaces and record untested live providers.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Verify all v0.6 requirements using supported interfaces and record untested live providers.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-064 — Advanced dashboards and scheduled reporting

- **Milestone:** v0.7
- **Requirement / epic references:** ANA-006, ANA-007, ANA-008
- **Cross-cutting verification anchors:** SEC-005
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-063
- **In scope:**
  - ANA-006: Show top sending sources, DNS changes, threat indicators, expiration timeline and integration/assessment failures.
  - ANA-007: Provide executive and technical dashboards, role-specific defaults and personal configurable widgets.
  - ANA-008: Generate deterministic management summaries and scheduled PDF reports.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ANA-006 — D: relevant widgets drill down.
  - [ ] ANA-007 — T: preferences persist and scope enforced.
  - [ ] ANA-008 — T: PDF matches authorised fixture data.
  - [ ] Test deterministic summaries, PDF safety, preferences and scoped aggregates.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-065 — Compliance frameworks and control mapping

- **Milestone:** v0.7
- **Requirement / epic references:** CMP-001, CMP-002, CMP-007
- **Cross-cutting verification anchors:** SEC-010
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-063
- **In scope:**
  - CMP-001: Maintain versioned BSI IT-Grundschutz, ISO 27001 and NIS2 evidence mappings subject to redistribution rights.
  - CMP-002: Support custom control frameworks and individual control status.
  - CMP-007: State that mappings are evidence support, not certification or proof of legal compliance.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CMP-001 — I: mapping sources, versions and licence review.
  - [ ] CMP-002 — T: create and assess custom framework.
  - [ ] CMP-007 — I: UI and reports wording.
  - [ ] Review rights before bundling content; verify versioned mappings and limitations.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-066 — Compliance evidence and audit exports

- **Milestone:** v0.7
- **Requirement / epic references:** CMP-003, CMP-004, CMP-005, CMP-006
- **Cross-cutting verification anchors:** SEC-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-065
- **In scope:**
  - CMP-003: Link automatic technical evidence and manual evidence attachments to controls.
  - CMP-004: Support documented compliance exceptions and auditor-specific read-only access.
  - CMP-005: Provide historical compliance posture reports and baseline comparison.
  - CMP-006: Export audit evidence packages with provenance, scope and redaction controls.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] CMP-003 — T: provenance and authorised access.
  - [ ] CMP-004 — T: auditor cannot mutate or access out-of-scope evidence.
  - [ ] CMP-005 — T: historical framework versions preserved.
  - [ ] CMP-006 — T: export contents and permission checks.
  - [ ] Test scoped auditor access, historical evidence and redacted exports.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-067 — Advanced backup destinations and recovery UI

- **Milestone:** v0.7
- **Requirement / epic references:** ADM-009, ADM-010
- **Cross-cutting verification anchors:** NFR-012, NFR-018, SEC-001, SEC-002, TGT-004
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-063
- **In scope:**
  - ADM-009: Support local, mounted network and S3-compatible backup destinations, retention schedules and failure notifications.
  - ADM-010: Support scheduled restore integrity validation and backup/restore management through the UI.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-009 — T: each destination and rotation.
  - [ ] ADM-010 — D: isolated restore test and status.
  - [ ] Test local, mounted and S3-compatible targets, schedules, encrypted backups and fresh restore.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-068 — Release update and offline distribution

- **Milestone:** v0.7
- **Requirement / epic references:** ADM-011, ADM-017
- **Cross-cutting verification anchors:** NFR-002, NFR-007, NFR-008, NFR-009, NFR-013, NFR-019, SEC-009
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P1
- **Status:** Proposed
- **Dependencies:** WP-067
- **In scope:**
  - ADM-011: Provide stable release notifications, release notes, compatibility checks, pre-update backup and signed image verification.
  - ADM-017: Support IPv4/IPv6, AMD64/ARM64 and offline installation/update packages.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] ADM-011 — T/I: invalid signature and failed preflight.
  - [ ] ADM-017 — T: platform matrix and offline deployment.
  - [ ] Approve signing trust and offline format; test signature rejection, upgrade recovery and both architectures/IP families.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-069 — Operational maturity release gate

- **Milestone:** v0.7
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-064, WP-066, WP-068
- **In scope:**
  - Verify all v0.7 requirements and applicable operational tests.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Verify all v0.7 requirements and applicable operational tests.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-070 — Representative workload and scalability validation

- **Milestone:** v0.8
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-003, NFR-004, NFR-006, NFR-014, SEC-008, TGT-003
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-069
- **In scope:**
  - Approve workload and thresholds; benchmark 1,000 domains, report ingestion, storage growth, queue lag and dashboard p95.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Approve workload and thresholds; benchmark 1,000 domains, report ingestion, storage growth, queue lag and dashboard p95.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-071 — Security regression and independent review gate

- **Milestone:** v0.8
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-010, NFR-011, SEC-003, SEC-004, SEC-005, SEC-006, SEC-007, SEC-009, SEC-011, SEC-012, SEC-013, SEC-014
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-070
- **In scope:**
  - Run parser fuzzing, RBAC, SSRF, supply-chain and active-scope tests; escalate independent expert review where warranted.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Run parser fuzzing, RBAC, SSRF, supply-chain and active-scope tests; escalate independent expert review where warranted.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-072 — Recovery, migration and accessibility validation

- **Milestone:** v0.8
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-009, NFR-012, NFR-013, NFR-015, TGT-004
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-071
- **In scope:**
  - Run restore and failed-update exercises, platform matrix and accessibility tests; record measured RPO/RTO.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Run restore and failed-update exercises, platform matrix and accessibility tests; record measured RPO/RTO.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-073 — Hardening release gate

- **Milestone:** v0.8
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** TGT-006
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-072
- **In scope:**
  - PO evaluates benchmark results, remediation, outstanding risks and documentation.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] PO evaluates benchmark results, remediation, outstanding risks and documentation.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-074 — Final stable release candidate and acceptance

- **Milestone:** v1.0
- **Requirement / epic references:** Milestone governance / release verification
- **Cross-cutting verification anchors:** NFR-001, NFR-005, NFR-016, SEC-009, SEC-010, SEC-014, TGT-001, TGT-006, TGT-007
- **Owner:** DEV (PO owns acceptance and governance decisions)
- **Priority:** P0
- **Status:** Proposed
- **Dependencies:** WP-073 and the [WP-075](#wp-075--official-runtime-image-release-gate) official-image gate for the exact stable candidate.
- **In scope:**
  - Reconcile all requirements, verify signed artifacts/SBOM, documentation and all release-blocking controls; obtain human decisions for material residual risks.
- **Out of scope:** Unlisted capabilities, later-milestone expansion and changes to production infrastructure; exceptions require PO approval.
- **Acceptance criteria:**
  - [ ] Reconcile all requirements, verify signed artifacts/SBOM, documentation and all release-blocking controls; obtain human decisions for material residual risks.
  - [ ] Applicable security, regression, documentation and operational checks pass; evidence is linked to the tested revision.
- **Required approvals / ADRs:** PO readiness approval; applicable ROADMAP section 5 decisions and AGENTS.md approval gates; record exact ADR references before starting.
- **Implementation reference:** Pending.
- **Verification evidence:** Not executed.
- **Review decision and revision:** Pending PO review.
- **Remaining risks / blockers:** Not assessed; DEV to identify before implementation.

### WP-075 — Official runtime image release gate

- **Milestone:** v1.0 — Production-ready stable release.
- **Requirement / epic references:** SEC-009, SEC-010, ADM-012, ADM-016, DEC-057/059, RSK-018/021.
- **Owner:** DEV (PO verifies and accepts exact evidence)
- **Priority:** P0 at the release gate
- **Status:** Blocked pending passing official images. F-018 is open.
- **Dependencies:** The reviewed WP-002 deployment controls and an identifiable candidate with exact image pins, on amd64 and arm64.
- **In scope:** Track F-018, survey official PostgreSQL and Caddy digests, and validate selected pins through Docker Compose. Link scanner database version, SBOM, scanner output and applicable dispositions to each exact digest and platform. Rerun applicable install, upgrade, restore and proxy verification after image changes.
- **Out of scope:** Shipping or deriving third-party runtime images, lowering scan policy, accepting a material risk exception, or publishing.
- **Acceptance criteria:**
  - [ ] Selected official PostgreSQL and Caddy images pass SEC-009 on both architectures. Fixable Critical/High findings fail the gate. Other gated findings have valid, scoped dispositions.
  - [ ] Exact image identity and applicable deployment, migration and recovery results are independently reviewed before release acceptance.
- **Required approvals / ADRs:** DEC-057 remains in force. PO reviews the exact candidate. Approval of a material risk exception is reserved to the human project owner.
- **Implementation reference / verification evidence:** [23 December survey 51255324846](https://github.com/Patgart/AEGIS/actions/runs/51255324846). No passing PostgreSQL or Caddy candidate on amd64 or arm64. [25 December survey 51780024197](https://github.com/Patgart/AEGIS/actions/runs/51780024197) completed on both platforms. No passing candidate. Retain the Caddy curl matches and resurvey on a relevant upstream or scanner change and before WP-075. No repin without review.
- **Review decision and revision:** DEC-059 moved F-018 from the development dependency chain to this package. The human owner's follow-up limits package closure to the v1.0 release gate.
- **Remaining risks / blockers:** Passing official digests and complete exact-candidate proof. F-018 belongs to WP-075 and gates only acceptance and integration of the WP-075 implementation commit and the v1.0 release.

## 5. Cross-cutting verification matrix

These controls apply as soon as relevant. The packages below are explicit evidence anchors; final release review must reconcile every requirement. Proposed targets require approved test conditions.

| Requirement | Verification anchors | Verification |
|---|---|---|
| NFR-001 | WP-002, WP-004, WP-010, WP-074 | D: fresh host installation. |
| NFR-002 | WP-003, WP-009, WP-025, WP-068 | D: routine operational tasks. |
| NFR-003 | WP-026, WP-070 | B: resource profile. |
| NFR-004 | WP-026, WP-070 | B: sustained workload and backlog recovery. |
| NFR-005 | WP-010, WP-026, WP-033, WP-074 | T: outage simulation. |
| NFR-006 | WP-001, WP-008, WP-070 | I: ADR and dependency review. |
| NFR-007 | WP-003, WP-068 | T/I: contract comparison. |
| NFR-008 | WP-007, WP-045, WP-068 | I/T: network and configuration review. |
| NFR-009 | WP-002, WP-068, WP-072 | T: platform matrix. |
| NFR-010 | WP-002, WP-071 | I/T: container configuration. |
| NFR-011 | WP-006, WP-048, WP-071 | T: audit and access tests. |
| NFR-012 | WP-009, WP-067, WP-072 | T: complete restore drill. |
| NFR-013 | WP-002, WP-068, WP-072 | T: supported upgrade path. |
| NFR-014 | WP-008, WP-070 | T: component failure and redaction. |
| NFR-015 | WP-003, WP-072 | I/T: accessibility audit. |
| NFR-016 | WP-003, WP-074 | I/T: localisation checks. |
| NFR-017 | WP-007, WP-013, WP-051 | T: contract tests. |
| NFR-018 | WP-025, WP-030, WP-067 | T: expiry and access tests. |
| NFR-019 | WP-007, WP-068 | T: disconnected deployment. |
| NFR-020 | WP-013, WP-023, WP-049 | T: replay fixtures. |
| SEC-001 | WP-006, WP-009, WP-067 | T/I: key lifecycle. |
| SEC-002 | WP-006, WP-020, WP-030, WP-067 | T/I: storage and restore review. |
| SEC-003 | WP-006, WP-008, WP-062, WP-071 | T: seeded secret detection. |
| SEC-004 | WP-020, WP-030, WP-051, WP-060, WP-071 | T: negative fixtures and fuzzing. |
| SEC-005 | WP-007, WP-014, WP-031, WP-042, WP-061, WP-064, WP-071 | T: rebinding, redirect, private and metadata destination cases. |
| SEC-006 | WP-005, WP-012, WP-022, WP-024, WP-052, WP-066, WP-071 | T: negative authorisation matrix. |
| SEC-007 | WP-004, WP-005, WP-071 | T: security regression suite. |
| SEC-008 | WP-008, WP-015, WP-020, WP-041, WP-051, WP-070 | T/B: resource exhaustion fixtures. |
| SEC-009 | WP-001, WP-002, WP-010, WP-068, WP-071, WP-074 | I/T: pipeline and invalid signature tests. |
| SEC-010 | WP-001, WP-045, WP-065, WP-074 | I: licence inventory and decision record. |
| SEC-011 | WP-033, WP-071 | T: network isolation and policy retrieval. |
| SEC-012 | WP-030, WP-071 | T: activation and data access tests. |
| SEC-013 | WP-011, WP-014, WP-040, WP-041, WP-043, WP-071 | T/I: active assessment and scope controls. |
| SEC-014 | WP-001, WP-071, WP-074 | I: recorded review against revision. |
| TGT-001 | WP-010, WP-074 | Timed clean installation. |
| TGT-002 | WP-019, WP-026 | Timed onboarding. |
| TGT-003 | WP-026, WP-070 | Load test. |
| TGT-004 | WP-009, WP-067, WP-072 | Backup and recovery exercise. |
| TGT-005 | WP-020, WP-022, WP-026 | Replay fixtures. |
| TGT-006 | WP-010, WP-026, WP-036, WP-044, WP-054, WP-063, WP-069, WP-073, WP-074 | PO release review. |
| TGT-007 | WP-007, WP-045, WP-074 | Dependency and offline review. |

## 6. Traceability index

| Requirement | Primary package |
|---|---|
| AST-001 | WP-011 |
| AST-002 | WP-012 |
| AST-003 | WP-019 |
| AST-004 | WP-061 |
| AST-005 | WP-040 |
| AST-006 | WP-011 |
| AST-007 | WP-011 |
| AST-008 | WP-011 |
| AST-009 | WP-019 |
| AST-010 | WP-037 |
| AST-011 | WP-014 |
| AST-012 | WP-039 |
| AST-013 | WP-052 |
| AST-014 | WP-011 |
| AST-015 | WP-012 |
| AST-016 | WP-019 |
| EML-001 | WP-018 |
| EML-002 | WP-018 |
| EML-003 | WP-018 |
| EML-004 | WP-020 |
| EML-005 | WP-022 |
| EML-006 | WP-022 |
| EML-007 | WP-020 |
| EML-008 | WP-022 |
| EML-009 | WP-027 |
| EML-010 | WP-027 |
| EML-011 | WP-027 |
| EML-012 | WP-027 |
| EML-013 | WP-027 |
| EML-014 | WP-027 |
| EML-015 | WP-027 |
| EML-016 | WP-030 |
| EML-017 | WP-030 |
| EML-018 | WP-032 |
| EML-019 | WP-033 |
| EML-020 | WP-033 |
| EML-021 | WP-031 |
| EML-022 | WP-034 |
| EML-023 | WP-034 |
| EML-024 | WP-045 |
| EML-025 | WP-027 |
| EML-026 | WP-018 |
| EML-027 | WP-031 |
| EML-028 | WP-035 |
| EML-029 | WP-028 |
| DNS-001 | WP-016 |
| DNS-002 | WP-016 |
| DNS-003 | WP-016 |
| DNS-004 | WP-016 |
| DNS-005 | WP-037 |
| DNS-006 | WP-037 |
| DNS-007 | WP-037 |
| DNS-008 | WP-037 |
| DNS-009 | WP-037 |
| DNS-010 | WP-038 |
| DNS-011 | WP-038 |
| DNS-012 | WP-039 |
| DNS-013 | WP-039 |
| DNS-014 | WP-016 |
| DNS-015 | WP-017 |
| DNS-016 | WP-016 |
| DNS-017 | WP-050 |
| DNS-018 | WP-050 |
| DNS-019 | WP-050 |
| DNS-020 | WP-016 |
| EAS-001 | WP-040 |
| EAS-002 | WP-040 |
| EAS-003 | WP-041 |
| EAS-004 | WP-042 |
| EAS-005 | WP-042 |
| EAS-006 | WP-042 |
| EAS-007 | WP-043 |
| EAS-008 | WP-043 |
| EAS-009 | WP-039 |
| EAS-010 | WP-041 |
| TI-001 | WP-045 |
| TI-002 | WP-045 |
| TI-003 | WP-045 |
| TI-004 | WP-046 |
| TI-005 | WP-046 |
| TI-006 | WP-045 |
| TI-007 | WP-047 |
| TI-008 | WP-047 |
| TI-009 | WP-047 |
| TI-010 | WP-047 |
| TI-011 | WP-045 |
| CFG-001 | WP-028 |
| CFG-002 | WP-028 |
| CFG-003 | WP-029 |
| CFG-004 | WP-029 |
| CFG-005 | WP-029 |
| CFG-006 | WP-029 |
| CFG-007 | WP-028 |
| CFG-008 | WP-032 |
| CFG-009 | WP-031 |
| CFG-010 | WP-034 |
| CFG-011 | WP-038 |
| CFG-012 | WP-029 |
| CFG-013 | WP-050 |
| FND-001 | WP-017 |
| FND-002 | WP-017 |
| FND-003 | WP-017 |
| FND-004 | WP-017 |
| FND-005 | WP-017 |
| FND-006 | WP-048 |
| FND-007 | WP-048 |
| FND-008 | WP-048 |
| FND-009 | WP-048 |
| FND-010 | WP-048 |
| FND-011 | WP-049 |
| ANA-001 | WP-023 |
| ANA-002 | WP-023 |
| ANA-003 | WP-023 |
| ANA-004 | WP-049 |
| ANA-005 | WP-049 |
| ANA-006 | WP-064 |
| ANA-007 | WP-064 |
| ANA-008 | WP-064 |
| ANA-009 | WP-024 |
| ANA-010 | WP-052 |
| ANA-011 | WP-052 |
| CMP-001 | WP-065 |
| CMP-002 | WP-065 |
| CMP-003 | WP-066 |
| CMP-004 | WP-066 |
| CMP-005 | WP-066 |
| CMP-006 | WP-066 |
| CMP-007 | WP-065 |
| INT-001 | WP-007 |
| INT-002 | WP-021 |
| INT-003 | WP-021 |
| INT-004 | WP-020 |
| INT-005 | WP-020 |
| INT-006 | WP-021 |
| INT-007 | WP-056 |
| INT-008 | WP-056 |
| INT-009 | WP-057 |
| INT-010 | WP-057 |
| INT-011 | WP-060 |
| INT-012 | WP-059 |
| INT-013 | WP-058 |
| INT-014 | WP-058 |
| INT-015 | WP-059 |
| INT-016 | WP-061 |
| INT-017 | WP-060 |
| INT-018 | WP-021 |
| NTF-001 | WP-024 |
| NTF-002 | WP-062 |
| NTF-003 | WP-053 |
| NTF-004 | WP-053 |
| NTF-005 | WP-053 |
| NTF-006 | WP-053 |
| ADM-001 | WP-004 |
| ADM-002 | WP-004 |
| ADM-003 | WP-055 |
| ADM-004 | WP-005 |
| ADM-005 | WP-005 |
| ADM-006 | WP-048 |
| ADM-007 | WP-025 |
| ADM-008 | WP-009 |
| ADM-009 | WP-067 |
| ADM-010 | WP-067 |
| ADM-011 | WP-068 |
| ADM-012 | WP-002 |
| ADM-013 | WP-008 |
| ADM-014 | WP-008 |
| ADM-015 | WP-007 |
| ADM-016 | WP-002 |
| ADM-017 | WP-068 |
| ADM-018 | WP-003 |
| ADM-019 | WP-006 |
| ADM-020 | WP-004 |
| ADM-021 | WP-006 |
| ADM-022 | WP-007 |
| CORE-001 | WP-013 |
| CORE-002 | WP-014 |
| CORE-003 | WP-014 |
| CORE-004 | WP-051 |
| CORE-005 | WP-050 |
| CORE-006 | WP-015 |
| CORE-007 | WP-015 |
| CORE-008 | WP-014 |
| CORE-009 | WP-014 |
| CORE-010 | WP-013 |
| CORE-011 | WP-020 |
| CORE-012 | WP-003 |

## 7. Review and handoff

DEV records implementation reference, commands, environment, test results (passed/failed/skipped/not run), known limitations, migration/recovery effects and requested PO review in the coordination and status documents. PO inspects the actual revision and evidence, records acceptance or changes requested, and updates this backlog. No self-acceptance. Release gates require all applicable package acceptance and explicit disposition of deferred scope and risks.

## 8. Initial actions

PO: reconcile vision/requirements/roadmap, establish missing governance files, approve WP-001 scope and review architecture proposals. DEV: inspect repository and propose supported dependency versions, deployment/bootstrap design, licence compatibility and CI approach. Do not claim that a repository, CI run or deployment exists until verified.

These bootstrap instructions are historical. See the current package entries for evidence and acceptance.
