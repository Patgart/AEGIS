# AEGIS — Software Requirements Specification

Delivery reference · [DEC-080 verification and integration](DELIVERY.md). Verification timing does not change product scope, requirement IDs or acceptance thresholds.

| Field | Value |
|---|---|
| Version | 1.0 |
| Status | Requirements baseline; implementation and verification pending |
| Owner | Product Owner (PO) |
| Implementation | Developer (DEV) |
| Location | `project/REQUIREMENTS.md` |
| Governing documents | [VISION.md](VISION.md), [AGENTS.md](../AGENTS.md) |
| Licence | AGPL-3.0; proposed SPDX identifier `AGPL-3.0-only` |

## 1. Purpose and conventions

This specification consolidates the three product discovery interviews into traceable product requirements. It defines what AEGIS must do, not its final implementation. The vision governs scope; AGENTS.md governs collaboration. The PO maintains this document, and the DEV implements approved work packages. Conflicts and material changes require a recorded decision; material scope, risk and licence changes are escalated to the human owner.

Each requirement has a stable ID, target milestone and verification criterion. IDs must not be reused; split or superseded requirements retain traceability. All listed functional capabilities are required for the planned stable release unless explicitly deferred by approved scope change. Optional capabilities are optional **to enable**, not necessarily optional to implement. Milestones indicate initial delivery, not permission to delay cross-cutting security controls. P0 = release-blocking foundation or security gate; P1 = planned capability; P2 = lower sequencing priority. Targets and engineering defaults marked proposed require PO approval and validation. No requirement is marked implemented or accepted here.

Verification methods: T = automated or reproducible test; I = inspection/review; D = end-to-end demonstration; B = benchmark. Detailed test cases belong in `ACCEPTANCE_CRITERIA.md`; work packages in `BACKLOG.md` reference these IDs. Acceptance requires a specific revision and recorded evidence, not a DEV assertion.

## 2. Scope and actors

AEGIS is a single-organisation, multi-domain, self-hosted email and DNS security posture platform for homelabs, SMBs, enterprise, public sector and critical infrastructure. It monitors, assesses, correlates and advises. It does not sit inline in production traffic. No SMTP gateway, email quarantine, malware/spam filtering, recursive or authoritative DNS service, protective DNS filtering, general vulnerability scanning, automatic remediation, MSP tenancy, AI functionality or arbitrary executable custom checks is included. Optional static MTA-STS hosting is the narrow exception to operational independence; publication must be explicitly initiated and approved under applicable policy.

Actors: platform administrator, security administrator, security analyst, domain manager, compliance auditor, executive viewer, integration administrator and scoped service account. Custom roles are supported. PO and DEV are project roles, not application roles.

## 3. Functional requirements

### EPIC-01 — Domain and asset management

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| AST-001 | Register domains manually with normalised names and stable identifiers. | v0.2 | T: duplicate and IDN fixtures resolve correctly. |
| AST-002 | Import domains via CSV and JSON with per-row validation and error reporting. | v0.2 | T: mixed valid/invalid batch. |
| AST-003 | Provide guided onboarding with initial discovery, assessment preview and explicit monitoring activation. | v0.2 | D: new domain from registration to activation. |
| AST-004 | Discover domains through configured integrations. | v0.6 | T: connector fixture imports without duplication. |
| AST-005 | Discover subdomains and related assets without automatically expanding active scope. | v0.4 | T: discovered external asset remains unauthorised. |
| AST-006 | Support domain groups, tags and group membership. | v0.2 | T: filtering and assignment persist. |
| AST-007 | Assign domain-specific responsible persons. | v0.2 | T: owner assignment and audit. |
| AST-008 | Support domain criticality and multiple classifications: sending, receiving-only, non-mail/parked, web, internal, defensive and external. | v0.2 | T: applicability follows confirmed classifications. |
| AST-009 | Suggest classifications with manual confirmation. | v0.2 | D: suggestions do not silently become approved. |
| AST-010 | Support internal and public namespaces with separate DNS perspectives. | v0.4 | T: identical name with distinct observations. |
| AST-011 | Assign monitoring policies and individual overrides. | v0.2 | T: effective policy is resolved and displayed. |
| AST-012 | Maintain typed asset relationships and provenance. | v0.4 | T: shared IP linked to multiple domains. |
| AST-013 | Present asset timelines and historical observations. | v0.5 | D: navigate from observation to history. |
| AST-014 | Distinguish managed, discovered, external, archived and excluded assets; separate ownership from scan authorisation. | v0.2 | T: state transitions cannot grant scan permission. |
| AST-015 | Search and filter inventory and export authorised results. | v0.2 | T: scope enforced in search and export. |
| AST-016 | Preview proposed baselines, remediation priorities and integration suggestions during onboarding; require approval before observed state becomes desired state. | v0.2 | D: review and activate with explicit baseline approval. |

