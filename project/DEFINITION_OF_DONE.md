# AEGIS — Definition of Done

| Field | Value |
|---|---|
| Version | 1.0 |
| Status | Governance baseline amended by DEC-066, DEC-077 and DEC-078. See BACKLOG.md for acceptance status. |
| Owner and acceptance authority | Product Owner (PO) |
| Implementation and verification | Developer (DEV) |
| Location | `project/DEFINITION_OF_DONE.md` |
| Governing sources | [AGENTS.md](../AGENTS.md), [VISION.md](VISION.md), [REQUIREMENTS.md](REQUIREMENTS.md), [ROADMAP.md](ROADMAP.md), [BACKLOG.md](BACKLOG.md), [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md) |

## 1. Purpose and applicability

The Definition of Done (DoD) establishes the minimum engineering, security, operational and governance quality required for every AEGIS work package. It applies to application code, infrastructure, integrations, migrations, tests, documentation, fixes and release gates.

The DoD is cumulative with the approved work package, applicable requirement IDs, acceptance criteria (`AC-<requirement ID>`), reusable verification scenarios (`SC-01` through `SC-25`), cross-cutting CORE/NFR/SEC/TGT requirements and accepted ADRs. It does not replace or weaken any of these sources. Resolve conflicts through the PO before proceeding; escalate material scope, licensing or risk changes to the human project owner.

AEGIS has one PO and up to five DEV streams (DEC-087). DEV implements and provides evidence; PO reviews and accepts. No additional reviewer or independent expert is presumed to exist. Seek human or independent expert review where risk warrants it; if required review is unavailable, the gate remains unsatisfied.

**DEC-066 applies to DOD-002, DOD-017 and DOD-048.** A verified WP-002 development baseline is the authorised alternative to waiting for WP-002 acceptance. Record which revision and behaviours the package relies on. An open WP-002 alone cannot block acceptance of any other package. A demonstrated defect or missing mandatory evidence affecting this package still blocks it. Review WP-002 functionality independently of the existing Low F-076. Preserve the actual failed scan results, remediation and exact-image retest at WP-010. Milestone and release checks, including REL-003, are unchanged.

A package is done only when the PO records **Accepted** against an identifiable implementation revision after all applicable gates are satisfied. Code written, tests passing, a pull request opened or an image built are not equivalent to acceptance.

## 2. Completion lifecycle

| State | Authority | Meaning |
|---|---|---|
| Proposed | PO | Scope and priority defined; not authorised for implementation |
| Ready | PO | Dependencies, test design, scope and required approvals resolved |
| In Progress | DEV | Approved implementation underway |
| Ready for Review | DEV | Implementation complete to DEV's knowledge; evidence and limitations submitted |
| Changes Requested | PO | Specific defects or missing evidence must be addressed |
| Blocked | Recorded by responsible agent | Prerequisite, owner and required next action identified |
| Accepted | PO | Applicable criteria and DoD satisfied at reviewed revision |
| Deferred / Cancelled | PO, with human approval where required | Explicit change of delivery scope; not evidence of completion |

Up to five streams are active under DEC-087. Isolated implementation alone never satisfies this Definition of Done; the integrated revision must. Before starting, DEV confirms the Ready state, dependencies, relevant ADRs, test oracles and scope. Before handing off, DEV completes the applicable checklist below and reports any missing evidence honestly. PO reviews the actual diff and artifacts, not just the DEV summary. Corrections require renewed verification of affected behaviour and a new review decision. Prior evidence is retained for audit.

### Evidence during implementation (DEC-077)

Use targeted tests while iterating and run the complete applicable checks at the consolidated review boundary. Preserve mandatory per-change, CI, security and release checks. Record any failure when observed and verify its correction. Link prior evidence once with its revision and scope. Explain why unchanged evidence still applies, recheck affected behaviour and run every required exact-revision check. Never count an earlier run as a new pass.

A progress checkpoint records the revision, finished and remaining criteria, tests, blockers and next action. It neither requests acceptance nor replaces DOD-046–048. A partial review must identify the exact accepted subset and the remaining work.

### CI evidence and integration (DEC-078)

Record PR base, head, tested tree or SHA, event, platform, duration, executed groups and required result. For documentation-only changes retain input-diff proof and lightweight verification. Run the full applicable matrix on functional handoff and every required integration or release candidate. An unverified comparison, changed build input or uncertain classification requires full checks. No top-level filter may silently eliminate a required result.

