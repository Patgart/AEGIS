# AEGIS initialization report

2026-12-08

## 1. Executive summary

Phase 0 product governance is established. The repository is ready for two parallel foundation packages. The first core preview should demonstrate local sign-in, verified tenant isolation and DNS-based domain ownership. The MVP follows with secure manual/API aggregate DMARC analytics. Treat production readiness as a separate evidence-based release gate.

## 2. Current repository assessment

The inspected worktree was clean on `main` at `2a77d08`, tracking `origin/main`. Its one commit contains the product synopsis and GNU AGPL v3 license. There were no application sources, dependency manifests, migrations, Docker configuration, tests, CI files, ADRs or implemented security controls. Remote repository settings and deployment infrastructure were outside the verified evidence. [Project status](PROJECT_STATUS.md)

## 3. Product readiness

The vision, capability boundaries, prioritized backlog and measurable criteria are defined. No product capability has implementation or acceptance evidence yet. Keep Phase 1 synthetic and local. The MVP is an authenticated analytics workflow for independently verified domains. Operator adoption, technical capacity and production recovery targets require evidence. [Requirements](../product/REQUIREMENTS.md) · [MVP gates](../product/ACCEPTANCE_CRITERIA.md)

## 4. Proposed architecture

Use a modular monolith with React assets and FastAPI on one origin, PostgreSQL, a one-shot migration entry point and private Linux Compose. Keep a versioned API and add workers after an ingestion decision. Defer broker, cache, dedicated DNS resolver and optional providers until required. A single Compose host shares a failure domain. Validate dependency versions, licenses, backup/restore and performance against a reference deployment. [Architecture overview](../architecture/OVERVIEW.md) · [Technology assessment](../architecture/TECHNOLOGY_STACK.md)

## 5. Architectural decisions

| ADR | Disposition |
| --- | --- |
| [ADR-0001](../decisions/ADR-0001.md) | Approved with Conditions for local synthetic foundation work. |
| [ADR-0002](../decisions/ADR-0002.md) | Under Review pending concrete roles, membership/session behavior and tenant evidence design. |
| [ADR-0003](../decisions/ADR-0003.md) | Proposed. Measure DB queue and broker alternatives against durable intake and recovery requirements. |

The standards baseline uses RFCs 9989, 9990 and 9991 plus a separate legacy RFC 7489 aggregate compatibility requirement. [Standards register](../standards/STANDARDS_REGISTER.md)

## 6. Identified risks

Cross-tenant disclosure has the highest initial rating. Other significant risks include untrusted reports, spoofed provenance, single-host recovery, sensitive backups, dependency supply chain and unauthorized network exposure or DNS changes. Each has an owner, mitigation and verification gate. [Threat model](../security/THREAT_MODEL.md) · [Risk register](../security/RISK_REGISTER.md)

## 7. Open questions

Which hardware and tenant workload represent the first deployment? What are acceptable downtime and data loss? Which retention windows and storage classes can the project support? Does the first pilot require network exposure? Which repository protections and developer permissions are available? [Decision requests](DECISION_REQUESTS.md)

## 8. Developer responsibilities

Developer 1 owns core backend, identity/data boundaries and deployment. Developer 2 owns frontend, client integration, accessibility and core integration evidence. Developer 1 publishes OpenAPI and runtime contracts, and Developer 2 reviews and consumes them. Developer 1 owns shared workflow files and Developer 2 supplies frontend CI commands. [Ownership and Git rules](OWNERSHIP.md)

## 9. Developer 1 work packages

WP-001 runtime and CI foundation is Ready for Development. WP-003 identity and tenant boundary, WP-004 domain inventory and WP-006 audit and recovery are dependency-gated. [Developer 1 packages](DEVELOPER_1.md)

## 10. Developer 2 work packages

WP-002 frontend and CI foundation is Ready for Development. WP-005 administration interface and WP-007 core integration and handoff are dependency-gated. [Developer 2 packages](DEVELOPER_2.md)

## 11. Dependencies and blockers

Run WP-001 and WP-002 concurrently. Approve ADR-0002 before WP-003. After identity review, freeze OpenAPI and fake DNS fixtures so WP-005 can proceed while D1 builds WP-004 and prepares WP-006. End the Phase 1 slice with integrated browser, database and recovery evidence in WP-007. [Dependencies](DEPENDENCIES.md) · [Blockers](BLOCKERS.md)

## 12. Decisions requiring human approval

Confirm real-data handling and retention, intended production exposure, enterprise operating expectations and repository/redistribution arrangements. Human decisions also apply to security exceptions, significant residual risks, license changes, mandatory paid dependencies, sensitive disclosures or irreversible actions if proposed. The currently ready packages can proceed with synthetic data under ADR-0001. [Approval register](DECISION_REQUESTS.md)

## 13. Updated roadmap

Phase 0 establishes reproducible runtime and CI. Phase 1 proves standalone administration, domain ownership and isolation. Phase 2 delivers the manual/API aggregate MVP and then extends collector coverage. Subsequent phases cover authentication and DNS, sender intelligence, security operations, transport, reputation, optional AI and managed DNS, and enterprise readiness. [Roadmap](../product/ROADMAP.md)

## 14. Next development milestone

Accept WP-001 and WP-002 when the Linux Compose smoke, frontend build and CI checks are reproducible. Freeze the shared workflow and runtime contracts, then use the review evidence to decide ADR-0002 and unlock the Phase 1 tenant administration slice. [Handover](HANDOVER.md)