### EPIC-02 — Email security

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| EML-001 | Validate DMARC record presence, syntax, applicability and policy. | v0.2 | T: valid, invalid, missing and unavailable DNS fixtures. |
| EML-002 | Validate SPF syntax, mechanisms, dependencies and applicable DNS lookup limits. | v0.2 | T: nested, invalid and excessive lookup fixtures. |
| EML-003 | Validate known DKIM selectors and public key properties; support manual registration. | v0.2 | T: known, revoked, missing and weak key fixtures. |
| EML-004 | Collect and parse DMARC aggregate (RUA) reports from supported sources. | v0.2 | T: valid and malformed XML fixtures. |
| EML-005 | Aggregate DMARC message counts, SPF/DKIM authentication and alignment by time, domain and sender. | v0.2 | T: expected counts and alignment from fixtures. |
| EML-006 | Allow drill-down to individual aggregate records and original evidence where retained. | v0.2 | D: aggregate to record with access controls. |
| EML-007 | Deduplicate reports across sources, detect conflicting duplicates and avoid double counting. | v0.2 | T: repeated and conflicting imports. |
| EML-008 | Show source IP and known sender identification with provenance and confidence. | v0.2 | T: ambiguous sender stays uncertain. |
| EML-009 | Enrich senders with ASN, geographical and provider information where available. | v0.3 | T: enrichment fixture and unavailable-provider case. |
| EML-010 | Maintain approved, unknown, suspicious and unauthorised sender classifications; separate service identification from approval. | v0.3 | T: classification never implicitly authorises. |
| EML-011 | Support custom sender identities, classification rules and organisation/domain-specific approvals. | v0.3 | T: rule precedence and scoped approval. |
| EML-012 | Detect new senders, approved senders with authentication failures and previously approved senders not observed within a configured period. | v0.3 | T: historical report fixtures; absence is not proof of disuse. |
| EML-013 | Correlate sending infrastructure across domains. | v0.3 | T: shared sender investigation. |
| EML-014 | Analyse forwarding and indirect mailflow where evidence permits; explicitly flag uncertainty. | v0.3 | T: insufficient evidence remains unknown. |
| EML-015 | Show DMARC report coverage, data quality and authentication trends; avoid equating authentication with delivery. | v0.3 | I/T: incomplete-report fixtures and UI wording. |
| EML-016 | Support opt-in DMARC forensic (RUF) ingestion with restricted access and configurable retention. | v0.3 | T: disabled by default; authorised access and expiry. |
| EML-017 | Collect, parse and aggregate TLS-RPT reports and transport failures. | v0.3 | T: valid, malformed and duplicate JSON reports. |
| EML-018 | Monitor MTA-STS DNS records, HTTPS policy contents, certificate and policy accessibility. | v0.3 | T: policy syntax, unavailable host and mismatch fixtures. |
| EML-019 | Support optional isolated multi-domain MTA-STS hosting, manual export and authenticated administrator-initiated publishing. | v0.3 | D/T: publish approved version and verify external retrieval. |
| EML-020 | Preserve last deployed MTA-STS policy independently of core availability; support atomic publication and rollback. | v0.3 | T: core outage and failed deployment. |
| EML-021 | Validate SMTP DANE TLSA records in the context of DNSSEC and certificate associations. | v0.3 | T: secure, bogus and mismatched fixtures. |
| EML-022 | Validate BIMI records and relevant dependencies without promising client display. | v0.3 | T: valid and invalid fixture. |
| EML-023 | Analyse supplied email headers, distinguishing claimed headers from trusted evidence. | v0.3 | T: malformed and forged-header fixtures. |
| EML-024 | Monitor sending IP/domain reputation through optional blocklist providers. | v0.5 | T: listed, unlisted, rate-limited and unavailable responses. |
| EML-025 | Detect suspicious sending observations and potential spoofing with evidence and uncertainty. | v0.3 | T: unknown sender is not automatically malicious. |
| EML-026 | Discover MX endpoints and relevant sending infrastructure. | v0.2 | T: MX fixture and related assets. |
| EML-027 | Assess authorised SMTP endpoint availability, TLS configuration and certificates. | v0.3 | T: controlled endpoint tests. |
| EML-028 | Support optional synthetic email delivery tests with explicitly configured destinations and bounded volume; distinguish delivery from inbox placement. | v0.3 | D: consented test mailbox and failure handling. |
| EML-029 | Attempt DKIM selector discovery using known evidence; do not claim exhaustive discovery. | v0.3 | T: discovered selector and unknown-selector coverage. |