DOD-032/046 require a coverage map when splitting suites. Check every expected group and platform, fixture lifecycle, negative controls and security result. Missing groups, timeouts, unexpected skips and cancellations remain visible and incomplete. Preserve failed release checks even when independent package evidence suffices. Measure wall time and aggregate runner minutes separately. Record trends and investigate regressions before raising budgets.

### Integration record (DEC-080)

Before integration verify the clean diff, ledger and approval, required check on the correct event and revision, actual selected groups, resolved threads and main compatibility. Capture the merge result and post-merge check at reconciliation. A draft, fast-only functional push or package acceptance alone cannot satisfy integration. Report timing and handoff bottlenecks separately from functional acceptance. [Delivery policy](DELIVERY.md) defines job selection and exceptions.

## 3. Mandatory completion checklist

Use stable DoD identifiers in handoffs and reviews. These controls are not new product requirement IDs. Every item must be assessed; conditional items require a reason and PO confirmation when not applicable. A documentation-only package need not execute unrelated application tests, but must verify links, references, accuracy and any affected executable examples.

### 3.1 Scope, architecture and implementation

- [ ] **DOD-001 — Traceability:** WP, milestone, primary requirements, applicable cross-cutting anchors and acceptance IDs are linked; no approved scope is silently omitted.
- [ ] **DOD-002 — Dependencies and approvals:** prerequisites and required ADRs are accepted or an explicit authorised alternative is recorded; no approval inferred from silence.
- [ ] **DOD-003 — Functional completeness:** approved behaviours, negative paths and edge cases are implemented; no production placeholders, hardcoded metrics or mock success responses used to claim completion.
- [ ] **DOD-004 — Architecture:** shared platform engines and contracts are reused; modular monolith and single-organisation boundaries preserved; new mandatory services justified and approved.
- [ ] **DOD-005 — Scope boundaries:** core remains outside mail flow and DNS resolution; integrations read-only by default; no AI dependency, arbitrary executable checks or automatic infrastructure remediation; isolated MTA-STS publication remains explicitly approved.
- [ ] **DOD-006 — Code quality:** cohesive changes, existing naming/typing/formatting conventions, understandable error handling, no unrelated refactoring or unexplained dead code.
- [ ] **DOD-007 — Dependencies:** supported compatible versions pinned as appropriate; changes reviewed for vulnerabilities, AGPL compatibility and separate data/feed redistribution rights.
- [ ] **DOD-008 — Repository integrity:** user changes preserved; actual diff reviewed; no secrets, generated sensitive artifacts or unauthorised destructive Git/deployment actions.

### 3.2 Security and privacy

- [ ] **DOD-009 — Input boundaries:** validate untrusted input at the backend; apply safe parsing, size/time/complexity limits, archive expansion limits and path traversal protections where applicable.
- [ ] **DOD-010 — Identity:** secure enrolment, authentication, MFA, session and recovery behaviour preserved; no default passwords, bypasses or weakened TLS verification.
- [ ] **DOD-011 — Authorisation:** enforce backend role and resource scope on direct objects, lists, aggregates, search, exports, attachments, bulk operations and queued jobs; test positive and negative access cases.
- [ ] **DOD-012 — Credentials:** encrypt sensitive credentials as required; keys remain outside the database; secrets absent from API output, logs, browser storage, fixtures and diagnostic exports; rotation/recovery documented.
- [ ] **DOD-013 — Assessment scope and egress:** explicit target authorisation, IPv4/IPv6 destination validation, DNS rebinding/redirect protection, sensitive destination denial, rate limits and kill switches tested where relevant; discovery cannot grant active scope.
- [ ] **DOD-014 — Safe execution:** declarative custom checks only; bound regex and processing resources; no unauthorised scans, exploitation or takeover resource claiming; fixtures or authorised environments used.
- [ ] **DOD-015 — Data protection:** RUF remains opt-in; restricted access, encryption, retention and deletion applied to relevant raw and derived data, evidence, exports and backups; synthetic test data used.
- [ ] **DOD-016 — Auditability:** relevant actions generate attributable, timestamped and appropriately redacted audit events; approval and exception history retained; audit access controlled.
- [ ] **DOD-017 — Threat review:** affected trust boundaries and abuse cases assessed; security regression tests executed; findings triaged and no unresolved risk blocking this package under DEC-066. Track separate release risks through the release gate.
- [ ] **DOD-018 — Deployment hardening:** least privilege, non-root where supported, minimal capabilities, private backend networks and no unrestricted Docker socket; only intended ports exposed.

### 3.3 Assessment and data integrity

