# AEGIS — Product Vision & Project Charter

Delivery reference · [DEC-080 verification and integration](DELIVERY.md). Verification timing does not change product scope, requirement IDs or acceptance thresholds.

| Field | Value |
|---|---|
| Project | AEGIS — Email & DNS Security Platform |
| Document | Product vision and project charter |
| Version | 1.0 |
| Status | Requirements baseline; implementation pending |
| Licence | AGPL-3.0-only ([DEC-026](DECISION_LOG.md#dec-026--select-agpl-30-only)) |
| Ownership | One Product Owner (PO), up to five Developers (DEV) in parallel streams (DEC-087) |
| Distribution | Open source, self-hosted, Docker Compose |

## 1. Vision

AEGIS provides enterprise-grade email and DNS security capabilities with homelab-grade deployment simplicity. It gives organisations continuous visibility into their domains, email authentication, DNS configurations, external exposures and domain-related threats through a unified, self-hosted platform.

AEGIS empowers administrators and security teams to understand their infrastructure, identify weaknesses, investigate suspicious activity and make informed configuration changes without placing the core platform in the production mail flow or DNS resolution path.

**Our guiding principle:** Comprehensive security through modular functionality, not unnecessarily complex infrastructure.

## 2. Mission and product promise

- **Visibility:** Consolidate email and DNS security observations into one actionable inventory.
- **Actionability:** Translate technical evidence into prioritised findings and validated remediation guidance.
- **Simplicity:** Make installation, configuration, updates, backups and recovery accessible to a single administrator.
- **Trust:** Produce transparent, reproducible assessments with explicit evidence, uncertainty and coverage.
- **Sovereignty:** Keep security data under the operator's control; avoid mandatory commercial services or cloud dependencies.
- **Safety:** Monitor and advise without automatically modifying production infrastructure.

## 3. Target audience

| Audience | Value proposition |
|---|---|
| Homelabs and private users | Understand and improve the security of a small number of domains. |
| Small and medium businesses | Centralise domain monitoring, authentication analytics and configuration assistance. |
| Enterprises | Correlate findings across domains, integrate infrastructure and support security operations. |
| Public sector and critical infrastructure | Maintain local data control, auditability, restricted-network deployment and compliance evidence. |

The default installation is a single organisation with multiple domains and domain groups. The target scale is up to 1,000 managed domains, subject to validation against representative DNS, discovery and report-ingestion workloads. Full MSP multi-tenancy is outside scope.

## 4. Product scope

### 4.1 Functional capabilities

| Epic | Capability | Intended outcomes |
|---|---|---|
| EPIC-01 | Domains & assets | Guided onboarding, CSV/JSON imports, discovery, classifications, tags, groups, owners, criticality, internal/public DNS views, relationships and searchable inventory. |
| EPIC-02 | Email security | DMARC RUA/RUF, SPF, DKIM, MTA-STS, TLS-RPT, DANE, BIMI, header analysis, SMTP/TLS checks, reputation, spoofing observations, sender identification and optional synthetic deliverability tests. |
| EPIC-03 | DNS security | Record inventory, historical snapshots, change detection, resolver comparison, authoritative queries, split-horizon analysis, DNSSEC, delegation/glue, propagation, wildcards and dependency mapping. |
| EPIC-04 | External attack surface | Passive subdomain and Certificate Transparency discovery, explicitly authorised active discovery, endpoint checks, certificate/domain expiration and potential dangling-record or takeover risks. |
| EPIC-05 | Threat intelligence | IP/domain reputation, RDAP/WHOIS, ASN and geographical enrichment, typosquatting, IDN homographs, malicious-domain feeds, custom feeds, IOC lifecycle and investigation. |
| EPIC-06 | Configuration assistant | Record/policy generation, SPF lookup and dependency analysis, cautious flattening recommendations, DMARC readiness and simulation, staged rollout tracking, configuration previews and manual export. |
| EPIC-07 | Findings & operations | Deduplication, evidence, severity, ownership, comments, SLAs, due dates, risk acceptance, false-positive suppression, recurrence, verified resolution and cross-domain correlation. |
| EPIC-08 | Analytics & reporting | Domain/group/organisation scores, coverage, freshness, dashboards, trends, role-specific views, scheduled PDF reports, CSV/JSON exports and management summaries. |
| EPIC-09 | Compliance & evidence | Versioned BSI IT-Grundschutz, ISO 27001 and NIS2 evidence mappings, custom frameworks, manual/automatic evidence, exceptions and audit exports. |
| EPIC-10 | Integrations | Email infrastructure, DNS providers, report collectors, identity providers and optional intelligence sources through standard connector contracts. |
| EPIC-11 | Notifications | In-app, email, Microsoft Teams, Syslog, severity/group routing, deduplication, maintenance windows and daily/weekly digests. |
| EPIC-12 | Administration | Setup wizard, RBAC, MFA, SSO, encrypted secrets, audit, backup/restore, updates, diagnostics, metrics, network configuration and retention. |

### 4.2 Explicit exclusions

AEGIS is not a secure email gateway, spam or malware filter, email quarantine, recursive or authoritative DNS server, protective DNS filter, general-purpose vulnerability scanner, automated remediation platform or multi-tenant MSP product. AI functionality is not part of the current scope. Arbitrary user-supplied executable checks are not supported.

AEGIS does not exploit takeover conditions, claim third-party resources or automatically apply DNS or email configuration changes. Optional MTA-STS static policy hosting is the narrow exception to the core platform's production independence: administrator-approved publication is permitted, and hosting reliability must be treated as operationally relevant.

## 5. Product principles and behavioural requirements

### 5.1 Secure and simple by default

A documented bootstrap process followed by `docker compose up -d` and a browser-based setup wizard should establish a usable instance. No default administrator password, unauthenticated enrolment race, mandatory paid API, unrestricted Docker socket access or unnecessary externally published database/broker ports are acceptable.

Routine administration should take place through the web UI or versioned API. Host-side updates remain administrator-initiated. Advanced deployment options must not complicate the standard installation.

### 5.2 Unified asset inventory and monitoring policies

Assets must have stable identifiers, provenance, ownership and explicit monitoring scope. Domain classifications include sending, receiving-only, non-mail/parked, web application, internal infrastructure, defensive registrations and third-party/external domains; multiple applicable classifications are supported. Automatically suggested classifications require confirmation.

Onboarding includes initial discovery, assessment, policy selection, responsibility assignment, a proposed baseline and review before continuous monitoring begins. Observed state is not automatically approved as desired state.

Policies inherit from platform defaults through organisation and domain group to domain overrides. The proposed initial approach is one primary policy group per domain to avoid ambiguity. Global security restrictions cannot be weakened by domain overrides. Policies and baselines are versioned, support custom thresholds and applicable checks, and permit scheduled and on-demand assessment.

### 5.3 Evidence-driven assessment

All modules use a shared, versioned assessment contract and findings engine. Results distinguish PASS, FAIL, WARNING, INFO, UNKNOWN, ERROR, NOT_APPLICABLE and SKIPPED. Execution failures must not be interpreted as security misconfigurations or successful remediation.

Findings persist across repeated observations, use stable deduplication fingerprints, retain supporting evidence and support New, Acknowledged, In Progress, Resolved, Risk Accepted, False Positive and Reopened states. Risk acceptance is auditable and expires when configured. Recurring resolved issues reopen; unresolved errors do not silently close findings.

Declarative JSON/YAML checks, custom DNS validation and bounded regular expressions are supported. Executable custom code through the administrative interface is excluded.

### 5.4 Transparent scoring

Security scores range from 0 to 100 and are available by category, domain, group and organisation. They are deterministic, versioned and explainable. Proposed initial category weights are email authentication 30%, DNS security 25%, transport security 15%, external attack surface 15%, threat intelligence 10% and configuration hygiene 5%.

Administrators can configure weights and domain criticality. Non-applicable checks are excluded; unknown or stale results cannot inflate posture. Coverage, freshness and confidence are displayed independently. Critical findings constrain scores according to an approved scoring policy. Accepted risks remain visible in technical posture; residual risk is assessed separately. Exact formulas, thresholds and score caps require PO approval before release.

### 5.5 Honest security claims

Public DNS observations do not constitute a complete zone inventory. Unknown DKIM selectors cannot always be discovered. DMARC reports do not prove inbox delivery, and historical policy simulations cannot guarantee future mail delivery. Sender identification is not sender authorisation. Potential takeover findings are not confirmed exploits. DNS change observations alone cannot prove unauthorised activity. Compliance mappings support evidence collection, not certification or legal compliance guarantees.

## 6. Integration strategy

| Area | Confirmed scope |
|---|---|
| Report ingestion | IMAP over TLS, Microsoft Graph OAuth, manual/bulk uploads, REST submission, multiple mailboxes and compressed attachments. |
| Email infrastructure | Microsoft 365 / Exchange Online and on-premises Exchange using supported interfaces and least-privilege permissions. |
| DNS | Cloudflare, Microsoft DNS, BIND zone imports, PowerDNS, Azure DNS, AWS Route 53, Google Cloud DNS, generic REST and authorised AXFR/IXFR. |
| Identity | Local accounts, TOTP, OIDC, Entra ID, LDAP/AD and SAML 2.0. |
| Intelligence | Optional reputation/blocklist providers, RDAP/WHOIS, enrichment and custom feeds. |
| Notifications | In-app, email, Teams and Syslog; versioned REST API for external consumption. |

Connectors share configuration validation, connection/authentication tests, capability discovery, asset discovery, configuration collection, normalisation and health reporting. Read-only permissions are the default for infrastructure integrations; RFC 2136 dynamic updates are not included. Graph alone may not expose all Exchange administration data. Provider compatibility, permissions, data licensing and rate limits must be validated before implementation.

## 7. Technical architecture baseline

The selected engineering baseline is a modular monolith with independently scalable asynchronous workers, one unified asset inventory, shared assessment/findings/scoring engines and a documented API. It is subject to technical validation and ADR approval, not a claim of an implemented or benchmarked system.

| Layer | Selected baseline |
|---|---|
| Backend | Python, Django, Django REST Framework |
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui |
| Persistence | PostgreSQL, protected persistent file storage |
| Background jobs | PostgreSQL-based job runner and scheduler, no broker (DEC-090) |
| Reverse proxy | Caddy, replaceable by an existing reverse proxy |
| Protocol processing | dnspython, cryptography, HTTPX, hardened XML parsing |
| Reporting | WeasyPrint, deterministic reporting |
| API | Versioned REST API, OpenAPI |
| Internationalisation | English first, Django gettext and react-i18next |
| Testing | pytest, Vitest, Playwright |
| Observability | Structured logs, health/readiness endpoints, Prometheus-compatible metrics |
| Distribution | Docker Compose, GitHub Actions, GHCR, signed releases and SBOMs |
| Documentation | Markdown and MkDocs |

The default stack contains `aegis-proxy`, `aegis-app`, `aegis-worker`, `aegis-scheduler`, `aegis-db` and `aegis-broker`. Application, worker and scheduler share one versioned application image. The compiled frontend does not require a separate production Node.js service. Migrations execute through a controlled single-instance step. An optional `aegis-mta-sts` static policy host can be deployed separately in a DMZ/public environment with no core database access and no inbound access to the core management plane.

The platform is single-host by default, with future HA readiness rather than mandatory clustering. External proxy, restricted-network and extended-worker deployment profiles are supported. AMD64, ARM64, IPv4 and IPv6 are target platforms. Introduce additional infrastructure only when measured requirements justify it.

## 8. Security, privacy and operational safeguards

- Local MFA and emergency local administrator access independent of external identity providers.
- Granular backend-enforced RBAC, domain-group scopes, custom roles and scoped service accounts. Default roles: platform administrator, security administrator, security analyst, domain manager, compliance auditor, executive viewer and integration administrator.
- Configurable approvals for sensitive actions; no self-approval where separation of duties is enabled. Single-administrator installations remain usable.
- Authenticated encryption for credentials and sensitive report data; master keys outside the database with documented rotation and recovery.
- Untrusted input handling: hardened XML, safe archive extraction, bounded payloads, idempotent ingestion, isolation of failed payloads and no automatic mailbox deletion.
- Central scope and outbound enforcement for active assessments, including DNS rebinding/SSRF protection, explicit authorised destinations, rate limits, assessment windows and a global kill switch. Passive discovery cannot expand active scope.
- Audit events, secret redaction, hardened containers, dependency pinning, vulnerability scanning, SBOMs and signed releases.
- Encrypted, consistent full-instance backups including necessary configuration, persistent files and protected key material or recoverable key references. Local, mounted and S3-compatible destinations; scheduled integrity checks and tested restoration.
- Administrator-initiated host-side updates with compatibility checks, pre-update backup, signature verification, migration checks and recovery documentation. No unrestricted Docker socket in the application.
- Restricted-network support with configurable DNS resolvers, HTTP proxies, trusted CAs and offline installation/update packages. Internet-dependent capabilities explicitly show unavailable or stale data when disconnected.

RUF processing is opt-in. Proposed retention defaults: original RUA 30 days, original RUF 7 days, normalised RUF 30 days, normalised RUA/TLS-RPT/DNS history 365 days, individual checks and intelligence 90 days, aggregates/findings/score history 3 years, audit 365 days, logs/jobs 30 days, failed payloads 7 days. All are configurable; exports, attachments and backups must follow documented lifecycle policies. These are engineering defaults, not legal retention requirements.

## 9. User experience

The UI is a consistent security operations workspace with light/dark/system themes, English-first internationalisation, accessible core workflows and progressive disclosure. Main navigation: Overview; Domains & Assets; Email Security; DNS Security; External Attack Surface; Threat Intelligence; Findings; Configuration Assistant; Reports & Compliance; Integrations; Notifications; Administration; System Health.

Global search, saved views, cross-module asset links, dependency graphs, activity timelines and exports support investigations. Dashboards distinguish security issues from operational failures and expose evidence, freshness and coverage alongside scores.

## 10. Prioritised roadmap

Development is incremental. Up to five Developers work in parallel streams, while integration and acceptance follow package dependencies (DEC-087). The PO may reprioritise individual work packages but must preserve confirmed scope or record an approved change. Security, tests, documentation and recovery are continuous responsibilities, not final-stage activities.

| Milestone | Priority and deliverable | Release gate |
|---|---|---|
| v0.1 | P0 — Foundation: repository, ADRs, Docker, backend/frontend, database, API, local authentication/TOTP, RBAC, setup, audit, secrets, jobs, health, basic backup/restore and CI. | Fresh install, secure enrolment, authentication, backup and restoration demonstrably work. |
| v0.2 | P0 — Balanced MVP: domain onboarding, DNS inventory/history/change detection, scheduled checks, SPF/DKIM/DMARC, RUA ingestion, manual import/IMAP, analytics, findings, initial scoring, dashboards and retention. Graph, email notifications, search and exports are prioritised additions. | End-to-end monitoring and report analysis work with deduplication, scope protection and actionable findings. |
| v0.3 | P1 — Advanced email: sender approval, DMARC readiness/simulation, SPF/DKIM assistants, RUF, TLS-RPT, MTA-STS, DANE, BIMI, headers, SMTP and optional synthetic tests. | Protocol fixtures, safe ingestion and non-destructive recommendations validated. |
| v0.4 | P1 — DNS & exposure: DNSSEC, multi-resolver/split horizon, delegation, discovery, certificates, dangling records and takeover risk indicators. | Discovery is scope-limited and findings accurately express evidence and uncertainty. |
| v0.5 | P1 — Intelligence & operations: feeds, enrichment, lookalikes, correlation, approvals, SLAs, baselines, custom checks and advanced scoring. | Intelligence provenance, finding lifecycle and policy controls validated. |
| v0.6 | P1 — Enterprise integrations: Microsoft 365/Exchange, DNS providers, OIDC/Entra, LDAP, SAML, Teams, Syslog and advanced scoped permissions. | Supported connector versions, least-privilege permissions and isolation tested. |
| v0.7 | P1 — Reporting & operations: PDF, compliance mappings, evidence exports, dashboard customisation, external backups, offline packages and extended diagnostics. | Accurate reports, recoverability and operational documentation verified. |
| v0.8 | P0 — Hardening & scale: representative workloads, 1,000-domain benchmark, ingestion optimisation, security/fuzz tests, upgrade/recovery exercises, release signing. | Approved security and performance thresholds met with documented test evidence. |
| v1.0 | Stable release: confirmed capabilities complete or explicitly deferred through PO-approved scope changes. | All release-blocking issues resolved; signed artifacts, SBOM, documentation and acceptance recorded. |

P0 means foundational/release-blocking; P1 means planned high-priority capability; P2 may be used for lower-priority enhancements within a milestone. The detailed backlog should be maintained separately. Enterprise authentication may be pulled forward for pilots, but scoped access must be implemented before scoped users access production data.

## 11. Success criteria and release evidence

| Criterion | Target |
|---|---|
| Fresh installation | Under 10 minutes with documented prerequisites and images available. |
| Domain registration | Under 2 minutes excluding asynchronous assessments and external configuration. |
| Small deployment | Target 2–4 GB RAM; validate on representative hardware. |
| Scale | 1,000 managed domains under an explicitly defined workload. |
| Dashboard | Target p95 below 2 seconds under a defined normal workload. |
| Correctness | Duplicate report imports do not inflate counts; identical versioned inputs produce reproducible assessments. |
| Reliability | Operational errors do not produce false security failures or resolve findings; interrupted jobs are recoverable. |
| Recovery | Successful restore on a fresh instance; proposed default RPO 24 hours and RTO 2 hours for a standard installation. |
| Security | Scope enforcement, authorisation, parser safety, secrets protection and audit validated; no unresolved release-blocking findings. |
| Production independence | Core AEGIS failure does not interrupt production mail flow or DNS resolution. |
| Maintainability | Routine management through UI/API; documented upgrades, diagnostics and recovery. |
| Independence | Zero mandatory paid services; clear limitations when offline. |

These are proposed measurable acceptance targets, not verified performance or product guarantees. Define test workloads, hardware and pass/fail thresholds before making public claims. Benchmark ingestion early rather than waiting until v0.8.

## 12. Project governance: one PO, up to five DEV

### Product Owner (PO)

The PO owns product direction, requirements, prioritisation, acceptance criteria, risk register, decision log, scope changes and release approval. The PO critically reviews architectural proposals, security-sensitive changes, evidence of testing and operational implications. The PO must challenge unsupported completion claims, identify dependencies and keep parallel work packages independently reviewable.

The PO does not act as a second implementation developer. Review, analysis, documentation and acceptance are its primary responsibilities. For decisions requiring expertise or independence beyond its capability, it records the limitation and escalates to the human project owner or requests an external review.

### Developer (DEV)

Within its assigned stream, each Developer owns all implementation disciplines: architecture proposals, backend, frontend, database, APIs, security modules, integrations, Docker, CI/CD, tests, observability, documentation, backup/recovery and release tooling. The Developer works from the approved backlog, implements complete vertical slices, records decisions and risks, and supplies reproducible evidence for acceptance.

The Developer must not declare its own work accepted, bypass release gates, silently expand scope or claim tests that were not executed. Technical trade-offs, blockers and deviations must be communicated to the PO before proceeding when they affect approved contracts or security assumptions.

| Activity | PO | DEV |
|---|---|---|
| Vision, requirements, backlog | Owns and approves | Consults and estimates |
| Architecture / ADRs | Reviews and approves | Proposes and implements |
| Implementation and testing | Oversees | Owns |
| Security-sensitive changes | Reviews evidence, approves or escalates | Implements, tests and documents |
| Documentation | Owns product/governance documents | Owns technical/operational documents |
| Release | Accepts or rejects | Builds, validates and supplies evidence |

Developers work on separate streams and do not approve each other's work. PO review plus automated tests cover routine changes; they are not equivalent to independent expert code review. High-risk changes (authentication, scope enforcement, cryptography, report parsing, migrations and backup/recovery) require explicit PO review and, where appropriate, independent human/expert review before release.

### Coordination protocol

GitHub issues, pull requests and version-controlled project files are the persistent source of coordination. Neither agent may assume access to the other's conversation history. Each work package records its owner, requirement references, dependencies, acceptance criteria, implementation status, test evidence, review decision and remaining risks.

Workflow: PO defines and prioritises work → DEV proposes technical approach → PO approves critical decisions → DEV implements and tests → PO reviews evidence and accepts/rejects → backlog and documentation are updated. The human project owner retains final authority over material scope, risk and licensing changes.

## 13. Definition of Done

A work package is complete only when applicable acceptance criteria pass; implementation conforms to approved ADRs; unit/integration/end-to-end/security tests are executed and recorded as appropriate; validation, error handling, permissions, secret protection and audit are implemented; migrations and API changes are tested; technical and user documentation are updated; accessibility and internationalisation are considered; dependencies and licences are reviewed; no release-blocking issue remains; and the PO records acceptance. Non-applicable criteria and unavailable independent review must be explicitly documented.

## 14. Repository governance documents

Recommended repository placement for this document: `project/VISION.md`. Keep it concise enough to govern the project, and place implementation detail in supporting documents rather than duplicating it.

| File | Purpose / owner |
|---|---|
| `README.md` | Public overview and quick start — DEV, reviewed by PO |
| `AGENTS.md` | Shared agent rules and coordination — PO |
| `project/VISION.md` | Product vision and scope baseline — PO |
| `project/REQUIREMENTS.md` | Detailed traceable requirements — PO |
| `project/ROADMAP.md`, `project/BACKLOG.md` | Milestones and work packages — PO |
| `project/ACCEPTANCE_CRITERIA.md`, `project/DEFINITION_OF_DONE.md` | Release gates — PO |
| `project/DECISION_LOG.md`, `project/RISK_REGISTER.md` | Decisions and risks — PO with DEV input |
| `project/AGENT_COORDINATION.md` | Handoffs, workflow and review process — PO |
| `project/status/PRODUCT_OWNER.md`, `project/status/DEVELOPER.md` | Persistent agent status — respective agent |
| `docs/architecture/`, `docs/adr/` | Architecture, data model, threat model and ADRs — DEV, PO approval |
| `docs/installation/`, `docs/administration/`, `docs/security/` | Deployment, operations and hardening — DEV |
| `SECURITY.md`, `CONTRIBUTING.md`, `LICENSE`, `CHANGELOG.md` | Security reporting, contributions, licensing and release history — DEV, PO review |

## 15. Remaining engineering decisions

Requirements discovery is complete. Before implementing affected components, the DEV must propose and the PO must approve supported dependency versions and licence compatibility; detailed schema and constraints; background job runner design (DEC-090); authentication/session design; encryption key lifecycle; policy precedence; check and finding identity; scoring weights/caps/coverage; representative benchmark workloads; provider transport and permission models; intelligence and compliance content redistribution rights; backup consistency; MTA-STS publication protocol; and release signing trust model.

The proposed stack, sizing, retention defaults, recovery objectives and roadmap sequencing remain engineering baselines to validate. No implementation, deployment or benchmark is implied by this document. The PO must maintain a risk register covering scope growth, single-developer capacity, storage growth, inaccurate findings, untrusted ingestion, SSRF, credential exposure, access-control leakage, provider restrictions, privacy, misleading scores/compliance, MTA-STS availability, recovery, supply chain and offline limitations.

## 16. Vision change policy

This document is the authoritative product direction, not a substitute for detailed acceptance criteria or protocol specifications. Changes to scope, licence, deployment model, production dependencies, security guarantees or fundamental architecture require an explicit decision record and PO approval, with escalation to the human project owner for material changes. Implementation details may evolve through reviewed ADRs without undermining the product promise.

**AEGIS succeeds when a single administrator can deploy, operate, understand and recover a comprehensive email and DNS security platform without sacrificing security, transparency or control of their data.**