### EPIC-03 — DNS security

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| DNS-001 | Maintain DNS record inventory with source, query time, TTL, owner, type and perspective. | v0.2 | T: normalised record fixtures. |
| DNS-002 | Query standard and arbitrary supported record types, preserving unknown types safely. | v0.2 | T: standard and unknown RR type fixtures. |
| DNS-003 | Schedule DNS monitoring with configurable intervals. | v0.2 | T: scheduler runs due checks. |
| DNS-004 | Store historical snapshots and compare additions, removals and modifications. | v0.2 | T: order-independent RRset comparison. |
| DNS-005 | Query authorised authoritative nameservers directly. | v0.4 | T: delegation and timeout cases. |
| DNS-006 | Compare multiple configured resolvers and preserve separate perspectives. | v0.4 | T: differing answers remain distinct. |
| DNS-007 | Detect split-horizon differences without treating intended differences as automatic failures. | v0.4 | T: expected internal/public divergence. |
| DNS-008 | Support configured internal and external DNS resolvers and TCP fallback. | v0.4 | T: truncation and resolver configuration. |
| DNS-009 | Monitor propagation across selected resolvers with explicit observation limits. | v0.4 | T: staggered response fixture. |
| DNS-010 | Validate DNSSEC chain of trust and distinguish secure, insecure, bogus and indeterminate results. | v0.4 | T: signed test zones and failure fixtures. |
| DNS-011 | Assess delegation, glue and nameserver health. | v0.4 | T: inconsistent delegation fixture. |
| DNS-012 | Detect wildcard DNS responses and account for them in discovery. | v0.4 | T: wildcard and explicit-record fixture. |
| DNS-013 | Map DNS dependencies including MX, NS and CNAME relationships. | v0.4 | D: navigate dependency graph. |
| DNS-014 | Detect MX and NS infrastructure changes. | v0.2 | T: changed endpoint triggers relevant checks. |
| DNS-015 | Identify DNS misconfigurations and produce evidence-based findings. | v0.2 | T: missing versus timeout fixture. |
| DNS-016 | Distinguish provider/zone inventory from query-discovered records and show completeness limitations. | v0.2 | I/T: query-only inventory not labelled complete. |
| DNS-017 | Support expected DNS values, approved providers and dependencies through versioned baselines. | v0.5 | T: valid record violates expected baseline. |
| DNS-018 | Record planned DNS changes, approved windows and administrator-confirmed expected changes. | v0.5 | D: planned versus observed comparison. |
| DNS-019 | Generate findings for unexpected changes without claiming proof of unauthorised activity. | v0.5 | T: unplanned change with provenance. |
| DNS-020 | Trigger dependent reassessments on relevant record changes. | v0.2 | T: MX change schedules dependent checks. |

### EPIC-04 — External attack surface

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| EAS-001 | Discover subdomains passively and record discovery provenance. | v0.4 | T: passive source fixture. |
| EAS-002 | Collect Certificate Transparency observations and map associated names. | v0.4 | T: duplicate certificate and SAN fixture. |
| EAS-003 | Provide controlled active DNS enumeration only for separately authorised scope. | v0.4 | T: out-of-scope targets rejected. |
| EAS-004 | Assess authorised HTTP/HTTPS availability and TLS properties. | v0.4 | T: controlled endpoints, redirects and failures. |
| EAS-005 | Track certificate validity, expiry, issuer and hostname matching. | v0.4 | T: expired and mismatched certificates. |
| EAS-006 | Monitor domain registration expiry where available and mark missing data unknown. | v0.4 | T: RDAP expiry absent and present. |
| EAS-007 | Detect dangling DNS dependencies with evidence. | v0.4 | T: unresolved versus transient error. |
| EAS-008 | Detect potential cloud/SaaS takeover conditions using versioned fingerprints; never claim resources or exploit. | v0.4 | T: fingerprint and ambiguous response fixtures. |
| EAS-009 | Map endpoints, IPs, providers, certificates and domain relationships. | v0.4 | D: related asset navigation. |
| EAS-010 | Enforce per-domain scope, rate limits and assessment windows via common controls. | v0.4 | T: scope and rate tests. |

### EPIC-05 — Threat intelligence

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| TI-001 | Support optional DNS-based IP and domain reputation providers. | v0.5 | T: provider adapter fixtures. |
| TI-002 | Collect RDAP/WHOIS and ASN enrichment with provenance and availability indicators. | v0.5 | T: missing and rate-limited data. |
| TI-003 | Support approximate geographic IP enrichment without implying exact physical location. | v0.5 | I/T: display attribution and uncertainty. |
| TI-004 | Generate and detect lookalike domains including typosquatting and IDN homographs. | v0.5 | T: Unicode and permutation fixtures. |
| TI-005 | Use passive analysis for external lookalike domains by default. | v0.5 | T: no active connection to unauthorised external host. |
| TI-006 | Consume configurable phishing and malicious-domain feeds and custom intelligence feeds. | v0.5 | T: import, deduplicate and handle failed feed. |
| TI-007 | Maintain IOC inventory with expiration, revalidation, source reliability and confidence. | v0.5 | T: expiry and conflicting source fixtures. |
| TI-008 | Correlate indicators with managed assets and findings. | v0.5 | T: matching indicator linked with evidence. |
| TI-009 | Support analyst notes, investigation history, benign/false-positive classifications and custom allow/block lists. | v0.5 | D/T: classification audit and scope. |
| TI-010 | Export indicators as CSV/JSON and provide external reputation lookup links. | v0.5 | T: scoped exports and safe links. |
| TI-011 | Respect provider rate limits, usage and redistribution restrictions; no mandatory paid API. | v0.5 | I/T: provider licence and backoff review. |