- [ ] **DOD-019 — Protocol correctness:** standards and vendor behaviour validated against authoritative, version-appropriate sources; applicable check versions, assumptions and limitations documented.
- [ ] **DOD-020 — Evidence and provenance:** observations preserve source, timestamps, asset identity, DNS perspective and confidence where applicable; historical observations are not silently overwritten.
- [ ] **DOD-021 — Failure semantics:** PASS, FAIL, WARNING, INFO, UNKNOWN, ERROR, NOT_APPLICABLE and SKIPPED remain distinguishable; execution failure cannot create a false configuration failure or resolve an existing finding.
- [ ] **DOD-022 — Idempotency:** duplicate imports, job retries and repeated findings do not inflate statistics or create duplicate persistent records; concurrency and restart behaviour verified.
- [ ] **DOD-023 — Honest analysis:** sender identification does not imply approval; public DNS queries do not imply complete zone coverage; authentication does not prove inbox delivery; potential takeover is not confirmed exploitation; compliance mappings are not certification.
- [ ] **DOD-024 — Scoring and policies:** deterministic, versioned calculations; applicable checks and evidence quality accounted for; coverage, freshness and confidence distinct from score; risk acceptance does not erase technical weakness; policy overrides cannot weaken global scope restrictions.
- [ ] **DOD-025 — Persistence and migrations:** constraints, transactions, indexes and data integrity reviewed; migrations tested from clean and supported upgrade states; destructive changes require explicit approval and recovery plan.

### 3.4 Testing and verification

- [ ] **DOD-026 — Test design:** applicable acceptance IDs, scenario subcases, expected assertions and fixtures approved before Ready; package-specific regression coverage identified.
- [ ] **DOD-027 — Unit/static checks:** relevant unit tests, formatting, lint, type checks and build checks executed using actual documented commands; results recorded.
- [ ] **DOD-028 — Integration tests:** real supported local components used where required (database, broker, worker, controlled DNS/mail/HTTP fixtures); mock limitations clearly identified.
- [ ] **DOD-029 — API/UI tests:** contracts, permissions, validation, pagination, errors, empty/loading states and critical user workflows verified through applicable API, component and end-to-end tests.
- [ ] **DOD-030 — Adversarial tests:** applicable security scenarios from ACCEPTANCE_CRITERIA.md executed, including negative access, malicious input, scope escape and secret leakage cases.
- [ ] **DOD-031 — Provider tests:** live integration claims backed by authorised provider tests with redacted evidence; absent credentials or unavailable environments marked BLOCKED/NOT RUN rather than passed.
- [ ] **DOD-032 — Regression and reproducibility:** affected previously accepted behaviour rechecked; test environment, revision, fixture version, commands, exit codes and artifacts recorded; flaky failures investigated rather than hidden by reruns.
- [ ] **DOD-033 — Performance:** affected high-volume paths benchmarked against approved workload and resource conditions; early DNS/RUA benchmarks in v0.2; final scale gate in v0.8; no unmeasured performance guarantees.

### 3.5 Operations, deployment and recovery

- [ ] **DOD-034 — Deployability:** applicable clean deployment, image build, configuration validation, startup and readiness smoke tests pass; no unnecessary manual setup or mandatory paid/cloud service.
- [ ] **DOD-035 — Background reliability:** durable job state, bounded retries, timeouts, concurrency, recovery and idempotency verified; broker not sole authoritative store.
- [ ] **DOD-036 — Observability:** relevant structured logs, health/readiness, metrics and actionable errors available; diagnostics redacted; failure modes visible rather than silently ignored.
- [ ] **DOD-037 — Backup and restore:** changes affecting persistent state or keys covered by consistent backup and tested recovery; restore includes necessary protected key material or references; recovery instructions current.
- [ ] **DOD-038 — Upgrade and rollback:** migration and compatibility impact reviewed; pre-update backup and rollback/recovery path documented and tested as applicable; image rollback alone not assumed sufficient.
- [ ] **DOD-039 — Deployment compatibility:** applicable supported CPU architectures, IP families, external proxy, custom CA/resolver and restricted-network configurations verified; unavailable external functionality clearly indicated.
- [ ] **DOD-040 — Production independence:** core failures do not interrupt production email or DNS; optional MTA-STS host remains isolated and serves last approved policy independently when applicable.

### 3.6 API, user experience and documentation

- [ ] **DOD-041 — API contract:** OpenAPI and versioned endpoints updated; compatibility, scoped tokens, consistent errors and deprecation implications reviewed.
- [ ] **DOD-042 — User experience:** relevant workflows usable, accessible and consistent; both light/dark themes and internationalisation-ready strings addressed; technical uncertainty and limitations visible.
- [ ] **DOD-043 — Technical documentation:** affected architecture, ADRs, setup, configuration, integration permissions, network requirements, operations, troubleshooting and recovery documentation updated.
- [ ] **DOD-044 — User and release documentation:** affected user-facing instructions, release notes/changelog and examples accurate; commands verified where executable; no undocumented breaking changes.
- [ ] **DOD-045 — Traceability maintenance:** affected requirement, acceptance, backlog and decision references reconciled; PO maintains governance, `README.md` and `docs/installation/install-and-upgrade.md`. DEV maintains technical runbooks and `docs/THIRD_PARTY.md`. Check the inventory against actual dependency changes and record operator-facing impact in the handoff. Record risks and deviations.

### 3.7 Review and acceptance

- [ ] **DOD-046 — Evidence handoff:** exact commit or identifiable working-tree diff, scope, commands/results, applicable DoD statuses, limitations, approvals and residual risks provided.
- [ ] **DOD-047 — PO review:** actual diff and evidence reviewed; required independent expert review completed where warranted; review limitations disclosed; actionable findings resolved or formally handled by authorised decision.
- [ ] **DOD-048 — Acceptance:** every applicable mandatory acceptance criterion satisfied; no unresolved package blocker under DEC-066. PO records acceptance of exact revision and updates backlog, coordination and status records. DEV never self-accepts.

## 4. Applicability by change type

The matrix identifies additional emphasis, not exemptions from the checklist. Select all applicable change types.

| Change type | Minimum additional verification emphasis |
|---|---|
| Backend/business logic | Unit and integration tests, error semantics, permissions, transactions |
| Frontend | Component and browser tests, API errors, both themes, accessibility, scoped data |
| API/schema | OpenAPI contract diff, compatibility, negative permissions, migration and restore |
| Security check | Standards fixtures, positive/negative/unknown/error states, evidence and stable findings |
| Report ingestion | Hostile input, limits, deduplication, accurate counts, restart and privacy |
| Network/discovery | Scope, redirects, rebinding, IPv4/IPv6, rate limits and kill switch |
| Integration | Scoped credentials, permissions, retries, provider contract and authorised live validation |
| Identity/secrets | Isolation, bypass attempts, audit, key rotation/recovery, explicit design review |
| Infrastructure/update | Clean install, upgrade, rollback, resource use, network isolation and health |
| Backup/retention | Consistency, encryption, restoration, expiry and failure reporting |
| Documentation only | Accuracy, links, IDs, executable examples where relevant; reason for unrelated tests not applicable |
| Bug fix | Reproduction, regression test or justified alternative, affected prior acceptance rechecked |
| Release gate | Full applicable milestone criteria, prior regression, risk, artifact and approval checks |

## 5. Evidence and exceptions

Use the verification vocabulary from ACCEPTANCE_CRITERIA.md consistently: PASS, FAIL, NOT RUN, BLOCKED, SKIPPED, NOT APPLICABLE and PARTIAL. A checked box indicates verified completion, not intent. The template below is initially empty; never mark it passed by copying it.

| Status | Treatment |
|---|---|
| PASS | All applicable assertions satisfied at reviewed revision |
| FAIL | Defect; corrective work and retest required |
| NOT RUN / BLOCKED | No sufficient evidence; mandatory gate remains open |
| SKIPPED | Justification and PO review required; not proof of success |
| NOT APPLICABLE | Reason and PO confirmation required |
| PARTIAL | Parent criterion remains open until verified or scope formally changed |

A required test cannot be converted to NOT APPLICABLE solely because tooling, credentials, time or an environment are missing. A passing mock does not substitute for required live verification. A successful CI job alone is insufficient. No fixed code coverage percentage is introduced here; PO approves risk-based coverage and any later quantitative thresholds.

Record any permitted exception with scope, affected IDs, rationale, risk, compensating controls, owner, expiry/review date, evidence and approving authority in the decision/risk records. Material risk or scope changes require human project owner approval. Exceptions never fabricate test passes or override a mandatory release blocker; formally deferred requirements remain visibly outstanding. Do not waive applicable security, legal or production authorisation obligations through this document.

## 6. Milestone and release Definition of Done

All applicable work packages must be accepted at the milestone gate, with prior accepted functionality regression-tested and cross-cutting controls enforced from their first affected feature. Use the scenario coverage and workload definitions in ACCEPTANCE_CRITERIA.md; the table below references the canonical backlog gate IDs.