### EPIC-06 — Configuration assistance

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| CFG-001 | Generate and validate SPF records, analyse lookup limits and visualise dependencies. | v0.3 | T: nested mechanism and budget fixtures. |
| CFG-002 | Recommend SPF flattening only with explicit stale-address, maintenance and provider-change warnings. | v0.3 | I/T: recommendation and warnings. |
| CFG-003 | Generate and validate DMARC records and policy changes. | v0.3 | T: proposed record validation. |
| CFG-004 | Assess DMARC rollout readiness using observed alignment failures, approved and unknown senders and coverage. | v0.3 | T: incomplete evidence prevents confident readiness claim. |
| CFG-005 | Simulate proposed DMARC policy effects on historical data, identify affected legitimate senders and state limitations. | v0.3 | T: deterministic historical scenario. |
| CFG-006 | Suggest staged rollout, track milestones and reassess after manually applied changes. | v0.3 | D: complete staged workflow. |
| CFG-007 | Provide DKIM selector and key assessment guidance. | v0.3 | D: invalid selector remediation. |
| CFG-008 | Generate MTA-STS policies and DNS records and support external web-server export. | v0.3 | T: valid policy generation. |
| CFG-009 | Generate TLS-RPT records and DANE TLSA records with dependency validation. | v0.3 | T: record fixtures. |
| CFG-010 | Provide BIMI validation and configuration guidance. | v0.3 | T: required dependencies missing. |
| CFG-011 | Provide DNSSEC remediation recommendations. | v0.4 | D: broken trust chain recommendation. |
| CFG-012 | Preview before/after configurations and export proposed changes for manual application. | v0.3 | T: export contains no automatic write action. |
| CFG-013 | Provide versioned baseline authoring and comparison tools. | v0.5 | D: proposed baseline review. |

### EPIC-07 — Findings and security operations

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| FND-001 | Maintain central findings inventory with Critical, High, Medium, Low and Informational severity. | v0.2 | T: findings from email and DNS share schema. |
| FND-002 | Generate findings using stable fingerprints and preserve first/last seen, occurrence count and evidence. | v0.2 | T: repeated failure updates one finding. |
| FND-003 | Support New, Acknowledged, In Progress, Resolved, Risk Accepted, False Positive and Reopened lifecycle states. | v0.2 | T: state transitions and audit. |
| FND-004 | Automatically resolve only after verified remediation and reopen recurring issues; errors never resolve findings. | v0.2 | T: fail/error/pass/fail sequence. |
| FND-005 | Provide actionable remediation instructions and references. | v0.2 | I: evidence-linked instructions. |
| FND-006 | Support finding ownership, comments, notes and evidence attachments. | v0.5 | T: assignment and authorised retrieval. |
| FND-007 | Support due dates, configurable severity SLAs and bulk operations. | v0.5 | T: deadline and scoped bulk changes. |
| FND-008 | Support expiring risk acceptance with configurable approval and documented rationale. | v0.5 | T: expiry and self-approval prevention when enabled. |
| FND-009 | Support false-positive suppression with retained evidence and auditable decisions. | v0.5 | T: suppression and revocation. |
| FND-010 | Support configurable severity overrides with audit and approval where required. | v0.5 | T: original severity preserved. |
| FND-011 | Correlate related findings across domains and modules without losing individual evidence. | v0.5 | T: shared dependency findings. |

### EPIC-08 — Analytics and reporting

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| ANA-001 | Provide organisation and domain dashboards with posture, findings, DMARC trends and coverage. | v0.2 | D: dashboard matches stored fixtures. |
| ANA-002 | Provide scores by category, domain, group and organisation with historical trends. | v0.2 | T: reproducible versioned scores. |
| ANA-003 | Show critical findings, assessment freshness, confidence and coverage separately from score. | v0.2 | T: stale/unknown data clearly displayed. |
| ANA-004 | Support domain criticality and configurable category weights; exclude non-applicable checks. | v0.5 | T: weighted fixtures. |
| ANA-005 | Apply approved critical finding score limits; retain accepted risks in technical posture and distinguish residual risk. | v0.5 | T: accepted critical finding remains visible. |
| ANA-006 | Show top sending sources, DNS changes, threat indicators, expiration timeline and integration/assessment failures. | v0.7 | D: relevant widgets drill down. |
| ANA-007 | Provide executive and technical dashboards, role-specific defaults and personal configurable widgets. | v0.7 | T: preferences persist and scope enforced. |
| ANA-008 | Generate deterministic management summaries and scheduled PDF reports. | v0.7 | T: PDF matches authorised fixture data. |
| ANA-009 | Export filtered data in CSV/JSON with scope enforcement and safe spreadsheet handling. | v0.2 | T: cross-scope and formula injection cases. |
| ANA-010 | Provide global search across domains, IP, ASN, certificates, senders, findings and checks; advanced filters and saved views. | v0.5 | T: scoped search and saved filter. |
| ANA-011 | Provide cross-module navigation, DNS dependency and email infrastructure graphs, and asset activity timelines. | v0.5 | D: investigation across modules. |

### EPIC-09 — Compliance and evidence

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| CMP-001 | Maintain versioned BSI IT-Grundschutz, ISO 27001 and NIS2 evidence mappings subject to redistribution rights. | v0.7 | I: mapping sources, versions and licence review. |
| CMP-002 | Support custom control frameworks and individual control status. | v0.7 | T: create and assess custom framework. |
| CMP-003 | Link automatic technical evidence and manual evidence attachments to controls. | v0.7 | T: provenance and authorised access. |
| CMP-004 | Support documented compliance exceptions and auditor-specific read-only access. | v0.7 | T: auditor cannot mutate or access out-of-scope evidence. |
| CMP-005 | Provide historical compliance posture reports and baseline comparison. | v0.7 | T: historical framework versions preserved. |
| CMP-006 | Export audit evidence packages with provenance, scope and redaction controls. | v0.7 | T: export contents and permission checks. |
| CMP-007 | State that mappings are evidence support, not certification or proof of legal compliance. | v0.7 | I: UI and reports wording. |