| Milestone | Gate WP | Release emphasis |
|---|---|---|
| v0.1 | WP-010 | Secure bootstrap, deployment, identity, CI, migration and restore |
| v0.2 | WP-026 | Balanced MVP, accurate RUA counts, DNS changes, findings, scope and early benchmarks |
| v0.3 | WP-036 | Advanced email protocols, RUF privacy, MTA-STS isolation |
| v0.4 | WP-044 | DNSSEC, DNS perspectives, authorised discovery and evidence quality |
| v0.5 | WP-054 | Threat intelligence, approvals, baselines, scoring and feed rights |
| v0.6 | WP-063 | Enterprise connectors, identity, scoped permissions and notifications |
| v0.7 | WP-069 | Reporting, compliance, offline operation, backup destinations and updates |
| v0.8 | WP-073 | Full performance, security, recovery, upgrade and artifact validation |
| v1.0 | WP-074 | All confirmed scope accepted or explicitly deferred; exact candidate approved |

### Release checklist

- [ ] **REL-001:** scope and requirement-to-WP-to-AC traceability reconciled; outstanding or deferred scope explicitly recorded.
- [ ] **REL-002:** applicable scenario suites and prior regression verified against exact release candidate; test matrix and limitations documented.
- [ ] **REL-003:** security findings, dependencies, licences and data redistribution rights reviewed; no release-blocking issues.
- [ ] **REL-004:** supported deployment, migrations, upgrade, backup and recovery verified at applicable milestone scope.
- [ ] **REL-005:** approved performance targets assessed at required milestones; measured results and conditions published accurately.
- [ ] **REL-006:** versioned artifacts, SBOM, signatures and integrity verification completed for distributed release candidates; signing trust documented.
- [ ] **REL-007:** release notes, installation, administration, security, API and recovery documentation current; known limitations disclosed.
- [ ] **REL-008:** PO records release acceptance against exact commit and image digests; human approval obtained where required; public publishing separately authorised.

Release readiness is not authorisation to deploy to production or publish artifacts. No version tag alone satisfies a release gate. At v1.0, complete the full supported runtime matrix and final 1,000-domain workload validation; do not claim readiness based only on image builds or unit tests.

## 7. Reusable DEV handoff template

Copy into the applicable persistent handoff/status record; link rather than duplicate extensive evidence.

```markdown
## Handoff — WP-XXX — YYYY-MM-DD — DEV
- Milestone / requirements / AC IDs / SC IDs:
- Implementation reference (commit or identifiable diff):
- Approved ADRs and decisions:
- Delivered scope / exclusions:
- Verification environment, fixture revision and commands:
- Results (PASS / FAIL / NOT RUN / BLOCKED / SKIPPED / NOT APPLICABLE / PARTIAL):
- Evidence references and exit codes:
- DoD item results (list applicable IDs; justify non-applicability):
- Security, data, migration and operational impact:
- Documentation updated:
- Remaining risks, blockers and requested reviews:
- Next action: PO review requested / Blocked
```

DEV may submit a partial handoff to disclose a blocker; this is not a claim that the package is Ready for Review or Accepted. Store redacted artifacts in controlled locations and never commit real credentials or raw sensitive reports.

## 8. Reusable PO acceptance template

```markdown
## Review — WP-XXX — revision
- Decision: Accepted / Changes Requested / Blocked
- Date and reviewing role:
- Reviewed commit or identifiable diff:
- Acceptance IDs and scenario results, with evidence:
- Applicable DoD items and status:
- Findings (severity, location, impact, required correction):
- Security and operational implications:
- Tests independently executed by PO (if any):
- Required expert review / authorisation and references:
- Approved exceptions, unverified assumptions and residual risks:
- Next action:
```

PO must distinguish direct inspection from reliance on DEV evidence and must not claim tests were independently executed if they were not. Acceptance applies to the recorded revision; subsequent material changes invalidate affected acceptance until rechecked. Update BACKLOG.md, relevant decision/risk records, AGENT_COORDINATION.md and the appropriate status file. This document remains the stable checklist, not a mutable completion tracker.

## 9. Maintenance and change control

PO owns this document. DEV may propose improvements with rationale and impact on affected work packages. Preserve stable DoD and REL IDs; never reuse retired IDs. Record changes in DECISION_LOG.md and update relevant acceptance or backlog references. Reassess previously accepted work when a changed mandatory control or regression affects it. Do not retroactively label unverified work as accepted.

This initial document elaborates the existing project governance into reusable checks. Exact test commands, tools, dependency versions and benchmark thresholds remain subject to architecture validation and PO approval. No implementation, testing, independent review or release acceptance is represented as completed.