### EPIC-10 — Integrations

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| INT-001 | Provide common connector contract for validation, connection/authentication tests, capabilities, discovery, collection, normalisation and health. | v0.1 | T: adapter conformance suite. |
| INT-002 | Collect reports via IMAP over TLS from multiple configured mailboxes. | v0.2 | T: TLS verification and incremental collection. |
| INT-003 | Collect reports via Microsoft Graph OAuth 2.0 with scoped permissions. | v0.2 | T: token expiry and mailbox scope. |
| INT-004 | Support manual and bulk historical uploads and authenticated REST report submission. | v0.2 | T: upload limits and API authorisation. |
| INT-005 | Process compressed attachments safely and isolate malformed reports without blocking subsequent ingestion. | v0.2 | T: archive and parser abuse fixtures. |
| INT-006 | Preserve collection mailbox contents; no automatic deletion in initial scope. | v0.2 | T: read-only collector behaviour. |
| INT-007 | Integrate Microsoft 365 / Exchange Online for accepted domains and relevant configuration/authentication assessment using supported Graph and Exchange interfaces. | v0.6 | T/I: documented permission and live or controlled connector tests. |
| INT-008 | Integrate on-premises Exchange using supported PowerShell interfaces for accepted domains, connectors, certificates and TLS configuration. | v0.6 | T/I: supported transport and least privilege. |
| INT-009 | Integrate Cloudflare DNS using read-only API permissions. | v0.6 | T: zone inventory and permission scope. |
| INT-010 | Integrate Microsoft DNS Server for authorised inventory. | v0.6 | T: scoped zone collection. |
| INT-011 | Integrate BIND through zone-file import. | v0.6 | T: zone parser fixtures. |
| INT-012 | Integrate PowerDNS using read-only interfaces. | v0.6 | T: zone fixture. |
| INT-013 | Integrate Azure DNS using scoped read-only permissions. | v0.6 | T: zone fixture. |
| INT-014 | Integrate AWS Route 53 using scoped read-only permissions. | v0.6 | T: zone fixture. |
| INT-015 | Integrate Google Cloud DNS using scoped read-only permissions. | v0.6 | T: zone fixture. |
| INT-016 | Provide generic REST connector with constrained destinations, methods, schema and credential handling. | v0.6 | T: prohibited destination and write rejected. |
| INT-017 | Support explicitly authorised AXFR/IXFR zone transfer; exclude RFC 2136 dynamic updates. | v0.6 | T: allowed transfer and denied write. |
| INT-018 | Support timeouts, retries, rate limits, proxy/CA configuration where applicable, health status and documented permissions for connectors. | v0.2 | T: failure and backoff fixtures. |

### EPIC-11 — Notifications

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| NTF-001 | Provide in-app notification inbox and email notifications. | v0.2 | T: delivery and authorised inbox. |
| NTF-002 | Support Microsoft Teams and configurable Syslog delivery. | v0.6 | T: controlled destination and delivery status. |
| NTF-003 | Route notifications by severity and domain group. | v0.5 | T: routing rules and access scope. |
| NTF-004 | Deduplicate/correlate notifications and support maintenance windows without suppressing underlying evidence. | v0.5 | T: repeated finding and maintenance fixture. |
| NTF-005 | Provide daily/weekly digests and notification delivery history. | v0.5 | T: scheduled digest and failure reporting. |
| NTF-006 | Expose relevant notification and finding data through authenticated REST API; no generic outgoing webhooks required. | v0.5 | T: scoped API access. |

### EPIC-12 — Platform administration

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| ADM-001 | Provide secure first-start enrolment, automatic service initialisation and browser setup wizard. | v0.1 | T: clean install and enrolment race test. |
| ADM-002 | Support local accounts, TOTP MFA, password/session policies and emergency local administrator independent of SSO. | v0.1 | T: login, MFA, revocation and recovery. |
| ADM-003 | Support OIDC including Microsoft Entra ID, LDAP/AD and SAML 2.0. | v0.6 | T: provider flows and invalid assertions. |
| ADM-004 | Enforce granular RBAC, default roles, custom roles and domain-group scope in all UI/API/data paths. | v0.1 | T: negative permission matrix. |
| ADM-005 | Support scoped non-interactive API service accounts and token revocation. | v0.1 | T: scope and revoked token. |
| ADM-006 | Provide configurable approvals for risk acceptance, policy changes and sensitive operations; prevent self-approval when four-eyes enabled. | v0.5 | T: single-admin and dual-approval modes. |
| ADM-007 | Provide central web configuration and configurable category-specific retention. | v0.2 | T: settings persist; expiry jobs. |
| ADM-008 | Provide full, database and configuration backup; encrypt archives and restore to a fresh installation. | v0.1 | D/T: restore including credentials and files. |
| ADM-009 | Support local, mounted network and S3-compatible backup destinations, retention schedules and failure notifications. | v0.7 | T: each destination and rotation. |
| ADM-010 | Support scheduled restore integrity validation and backup/restore management through the UI. | v0.7 | D: isolated restore test and status. |
| ADM-011 | Provide stable release notifications, release notes, compatibility checks, pre-update backup and signed image verification. | v0.7 | T/I: invalid signature and failed preflight. |
| ADM-012 | Use documented host-side administrator-initiated update with controlled migrations and recovery; no unrestricted Docker socket. | v0.1 | D/T: supported upgrade and rollback. |
| ADM-013 | Expose system health, liveness/readiness, worker/job status, integration health and storage metrics. | v0.1 | T: component failure reporting. |
| ADM-014 | Provide sanitised diagnostic bundles and Prometheus-compatible metrics. | v0.1 | T: secret redaction and metric scrape. |
| ADM-015 | Support HTTP/HTTPS proxy, custom DNS resolvers and trusted CA certificates. | v0.1 | T: custom CA and proxy tests. |
| ADM-016 | Support integrated or existing reverse proxy, custom HTTPS certificates and optional ACME. | v0.1 | D: both deployment modes. |
| ADM-017 | Support IPv4/IPv6, AMD64/ARM64 and offline installation/update packages. | v0.7 | T: platform matrix and offline deployment. |
| ADM-018 | Support English-first internationalisation, light/dark/system appearance and consistent navigation. | v0.1 | T/I: translatable UI and preference persistence. |
| ADM-019 | Provide comprehensive audit events for administrative and security-sensitive actions. | v0.1 | T: actor, action, target, time and outcome recorded. |
| ADM-020 | Restrict administrative access by configured source IP and rate-limit login attempts. | v0.1 | T: trusted proxy and spoofed header cases. |
| ADM-021 | Provide encrypted integration credentials and protected sensitive report data. | v0.1 | T/I: storage, access and key recovery. |
| ADM-022 | Provide configurable outbound destination allowlists and restricted-network operation. | v0.1 | T: prohibited egress and unavailable provider behaviour. |

### Shared requirements — Shared platform engines and policies

| ID | Requirement (shall) | Milestone | Verification |
|---|---|---|---|
| CORE-001 | Use a common versioned assessment contract and result states PASS, FAIL, WARNING, INFO, UNKNOWN, ERROR, NOT_APPLICABLE and SKIPPED. | v0.2 | T: state handling and result schema. |
| CORE-002 | Support built-in and custom monitoring policies, organisation/group/domain inheritance, individual overrides, check enablement, intervals and severity. | v0.2 | T: policy precedence and effective policy. |
| CORE-003 | Prevent lower-level policies from weakening global security restrictions. | v0.2 | T: denied override. |
| CORE-004 | Support versioned declarative JSON/YAML checks, DNS validation, bounded regex, custom thresholds and import/export; no arbitrary executable code. | v0.5 | T: invalid schema, regex limit and execution rejection. |
| CORE-005 | Support built-in and custom baselines at organisation, group and domain scope; expected records, MX/NS, senders, DMARC, TLS, CAs and external dependencies. | v0.5 | T: versioned baseline fixture. |
| CORE-006 | Support on-demand and adaptive scheduled checks, jitter, retries, backoff, dependency triggers and rate limits. | v0.2 | T: scheduling and failure recovery. |
| CORE-007 | Track jobs durably and make processing idempotent and recoverable after worker/broker interruption. | v0.2 | T: crash/retry without duplicate results. |
| CORE-008 | Provide explicit active scope, global kill switch, per-domain enablement, separate active discovery approval, allowlisted internal ranges, assessment windows and audit. | v0.2 | T: deny unauthorised target and stop queued/running work within documented bounds. |
| CORE-009 | Block sensitive destinations by default, validate redirects and actual connection destinations, and prevent discovery from expanding authorisation. | v0.2 | T: SSRF/rebinding/redirect fixtures. |
| CORE-010 | Maintain evidence provenance, timestamps, DNS perspective, check version and confidence; distinguish historical observations from current state. | v0.2 | T: historical reproducibility. |
| CORE-011 | Preserve report processing integrity, bounded payloads, safe XML/JSON/archive parsing and quarantine of failed ingestion data. | v0.2 | T: malicious fixtures; no email quarantine feature. |
| CORE-012 | Provide public documented versioned REST API, pagination, filters, consistent errors and async job references. | v0.1 | T: OpenAPI contract and permission tests. |

## 4. Non-functional and cross-cutting requirements

All P0 security controls apply before the affected capability is exposed, even when comprehensive validation is scheduled later.

| ID | Requirement (shall) | Priority | Verification |
|---|---|---|---|
| NFR-001 | Deliver a documented Docker Compose deployment with minimal mandatory services, no default password and secure bootstrap. | P0 | D: fresh host installation. |
| NFR-002 | Keep routine administration in UI/API; host updates use a documented administrator procedure. | P0 | D: routine operational tasks. |
| NFR-003 | Target 2–4 GB RAM for small deployments under an approved workload. | P1 | B: resource profile. |
| NFR-004 | Validate 1,000 managed domains with representative DNS, report, discovery and retention workload. | P0 | B: sustained workload and backlog recovery. |
| NFR-005 | Core platform outage must not interrupt production email or DNS resolution; optional MTA-STS hosting is independent. | P0 | T: outage simulation. |
| NFR-006 | Maintain modular monolith architecture with independently scalable workers and documented interfaces. | P0 | I: ADR and dependency review. |
| NFR-007 | Provide backwards-compatible versioned API or documented migration/deprecation strategy. | P0 | T/I: contract comparison. |
| NFR-008 | Store/process data locally by default; document optional external disclosures and avoid mandatory commercial/cloud services. | P0 | I/T: network and configuration review. |
| NFR-009 | Support AMD64 and ARM64, IPv4 and IPv6 with tested release artifacts. | P1 | T: platform matrix. |
| NFR-010 | Enforce least privilege, non-root where supported, minimal capabilities, private backend ports, no privileged application container or unrestricted runtime socket. | P0 | I/T: container configuration. |
| NFR-011 | Audit security-relevant operations with attributable actor, target, time, outcome and restricted alteration/access. | P0 | T: audit and access tests. |
| NFR-012 | Restore a consistent database, files, configuration and protected encryption key material or references to a fresh installation. | P0 | T: complete restore drill. |
| NFR-013 | Test controlled single-instance migrations, upgrades and recovery from failed migrations. | P0 | T: supported upgrade path. |
| NFR-014 | Expose structured, redacted logs, metrics, readiness/liveness and job health. | P0 | T: component failure and redaction. |
| NFR-015 | Target WCAG 2.2 AA for core workflows (proposed engineering target). | P1 | I/T: accessibility audit. |
| NFR-016 | Externalise user-facing text for internationalisation; English initial language. | P0 | I/T: localisation checks. |
| NFR-017 | Maintain versioned assessment, connector, evidence and module contracts. | P0 | T: contract tests. |
| NFR-018 | Enforce retention, sensitive data access, redaction and deletion policies including exports and backups. | P0 | T: expiry and access tests. |
| NFR-019 | Start and support local functionality without mandatory internet access; show unavailable/stale internet-dependent data. | P0 | T: disconnected deployment. |
| NFR-020 | Produce deterministic, explainable assessments and scoring for identical versioned inputs. | P0 | T: replay fixtures. |
| SEC-001 | Protect integration credentials using authenticated encryption; master key outside DB, documented rotation/recovery. | P0 | T/I: key lifecycle. |
| SEC-002 | Encrypt sensitive report data and backups; apply access controls to raw reports and evidence. | P0 | T/I: storage and restore review. |
| SEC-003 | Prevent credential leakage through logs, API, browser storage, exports and diagnostic bundles. | P0 | T: seeded secret detection. |
| SEC-004 | Prevent XXE, unsafe YAML, archive bombs, path traversal and oversized/malformed payloads. | P0 | T: negative fixtures and fuzzing. |
| SEC-005 | Enforce egress/SSRF controls across collectors, connectors, assessments and report rendering; validate resolved IPv4/IPv6 destinations and redirects, deny sensitive targets unless specifically authorised. | P0 | T: rebinding, redirect, private and metadata destination cases. |
| SEC-006 | Prevent cross-domain permission leakage across list/detail/search/export/aggregate/job and evidence paths. | P0 | T: negative authorisation matrix. |
| SEC-007 | Protect sessions, CSRF, XSS, SQL injection, login throttling, token revocation and secure proxy handling. | P0 | T: security regression suite. |
| SEC-008 | Bound task concurrency, queue growth, retries, timeouts, regex execution, payload sizes and retention workload. | P0 | T/B: resource exhaustion fixtures. |
| SEC-009 | Pin dependencies, scan source/dependencies/images, produce SBOM and sign public release artifacts; verify signatures before update. | P0 | I/T: pipeline and invalid signature tests. |
| SEC-010 | Review dependency and external dataset licence/redistribution compatibility with AGPL. | P0 | I: licence inventory and decision record. |
| SEC-011 | Isolate public MTA-STS service from core database, credentials and management API; serve static policies with valid TLS. | P0 | T: network isolation and policy retrieval. |
| SEC-012 | Disable RUF by default and require explicit activation, restricted permissions and short configurable retention. | P0 | T: activation and data access tests. |
| SEC-013 | Preserve assessment scope independently of ownership, discovery and classifications; no takeover exploitation or resource claiming. | P0 | T/I: active assessment and scope controls. |
| SEC-014 | Document security-sensitive changes and require explicit PO review; escalate independent expert review where warranted. | P0 | I: recorded review against revision. |

## 5. Proposed operational defaults and acceptance targets

The following are engineering baselines inherited from the project vision and discovery discussions. They are not verified performance or legal retention claims. The PO approves test conditions and final thresholds before release.

| ID | Target | Verification |
|---|---|---|
| TGT-001 | Fresh installation under 10 minutes with prerequisites and images available. | Timed clean installation. |
| TGT-002 | Initial domain registration under 2 minutes excluding async checks and external changes. | Timed onboarding. |
| TGT-003 | Standard dashboard p95 response under 2 seconds under defined normal load. | Load test. |
| TGT-004 | Default RPO 24 hours; standard installation RTO 2 hours. | Backup and recovery exercise. |
| TGT-005 | No duplicate DMARC message counts on reimport. | Replay fixtures. |
| TGT-006 | No unresolved release-blocking security findings. | PO release review. |
| TGT-007 | Zero mandatory paid services. | Dependency and offline review. |

### 5.1 Monitoring defaults (proposed)

| Workload | Default interval |
|---|---|
| RUA/TLS-RPT collection; critical DNS | 15 minutes |
| General DNS | 1–6 hours |
| SPF/DKIM/DMARC, DNSSEC, MTA-STS | 6 hours |
| SMTP and certificate expiry | 12 hours |
| Domain expiry, passive discovery, reputation, provider sync, lookalikes, compliance | 24 hours |
| Authorised active discovery | Weekly, only when enabled |

Intervals are configurable and adaptive, with jitter, backoff, dependency triggers and provider limits. A failed check is not evidence of a misconfiguration; operational errors are surfaced separately.

### 5.2 Retention defaults (proposed)

| Data | Retention |
|---|---|
| Original RUA | 30 days |
| Original RUF / failed ingestion payloads | 7 days |
| Normalised RUF | 30 days |
| Normalised RUA / TLS-RPT / DNS history | 365 days |
| Aggregated authentication statistics / score history / findings history | 3 years |
| Assessment results / threat intelligence observations | 90 days |
| Audit events | 365 days |
| Application logs / job history | 30 days |
| Backups | 14 daily, 8 weekly, 12 monthly copies |

Retention overrides must be available per category. Active unresolved findings and required evidence must be handled through a documented lifecycle rather than silently disappearing due to an observation retention job. Backup expiration and restoration must account for deleted data. Raw payloads are preserved for a limited configurable period.

### 5.3 Scoring policy (proposed baseline)

Initial category weights: email authentication 30%, DNS security 25%, transport security 15%, external attack surface 15%, threat intelligence 10%, configuration hygiene 5%. The overall score is the weighted mean of applicable category scores (0–100), with coverage/freshness/confidence separately displayed. Unknown, stale and skipped results must not inflate posture. Accepted risks remain in technical posture. Exact per-check weights, coverage denominator, stale thresholds, score caps, domain-criticality aggregation and residual-risk method require versioned PO-approved specification before implementation. No score should be emitted as valid when its evidence is insufficient.

## 6. Milestone traceability and release gates

| Milestone | Initial scope | Gate |
|---|---|---|
| v0.1 | Platform foundation: deployment, identity, authorisation, API, shared services, operational basics. | Secure setup, backup/restore and core service tests. |
| v0.2 | Balanced email/DNS MVP: onboarding, DNS observations, SPF/DKIM/DMARC, RUA collectors, findings, scoring, dashboards. | End-to-end domain monitoring, report deduplication, scope isolation and recovery verified. |
| v0.3 | Advanced email and configuration assistants, optional MTA-STS service. | Protocol fixtures, sensitive report controls and isolated hosting verified. |
| v0.4 | DNSSEC, multi-perspective DNS and external attack surface. | Evidence quality and active-scope controls verified. |
| v0.5 | Intelligence, advanced findings, baselines, approvals and investigation. | Lifecycle, feed rights and scoring/coverage tests. |
| v0.6 | Enterprise infrastructure/identity connectors and external notification channels. | Supported transports, least privilege and connector tests. |
| v0.7 | Compliance, reporting and operational maturity. | Evidence accuracy, backup destinations, offline and release matrix validated. |
| v0.8 | Performance, hardening, upgrade/recovery and supply-chain validation. | Approved 1,000-domain workload, security and operational gates. |
| v1.0 | Stable release. | All confirmed requirements accepted or explicitly deferred by authorised change; signed artifacts, SBOM, documentation and PO approval. |

Milestone assignments in section 3 identify initial delivery. For broad requirements delivered incrementally, the PO shall split backlog work packages and link each to the same parent ID, with explicit partial acceptance and remaining scope. For example, initial RBAC, backup, update and scoring foundations precede advanced enterprise workflows. A production-facing feature cannot be enabled before its prerequisite controls are implemented and tested. Benchmark ingestion early in MVP rather than waiting until v0.8.

## 7. Engineering decisions pending validation

The architecture baseline is Python/Django/DRF, React/TypeScript, PostgreSQL (also for background jobs, DEC-090), Caddy and Docker Compose; one shared application image for app/worker/scheduler, plus optional isolated MTA-STS service. This is a proposed technical baseline, not a requirement to retain a dependency regardless of evidence. Exact versions and licence compatibility, data model/constraints, authentication transport, key management, backup consistency, policy group precedence, finding identity, scoring, benchmark profiles, Exchange/provider permissions, intelligence/compliance redistribution, MTA-STS publication and release signing trust model require DEV proposals and PO-approved ADRs before affected work.

Protocol assessments must reference the applicable current standards and document supported versions and limitations. The DEV must verify normative protocol requirements against authoritative specifications during implementation; this SRS does not reproduce or independently validate them. Compliance mappings require version and redistribution review. No external service availability, complete DNS inventory, exhaustive selector discovery, guaranteed delivery, confirmed exploitation or legal compliance is implied.

## 8. Requirements change and acceptance procedure

1. PO records requested change and affected requirement IDs, rationale, dependencies, security/operational impact and milestone changes.
2. DEV proposes implementation and tests; consequential decisions require PO approval before implementation.
3. PO maintains traceability from requirement IDs to backlog work packages, tests, evidence, revision and acceptance state. Suggested states: Planned, In Progress, Ready for Review, Accepted, Rejected, Deferred, Superseded.
4. DEV reports passed, failed, skipped and unexecuted tests separately and identifies remaining risks; DEV cannot self-accept.
5. PO reviews actual evidence, records acceptance against the revision and escalates material changes or risks to the human owner. Independent expert review is sought where needed; PO review is not a substitute for independent expertise.
6. Update the roadmap, backlog, decision log, risk register, acceptance criteria and applicable technical documentation. Do not silently remove or renumber requirements.

This specification defines the planned product. It does not assert that any functionality has been implemented, tested or accepted.
