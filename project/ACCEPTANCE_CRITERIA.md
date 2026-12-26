# AEGIS — Acceptance Criteria and Verification Plan

Delivery reference · [DEC-080 verification and integration](DELIVERY.md). Verification timing does not change product scope, requirement IDs or acceptance thresholds.

| Field | Value |
|---|---|
| Version | 1.0 |
| Status | Verification catalogue. See the backlog and coordination records for actual results. |
| Owner / acceptance authority | Product Owner (PO) |
| Implementation and evidence | Developer (DEV) |
| Location | `project/ACCEPTANCE_CRITERIA.md` |
| Sources | [VISION.md](VISION.md), [REQUIREMENTS.md](REQUIREMENTS.md), [ROADMAP.md](ROADMAP.md), [BACKLOG.md](BACKLOG.md), [AGENTS.md](../AGENTS.md) |

## 1. Purpose and acceptance rules

This document defines the test catalogue, scenario oracles, evidence and release gates for one PO and up to five DEV streams (DEC-087). It supplements, never replaces, the complete requirement text and package-specific acceptance criteria. The PO approves test designs and proposed thresholds before execution, and accepts only a specific code revision with actual evidence. DEV cannot self-accept. No implementation, execution, or acceptance is claimed here.

**DEC-066 scope.** Evaluate each package independently against its applicable assertions. WP-002 status alone cannot block any other package. Record evidence for actual baseline dependencies. For WP-002, evaluate deployment functionality and scan execution separately from candidate eligibility. Preserve the existing F-076 scan failure as FAIL for the WP-010 release review. All candidate checks and TGT-006 remain mandatory. Never count a failed or missing test as passed.

Each `AC-<requirement ID>` is stable and maps to the requirement with that ID. A test may cover several criteria; link all applicable IDs. The catalogue below preserves the source verification instruction as the minimum test focus and the requirement as the expected outcome. DEV must expand each into executable steps, fixtures, explicit assertions and commands before its package becomes Ready; PO reviews these. The detailed scenario suites in section 4 are reusable mandatory checks wherever applicable. Package-specific requirements and applicable cross-cutting controls are cumulative, not alternatives.

- **PASS:** every applicable assertion satisfied by evidence at the reviewed revision.
- **FAIL:** at least one assertion violated; record reproducible defect.
- **NOT RUN:** no execution or evidence; not a pass.
- **BLOCKED:** prerequisite or test environment missing; not a pass.
- **SKIPPED / NOT APPLICABLE:** record reason and PO approval; missing provider credentials are a blocker for live verification, not non-applicability.
- **PARTIAL:** some subcases pass; parent remains unaccepted until remaining scope is verified or formally deferred.

T = automated/reproducible test; I = inspection; D = end-to-end demonstration; B = benchmark. Passing unit tests alone does not demonstrate integration or security. A mock proves only the simulated contract. Supported real integrations need an authorised provider test or an explicit unresolved limitation; no production credentials or network targets in CI. Security or scope changes invalidate affected acceptance and require retest.

## 2. Test environments and reproducibility

| Layer | Required environment / evidence |
|---|---|
| Unit | Deterministic fixtures; frozen clock, fixed random seed where relevant; no external network |
| Integration | Disposable PostgreSQL, Valkey and workers using pinned versions; controlled DNS/HTTP/SMTP/IMAP fixtures; migrations from clean state |
| API/UI | Real backend and browser against disposable stack; role and object isolation matrix; both themes; error and empty states |
| Deployment | Clean Linux host or VM; pinned image digests, Compose version, resource limits, networking and storage recorded |
| Provider | Dedicated authorised test tenant/zone/mailbox, scoped credentials, documented supported API version; capture redacted evidence |
| Security | Isolated test network, synthetic data and explicit scope; no resource claiming, exploitation of third-party targets or production changes |
| Performance | Fixed workload manifest, host profile, retention and concurrency settings; raw measurements and repeatable generator |
| Recovery | Separate fresh instance, encrypted backup, protected key material and documented restore process |

DEV maintains tests and fixtures in the repository. Use synthetic domains under `.test` or controlled owned domains, documentation IP ranges or isolated lab addresses; never send real email or query third-party targets for destructive/negative tests. Record test data licences and avoid real RUF contents. The PO reviews standards applicability and protocol fixture sources before relying on them. Test runner commands and CI job names are not yet established; DEV must record actual commands, exit codes and artifact paths when implemented.

## 3. Requirement acceptance catalogue

All rows initially **NOT RUN**. For each row, use the referenced WP and source requirement to prepare a positive case, negative/edge case and persistence/authorisation checks where applicable. Expected behaviour must be asserted, not merely observed. Cross-cutting anchors are minimum verification locations; enforce controls from the first affected feature. The table is generated from the existing requirements and backlog, without renumbering either.

### 3.1 — AST

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-AST-001 | WP-011 | v0.2 | T: duplicate and IDN fixtures resolve correctly. | Register domains manually with normalised names and stable identifiers. |
| AC-AST-002 | WP-012 | v0.2 | T: mixed valid/invalid batch. | Import domains via CSV and JSON with per-row validation and error reporting. |
| AC-AST-003 | WP-019 | v0.2 | D: new domain from registration to activation. | Provide guided onboarding with initial discovery, assessment preview and explicit monitoring activation. |
| AC-AST-004 | WP-061 | v0.6 | T: connector fixture imports without duplication. | Discover domains through configured integrations. |
| AC-AST-005 | WP-040 | v0.4 | T: discovered external asset remains unauthorised. | Discover subdomains and related assets without automatically expanding active scope. |
| AC-AST-006 | WP-011 | v0.2 | T: filtering and assignment persist. | Support domain groups, tags and group membership. |
| AC-AST-007 | WP-011 | v0.2 | T: owner assignment and audit. | Assign domain-specific responsible persons. |
| AC-AST-008 | WP-011 | v0.2 | T: applicability follows confirmed classifications. | Support domain criticality and multiple classifications: sending, receiving-only, non-mail/parked, web, internal, defensive and external. |
| AC-AST-009 | WP-019 | v0.2 | D: suggestions do not silently become approved. | Suggest classifications with manual confirmation. |
| AC-AST-010 | WP-037 | v0.4 | T: identical name with distinct observations. | Support internal and public namespaces with separate DNS perspectives. |
| AC-AST-011 | WP-014 | v0.2 | T: effective policy is resolved and displayed. | Assign monitoring policies and individual overrides. |
| AC-AST-012 | WP-039 | v0.4 | T: shared IP linked to multiple domains. | Maintain typed asset relationships and provenance. |
| AC-AST-013 | WP-052 | v0.5 | D: navigate from observation to history. | Present asset timelines and historical observations. |
| AC-AST-014 | WP-011 | v0.2 | T: state transitions cannot grant scan permission. | Distinguish managed, discovered, external, archived and excluded assets; separate ownership from scan authorisation. |
| AC-AST-015 | WP-012 | v0.2 | T: scope enforced in search and export. | Search and filter inventory and export authorised results. |
| AC-AST-016 | WP-019 | v0.2 | D: review and activate with explicit baseline approval. | Preview proposed baselines, remediation priorities and integration suggestions during onboarding; require approval before observed state becomes desired state. |

### 3.2 — EML

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-EML-001 | WP-018 | v0.2 | T: valid, invalid, missing and unavailable DNS fixtures. | Validate DMARC record presence, syntax, applicability and policy. |
| AC-EML-002 | WP-018 | v0.2 | T: nested, invalid and excessive lookup fixtures. | Validate SPF syntax, mechanisms, dependencies and applicable DNS lookup limits. |
| AC-EML-003 | WP-018 | v0.2 | T: known, revoked, missing and weak key fixtures. | Validate known DKIM selectors and public key properties; support manual registration. |
| AC-EML-004 | WP-020 | v0.2 | T: valid and malformed XML fixtures. | Collect and parse DMARC aggregate (RUA) reports from supported sources. |
| AC-EML-005 | WP-022 | v0.2 | T: expected counts and alignment from fixtures. | Aggregate DMARC message counts, SPF/DKIM authentication and alignment by time, domain and sender. |
| AC-EML-006 | WP-022 | v0.2 | D: aggregate to record with access controls. | Allow drill-down to individual aggregate records and original evidence where retained. |
| AC-EML-007 | WP-020 | v0.2 | T: repeated and conflicting imports. | Deduplicate reports across sources, detect conflicting duplicates and avoid double counting. |
| AC-EML-008 | WP-022 | v0.2 | T: ambiguous sender stays uncertain. | Show source IP and known sender identification with provenance and confidence. |
| AC-EML-009 | WP-027 | v0.3 | T: enrichment fixture and unavailable-provider case. | Enrich senders with ASN, geographical and provider information where available. |
| AC-EML-010 | WP-027 | v0.3 | T: classification never implicitly authorises. | Maintain approved, unknown, suspicious and unauthorised sender classifications; separate service identification from approval. |
| AC-EML-011 | WP-027 | v0.3 | T: rule precedence and scoped approval. | Support custom sender identities, classification rules and organisation/domain-specific approvals. |
| AC-EML-012 | WP-027 | v0.3 | T: historical report fixtures; absence is not proof of disuse. | Detect new senders, approved senders with authentication failures and previously approved senders not observed within a configured period. |
| AC-EML-013 | WP-027 | v0.3 | T: shared sender investigation. | Correlate sending infrastructure across domains. |
| AC-EML-014 | WP-027 | v0.3 | T: insufficient evidence remains unknown. | Analyse forwarding and indirect mailflow where evidence permits; explicitly flag uncertainty. |
| AC-EML-015 | WP-027 | v0.3 | I/T: incomplete-report fixtures and UI wording. | Show DMARC report coverage, data quality and authentication trends; avoid equating authentication with delivery. |
| AC-EML-016 | WP-030 | v0.3 | T: disabled by default; authorised access and expiry. | Support opt-in DMARC forensic (RUF) ingestion with restricted access and configurable retention. |
| AC-EML-017 | WP-030 | v0.3 | T: valid, malformed and duplicate JSON reports. | Collect, parse and aggregate TLS-RPT reports and transport failures. |
| AC-EML-018 | WP-032 | v0.3 | T: policy syntax, unavailable host and mismatch fixtures. | Monitor MTA-STS DNS records, HTTPS policy contents, certificate and policy accessibility. |
| AC-EML-019 | WP-033 | v0.3 | D/T: publish approved version and verify external retrieval. | Support optional isolated multi-domain MTA-STS hosting, manual export and authenticated administrator-initiated publishing. |
| AC-EML-020 | WP-033 | v0.3 | T: core outage and failed deployment. | Preserve last deployed MTA-STS policy independently of core availability; support atomic publication and rollback. |
| AC-EML-021 | WP-031 | v0.3 | T: secure, bogus and mismatched fixtures. | Validate SMTP DANE TLSA records in the context of DNSSEC and certificate associations. |
| AC-EML-022 | WP-034 | v0.3 | T: valid and invalid fixture. | Validate BIMI records and relevant dependencies without promising client display. |
| AC-EML-023 | WP-034 | v0.3 | T: malformed and forged-header fixtures. | Analyse supplied email headers, distinguishing claimed headers from trusted evidence. |
| AC-EML-024 | WP-045 | v0.5 | T: listed, unlisted, rate-limited and unavailable responses. | Monitor sending IP/domain reputation through optional blocklist providers. |
| AC-EML-025 | WP-027 | v0.3 | T: unknown sender is not automatically malicious. | Detect suspicious sending observations and potential spoofing with evidence and uncertainty. |
| AC-EML-026 | WP-018 | v0.2 | T: MX fixture and related assets. | Discover MX endpoints and relevant sending infrastructure. |
| AC-EML-027 | WP-031 | v0.3 | T: controlled endpoint tests. | Assess authorised SMTP endpoint availability, TLS configuration and certificates. |
| AC-EML-028 | WP-035 | v0.3 | D: consented test mailbox and failure handling. | Support optional synthetic email delivery tests with explicitly configured destinations and bounded volume; distinguish delivery from inbox placement. |
| AC-EML-029 | WP-028 | v0.3 | T: discovered selector and unknown-selector coverage. | Attempt DKIM selector discovery using known evidence; do not claim exhaustive discovery. |

### 3.3 — DNS

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-DNS-001 | WP-016 | v0.2 | T: normalised record fixtures. | Maintain DNS record inventory with source, query time, TTL, owner, type and perspective. |
| AC-DNS-002 | WP-016 | v0.2 | T: standard and unknown RR type fixtures. | Query standard and arbitrary supported record types, preserving unknown types safely. |
| AC-DNS-003 | WP-016 | v0.2 | T: scheduler runs due checks. | Schedule DNS monitoring with configurable intervals. |
| AC-DNS-004 | WP-016 | v0.2 | T: order-independent RRset comparison. | Store historical snapshots and compare additions, removals and modifications. |
| AC-DNS-005 | WP-037 | v0.4 | T: delegation and timeout cases. | Query authorised authoritative nameservers directly. |
| AC-DNS-006 | WP-037 | v0.4 | T: differing answers remain distinct. | Compare multiple configured resolvers and preserve separate perspectives. |
| AC-DNS-007 | WP-037 | v0.4 | T: expected internal/public divergence. | Detect split-horizon differences without treating intended differences as automatic failures. |
| AC-DNS-008 | WP-037 | v0.4 | T: truncation and resolver configuration. | Support configured internal and external DNS resolvers and TCP fallback. |
| AC-DNS-009 | WP-037 | v0.4 | T: staggered response fixture. | Monitor propagation across selected resolvers with explicit observation limits. |
| AC-DNS-010 | WP-038 | v0.4 | T: signed test zones and failure fixtures. | Validate DNSSEC chain of trust and distinguish secure, insecure, bogus and indeterminate results. |
| AC-DNS-011 | WP-038 | v0.4 | T: inconsistent delegation fixture. | Assess delegation, glue and nameserver health. |
| AC-DNS-012 | WP-039 | v0.4 | T: wildcard and explicit-record fixture. | Detect wildcard DNS responses and account for them in discovery. |
| AC-DNS-013 | WP-039 | v0.4 | D: navigate dependency graph. | Map DNS dependencies including MX, NS and CNAME relationships. |
| AC-DNS-014 | WP-016 | v0.2 | T: changed endpoint triggers relevant checks. | Detect MX and NS infrastructure changes. |
| AC-DNS-015 | WP-017 | v0.2 | T: missing versus timeout fixture. | Identify DNS misconfigurations and produce evidence-based findings. |
| AC-DNS-016 | WP-016 | v0.2 | I/T: query-only inventory not labelled complete. | Distinguish provider/zone inventory from query-discovered records and show completeness limitations. |
| AC-DNS-017 | WP-050 | v0.5 | T: valid record violates expected baseline. | Support expected DNS values, approved providers and dependencies through versioned baselines. |
| AC-DNS-018 | WP-050 | v0.5 | D: planned versus observed comparison. | Record planned DNS changes, approved windows and administrator-confirmed expected changes. |
| AC-DNS-019 | WP-050 | v0.5 | T: unplanned change with provenance. | Generate findings for unexpected changes without claiming proof of unauthorised activity. |
| AC-DNS-020 | WP-016 | v0.2 | T: MX change schedules dependent checks. | Trigger dependent reassessments on relevant record changes. |

### 3.4 — EAS

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-EAS-001 | WP-040 | v0.4 | T: passive source fixture. | Discover subdomains passively and record discovery provenance. |
| AC-EAS-002 | WP-040 | v0.4 | T: duplicate certificate and SAN fixture. | Collect Certificate Transparency observations and map associated names. |
| AC-EAS-003 | WP-041 | v0.4 | T: out-of-scope targets rejected. | Provide controlled active DNS enumeration only for separately authorised scope. |
| AC-EAS-004 | WP-042 | v0.4 | T: controlled endpoints, redirects and failures. | Assess authorised HTTP/HTTPS availability and TLS properties. |
| AC-EAS-005 | WP-042 | v0.4 | T: expired and mismatched certificates. | Track certificate validity, expiry, issuer and hostname matching. |
| AC-EAS-006 | WP-042 | v0.4 | T: RDAP expiry absent and present. | Monitor domain registration expiry where available and mark missing data unknown. |
| AC-EAS-007 | WP-043 | v0.4 | T: unresolved versus transient error. | Detect dangling DNS dependencies with evidence. |
| AC-EAS-008 | WP-043 | v0.4 | T: fingerprint and ambiguous response fixtures. | Detect potential cloud/SaaS takeover conditions using versioned fingerprints; never claim resources or exploit. |
| AC-EAS-009 | WP-039 | v0.4 | D: related asset navigation. | Map endpoints, IPs, providers, certificates and domain relationships. |
| AC-EAS-010 | WP-041 | v0.4 | T: scope and rate tests. | Enforce per-domain scope, rate limits and assessment windows via common controls. |

### 3.5 — TI

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-TI-001 | WP-045 | v0.5 | T: provider adapter fixtures. | Support optional DNS-based IP and domain reputation providers. |
| AC-TI-002 | WP-045 | v0.5 | T: missing and rate-limited data. | Collect RDAP/WHOIS and ASN enrichment with provenance and availability indicators. |
| AC-TI-003 | WP-045 | v0.5 | I/T: display attribution and uncertainty. | Support approximate geographic IP enrichment without implying exact physical location. |
| AC-TI-004 | WP-046 | v0.5 | T: Unicode and permutation fixtures. | Generate and detect lookalike domains including typosquatting and IDN homographs. |
| AC-TI-005 | WP-046 | v0.5 | T: no active connection to unauthorised external host. | Use passive analysis for external lookalike domains by default. |
| AC-TI-006 | WP-045 | v0.5 | T: import, deduplicate and handle failed feed. | Consume configurable phishing and malicious-domain feeds and custom intelligence feeds. |
| AC-TI-007 | WP-047 | v0.5 | T: expiry and conflicting source fixtures. | Maintain IOC inventory with expiration, revalidation, source reliability and confidence. |
| AC-TI-008 | WP-047 | v0.5 | T: matching indicator linked with evidence. | Correlate indicators with managed assets and findings. |
| AC-TI-009 | WP-047 | v0.5 | D/T: classification audit and scope. | Support analyst notes, investigation history, benign/false-positive classifications and custom allow/block lists. |
| AC-TI-010 | WP-047 | v0.5 | T: scoped exports and safe links. | Export indicators as CSV/JSON and provide external reputation lookup links. |
| AC-TI-011 | WP-045 | v0.5 | I/T: provider licence and backoff review. | Respect provider rate limits, usage and redistribution restrictions; no mandatory paid API. |

### 3.6 — CFG

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-CFG-001 | WP-028 | v0.3 | T: nested mechanism and budget fixtures. | Generate and validate SPF records, analyse lookup limits and visualise dependencies. |
| AC-CFG-002 | WP-028 | v0.3 | I/T: recommendation and warnings. | Recommend SPF flattening only with explicit stale-address, maintenance and provider-change warnings. |
| AC-CFG-003 | WP-029 | v0.3 | T: proposed record validation. | Generate and validate DMARC records and policy changes. |
| AC-CFG-004 | WP-029 | v0.3 | T: incomplete evidence prevents confident readiness claim. | Assess DMARC rollout readiness using observed alignment failures, approved and unknown senders and coverage. |
| AC-CFG-005 | WP-029 | v0.3 | T: deterministic historical scenario. | Simulate proposed DMARC policy effects on historical data, identify affected legitimate senders and state limitations. |
| AC-CFG-006 | WP-029 | v0.3 | D: complete staged workflow. | Suggest staged rollout, track milestones and reassess after manually applied changes. |
| AC-CFG-007 | WP-028 | v0.3 | D: invalid selector remediation. | Provide DKIM selector and key assessment guidance. |
| AC-CFG-008 | WP-032 | v0.3 | T: valid policy generation. | Generate MTA-STS policies and DNS records and support external web-server export. |
| AC-CFG-009 | WP-031 | v0.3 | T: record fixtures. | Generate TLS-RPT records and DANE TLSA records with dependency validation. |
| AC-CFG-010 | WP-034 | v0.3 | T: required dependencies missing. | Provide BIMI validation and configuration guidance. |
| AC-CFG-011 | WP-038 | v0.4 | D: broken trust chain recommendation. | Provide DNSSEC remediation recommendations. |
| AC-CFG-012 | WP-029 | v0.3 | T: export contains no automatic write action. | Preview before/after configurations and export proposed changes for manual application. |
| AC-CFG-013 | WP-050 | v0.5 | D: proposed baseline review. | Provide versioned baseline authoring and comparison tools. |

### 3.7 — FND

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-FND-001 | WP-017 | v0.2 | T: findings from email and DNS share schema. | Maintain central findings inventory with Critical, High, Medium, Low and Informational severity. |
| AC-FND-002 | WP-017 | v0.2 | T: repeated failure updates one finding. | Generate findings using stable fingerprints and preserve first/last seen, occurrence count and evidence. |
| AC-FND-003 | WP-017 | v0.2 | T: state transitions and audit. | Support New, Acknowledged, In Progress, Resolved, Risk Accepted, False Positive and Reopened lifecycle states. |
| AC-FND-004 | WP-017 | v0.2 | T: fail/error/pass/fail sequence. | Automatically resolve only after verified remediation and reopen recurring issues; errors never resolve findings. |
| AC-FND-005 | WP-017 | v0.2 | I: evidence-linked instructions. | Provide actionable remediation instructions and references. |
| AC-FND-006 | WP-048 | v0.5 | T: assignment and authorised retrieval. | Support finding ownership, comments, notes and evidence attachments. |
| AC-FND-007 | WP-048 | v0.5 | T: deadline and scoped bulk changes. | Support due dates, configurable severity SLAs and bulk operations. |
| AC-FND-008 | WP-048 | v0.5 | T: expiry and self-approval prevention when enabled. | Support expiring risk acceptance with configurable approval and documented rationale. |
| AC-FND-009 | WP-048 | v0.5 | T: suppression and revocation. | Support false-positive suppression with retained evidence and auditable decisions. |
| AC-FND-010 | WP-048 | v0.5 | T: original severity preserved. | Support configurable severity overrides with audit and approval where required. |
| AC-FND-011 | WP-049 | v0.5 | T: shared dependency findings. | Correlate related findings across domains and modules without losing individual evidence. |

### 3.8 — ANA

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-ANA-001 | WP-023 | v0.2 | D: dashboard matches stored fixtures. | Provide organisation and domain dashboards with posture, findings, DMARC trends and coverage. |
| AC-ANA-002 | WP-023 | v0.2 | T: reproducible versioned scores. | Provide scores by category, domain, group and organisation with historical trends. |
| AC-ANA-003 | WP-023 | v0.2 | T: stale/unknown data clearly displayed. | Show critical findings, assessment freshness, confidence and coverage separately from score. |
| AC-ANA-004 | WP-049 | v0.5 | T: weighted fixtures. | Support domain criticality and configurable category weights; exclude non-applicable checks. |
| AC-ANA-005 | WP-049 | v0.5 | T: accepted critical finding remains visible. | Apply approved critical finding score limits; retain accepted risks in technical posture and distinguish residual risk. |
| AC-ANA-006 | WP-064 | v0.7 | D: relevant widgets drill down. | Show top sending sources, DNS changes, threat indicators, expiration timeline and integration/assessment failures. |
| AC-ANA-007 | WP-064 | v0.7 | T: preferences persist and scope enforced. | Provide executive and technical dashboards, role-specific defaults and personal configurable widgets. |
| AC-ANA-008 | WP-064 | v0.7 | T: PDF matches authorised fixture data. | Generate deterministic management summaries and scheduled PDF reports. |
| AC-ANA-009 | WP-024 | v0.2 | T: cross-scope and formula injection cases. | Export filtered data in CSV/JSON with scope enforcement and safe spreadsheet handling. |
| AC-ANA-010 | WP-052 | v0.5 | T: scoped search and saved filter. | Provide global search across domains, IP, ASN, certificates, senders, findings and checks; advanced filters and saved views. |
| AC-ANA-011 | WP-052 | v0.5 | D: investigation across modules. | Provide cross-module navigation, DNS dependency and email infrastructure graphs, and asset activity timelines. |

### 3.9 — CMP

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-CMP-001 | WP-065 | v0.7 | I: mapping sources, versions and licence review. | Maintain versioned BSI IT-Grundschutz, ISO 27001 and NIS2 evidence mappings subject to redistribution rights. |
| AC-CMP-002 | WP-065 | v0.7 | T: create and assess custom framework. | Support custom control frameworks and individual control status. |
| AC-CMP-003 | WP-066 | v0.7 | T: provenance and authorised access. | Link automatic technical evidence and manual evidence attachments to controls. |
| AC-CMP-004 | WP-066 | v0.7 | T: auditor cannot mutate or access out-of-scope evidence. | Support documented compliance exceptions and auditor-specific read-only access. |
| AC-CMP-005 | WP-066 | v0.7 | T: historical framework versions preserved. | Provide historical compliance posture reports and baseline comparison. |
| AC-CMP-006 | WP-066 | v0.7 | T: export contents and permission checks. | Export audit evidence packages with provenance, scope and redaction controls. |
| AC-CMP-007 | WP-065 | v0.7 | I: UI and reports wording. | State that mappings are evidence support, not certification or proof of legal compliance. |

### 3.10 — INT

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-INT-001 | WP-007 | v0.1 | T: adapter conformance suite. | Provide common connector contract for validation, connection/authentication tests, capabilities, discovery, collection, normalisation and health. |
| AC-INT-002 | WP-021 | v0.2 | T: TLS verification and incremental collection. | Collect reports via IMAP over TLS from multiple configured mailboxes. |
| AC-INT-003 | WP-021 | v0.2 | T: token expiry and mailbox scope. | Collect reports via Microsoft Graph OAuth 2.0 with scoped permissions. |
| AC-INT-004 | WP-020 | v0.2 | T: upload limits and API authorisation. | Support manual and bulk historical uploads and authenticated REST report submission. |
| AC-INT-005 | WP-020 | v0.2 | T: archive and parser abuse fixtures. | Process compressed attachments safely and isolate malformed reports without blocking subsequent ingestion. |
| AC-INT-006 | WP-021 | v0.2 | T: read-only collector behaviour. | Preserve collection mailbox contents; no automatic deletion in initial scope. |
| AC-INT-007 | WP-056 | v0.6 | T/I: documented permission and live or controlled connector tests. | Integrate Microsoft 365 / Exchange Online for accepted domains and relevant configuration/authentication assessment using supported Graph and Exchange interfaces. |
| AC-INT-008 | WP-056 | v0.6 | T/I: supported transport and least privilege. | Integrate on-premises Exchange using supported PowerShell interfaces for accepted domains, connectors, certificates and TLS configuration. |
| AC-INT-009 | WP-057 | v0.6 | T: zone inventory and permission scope. | Integrate Cloudflare DNS using read-only API permissions. |
| AC-INT-010 | WP-057 | v0.6 | T: scoped zone collection. | Integrate Microsoft DNS Server for authorised inventory. |
| AC-INT-011 | WP-060 | v0.6 | T: zone parser fixtures. | Integrate BIND through zone-file import. |
| AC-INT-012 | WP-059 | v0.6 | T: zone fixture. | Integrate PowerDNS using read-only interfaces. |
| AC-INT-013 | WP-058 | v0.6 | T: zone fixture. | Integrate Azure DNS using scoped read-only permissions. |
| AC-INT-014 | WP-058 | v0.6 | T: zone fixture. | Integrate AWS Route 53 using scoped read-only permissions. |
| AC-INT-015 | WP-059 | v0.6 | T: zone fixture. | Integrate Google Cloud DNS using scoped read-only permissions. |
| AC-INT-016 | WP-061 | v0.6 | T: prohibited destination and write rejected. | Provide generic REST connector with constrained destinations, methods, schema and credential handling. |
| AC-INT-017 | WP-060 | v0.6 | T: allowed transfer and denied write. | Support explicitly authorised AXFR/IXFR zone transfer; exclude RFC 2136 dynamic updates. |
| AC-INT-018 | WP-021 | v0.2 | T: failure and backoff fixtures. | Support timeouts, retries, rate limits, proxy/CA configuration where applicable, health status and documented permissions for connectors. |

### 3.11 — NTF

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-NTF-001 | WP-024 | v0.2 | T: delivery and authorised inbox. | Provide in-app notification inbox and email notifications. |
| AC-NTF-002 | WP-062 | v0.6 | T: controlled destination and delivery status. | Support Microsoft Teams and configurable Syslog delivery. |
| AC-NTF-003 | WP-053 | v0.5 | T: routing rules and access scope. | Route notifications by severity and domain group. |
| AC-NTF-004 | WP-053 | v0.5 | T: repeated finding and maintenance fixture. | Deduplicate/correlate notifications and support maintenance windows without suppressing underlying evidence. |
| AC-NTF-005 | WP-053 | v0.5 | T: scheduled digest and failure reporting. | Provide daily/weekly digests and notification delivery history. |
| AC-NTF-006 | WP-053 | v0.5 | T: scoped API access. | Expose relevant notification and finding data through authenticated REST API; no generic outgoing webhooks required. |

### 3.12 — ADM

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-ADM-001 | WP-004 | v0.1 | T: clean install and enrolment race test. | Provide secure first-start enrolment, automatic service initialisation and browser setup wizard. |
| AC-ADM-002 | WP-004 | v0.1 | T: login, MFA, revocation and recovery. | Support local accounts, TOTP MFA, password/session policies and emergency local administrator independent of SSO. |
| AC-ADM-003 | WP-055 | v0.6 | T: provider flows and invalid assertions. | Support OIDC including Microsoft Entra ID, LDAP/AD and SAML 2.0. |
| AC-ADM-004 | WP-005 | v0.1 | T: negative permission matrix. | Enforce granular RBAC, default roles, custom roles and domain-group scope in all UI/API/data paths. |
| AC-ADM-005 | WP-005 | v0.1 | T: scope and revoked token. | Support scoped non-interactive API service accounts and token revocation. |
| AC-ADM-006 | WP-048 | v0.5 | T: single-admin and dual-approval modes. | Provide configurable approvals for risk acceptance, policy changes and sensitive operations; prevent self-approval when four-eyes enabled. |
| AC-ADM-007 | WP-025 | v0.2 | T: settings persist; expiry jobs. | Provide central web configuration and configurable category-specific retention. |
| AC-ADM-008 | WP-009 | v0.1 | D/T: restore including credentials and files. | Provide full, database and configuration backup; encrypt archives and restore to a fresh installation. |
| AC-ADM-009 | WP-067 | v0.7 | T: each destination and rotation. | Support local, mounted network and S3-compatible backup destinations, retention schedules and failure notifications. |
| AC-ADM-010 | WP-067 | v0.7 | D: isolated restore test and status. | Support scheduled restore integrity validation and backup/restore management through the UI. |
| AC-ADM-011 | WP-068 | v0.7 | T/I: invalid signature and failed preflight. | Provide stable release notifications, release notes, compatibility checks, pre-update backup and signed image verification. |
| AC-ADM-012 | WP-002 | v0.1 | D/T: supported upgrade and rollback. | Use documented host-side administrator-initiated update with controlled migrations and recovery; no unrestricted Docker socket. |
| AC-ADM-013 | WP-008 | v0.1 | T: component failure reporting. | Expose system health, liveness/readiness, worker/job status, integration health and storage metrics. |
| AC-ADM-014 | WP-008 | v0.1 | T: secret redaction and metric scrape. | Provide sanitised diagnostic bundles and Prometheus-compatible metrics. |
| AC-ADM-015 | WP-007 | v0.1 | T: custom CA and proxy tests. | Support HTTP/HTTPS proxy, custom DNS resolvers and trusted CA certificates. |
| AC-ADM-016 | WP-002 | v0.1 | D: both deployment modes. | Support integrated or existing reverse proxy, custom HTTPS certificates and optional ACME. |
| AC-ADM-017 | WP-068 | v0.7 | T: platform matrix and offline deployment. | Support IPv4/IPv6, AMD64/ARM64 and offline installation/update packages. |
| AC-ADM-018 | WP-003 | v0.1 | T/I: translatable UI and preference persistence. | Support English-first internationalisation, light/dark/system appearance and consistent navigation. |
| AC-ADM-019 | WP-006 | v0.1 | T: actor, action, target, time and outcome recorded. | Provide comprehensive audit events for administrative and security-sensitive actions. |
| AC-ADM-020 | WP-004 | v0.1 | T: trusted proxy and spoofed header cases. | Restrict administrative access by configured source IP and rate-limit login attempts. |
| AC-ADM-021 | WP-006 | v0.1 | T/I: storage, access and key recovery. | Provide encrypted integration credentials and protected sensitive report data. |
| AC-ADM-022 | WP-007 | v0.1 | T: prohibited egress and unavailable provider behaviour. | Provide configurable outbound destination allowlists and restricted-network operation. |

### 3.13 — CORE

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-CORE-001 | WP-013 | v0.2 | T: state handling and result schema. | Use a common versioned assessment contract and result states PASS, FAIL, WARNING, INFO, UNKNOWN, ERROR, NOT_APPLICABLE and SKIPPED. |
| AC-CORE-002 | WP-014 | v0.2 | T: policy precedence and effective policy. | Support built-in and custom monitoring policies, organisation/group/domain inheritance, individual overrides, check enablement, intervals and severity. |
| AC-CORE-003 | WP-014 | v0.2 | T: denied override. | Prevent lower-level policies from weakening global security restrictions. |
| AC-CORE-004 | WP-051 | v0.5 | T: invalid schema, regex limit and execution rejection. | Support versioned declarative JSON/YAML checks, DNS validation, bounded regex, custom thresholds and import/export; no arbitrary executable code. |
| AC-CORE-005 | WP-050 | v0.5 | T: versioned baseline fixture. | Support built-in and custom baselines at organisation, group and domain scope; expected records, MX/NS, senders, DMARC, TLS, CAs and external dependencies. |
| AC-CORE-006 | WP-015 | v0.2 | T: scheduling and failure recovery. | Support on-demand and adaptive scheduled checks, jitter, retries, backoff, dependency triggers and rate limits. |
| AC-CORE-007 | WP-015 | v0.2 | T: crash/retry without duplicate results. | Track jobs durably and make processing idempotent and recoverable after worker/broker interruption. |
| AC-CORE-008 | WP-014 | v0.2 | T: deny unauthorised target and stop queued/running work within documented bounds. | Provide explicit active scope, global kill switch, per-domain enablement, separate active discovery approval, allowlisted internal ranges, assessment windows and audit. |
| AC-CORE-009 | WP-014 | v0.2 | T: SSRF/rebinding/redirect fixtures. | Block sensitive destinations by default, validate redirects and actual connection destinations, and prevent discovery from expanding authorisation. |
| AC-CORE-010 | WP-013 | v0.2 | T: historical reproducibility. | Maintain evidence provenance, timestamps, DNS perspective, check version and confidence; distinguish historical observations from current state. |
| AC-CORE-011 | WP-020 | v0.2 | T: malicious fixtures; no email quarantine feature. | Preserve report processing integrity, bounded payloads, safe XML/JSON/archive parsing and quarantine of failed ingestion data. |
| AC-CORE-012 | WP-003 | v0.1 | T: OpenAPI contract and permission tests. | Provide public documented versioned REST API, pagination, filters, consistent errors and async job references. |

### 3.14 — NFR

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-NFR-001 | WP-002, WP-004, WP-010, WP-074 | P0 | D: fresh host installation. | Deliver a documented Docker Compose deployment with minimal mandatory services, no default password and secure bootstrap. |
| AC-NFR-002 | WP-003, WP-009, WP-025, WP-068 | P0 | D: routine operational tasks. | Keep routine administration in UI/API; host updates use a documented administrator procedure. |
| AC-NFR-003 | WP-026, WP-070 | P1 | B: resource profile. | Target 2–4 GB RAM for small deployments under an approved workload. |
| AC-NFR-004 | WP-026, WP-070 | P0 | B: sustained workload and backlog recovery. | Validate 1,000 managed domains with representative DNS, report, discovery and retention workload. |
| AC-NFR-005 | WP-010, WP-026, WP-033, WP-074 | P0 | T: outage simulation. | Core platform outage must not interrupt production email or DNS resolution; optional MTA-STS hosting is independent. |
| AC-NFR-006 | WP-001, WP-008, WP-070 | P0 | I: ADR and dependency review. | Maintain modular monolith architecture with independently scalable workers and documented interfaces. |
| AC-NFR-007 | WP-003, WP-068 | P0 | T/I: contract comparison. | Provide backwards-compatible versioned API or documented migration/deprecation strategy. |
| AC-NFR-008 | WP-007, WP-045, WP-068 | P0 | I/T: network and configuration review. | Store/process data locally by default; document optional external disclosures and avoid mandatory commercial/cloud services. |
| AC-NFR-009 | WP-002, WP-068, WP-072 | P1 | T: platform matrix. | Support AMD64 and ARM64, IPv4 and IPv6 with tested release artifacts. |
| AC-NFR-010 | WP-002, WP-071 | P0 | I/T: container configuration. | Enforce least privilege, non-root where supported, minimal capabilities, private backend ports, no privileged application container or unrestricted runtime socket. |
| AC-NFR-011 | WP-006, WP-048, WP-071 | P0 | T: audit and access tests. | Audit security-relevant operations with attributable actor, target, time, outcome and restricted alteration/access. |
| AC-NFR-012 | WP-009, WP-067, WP-072 | P0 | T: complete restore drill. | Restore a consistent database, files, configuration and protected encryption key material or references to a fresh installation. |
| AC-NFR-013 | WP-002, WP-068, WP-072 | P0 | T: supported upgrade path. | Test controlled single-instance migrations, upgrades and recovery from failed migrations. |
| AC-NFR-014 | WP-008, WP-070 | P0 | T: component failure and redaction. | Expose structured, redacted logs, metrics, readiness/liveness and job health. |
| AC-NFR-015 | WP-003, WP-072 | P1 | I/T: accessibility audit. | Target WCAG 2.2 AA for core workflows (proposed engineering target). |
| AC-NFR-016 | WP-003, WP-074 | P0 | I/T: localisation checks. | Externalise user-facing text for internationalisation; English initial language. |
| AC-NFR-017 | WP-007, WP-013, WP-051 | P0 | T: contract tests. | Maintain versioned assessment, connector, evidence and module contracts. |
| AC-NFR-018 | WP-025, WP-030, WP-067 | P0 | T: expiry and access tests. | Enforce retention, sensitive data access, redaction and deletion policies including exports and backups. |
| AC-NFR-019 | WP-007, WP-068 | P0 | T: disconnected deployment. | Start and support local functionality without mandatory internet access; show unavailable/stale internet-dependent data. |
| AC-NFR-020 | WP-013, WP-023, WP-049 | P0 | T: replay fixtures. | Produce deterministic, explainable assessments and scoring for identical versioned inputs. |

### 3.15 — SEC

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-SEC-001 | WP-006, WP-009, WP-067 | P0 | T/I: key lifecycle. | Protect integration credentials using authenticated encryption; master key outside DB, documented rotation/recovery. |
| AC-SEC-002 | WP-006, WP-020, WP-030, WP-067 | P0 | T/I: storage and restore review. | Encrypt sensitive report data and backups; apply access controls to raw reports and evidence. |
| AC-SEC-003 | WP-006, WP-008, WP-062, WP-071 | P0 | T: seeded secret detection. | Prevent credential leakage through logs, API, browser storage, exports and diagnostic bundles. |
| AC-SEC-004 | WP-020, WP-030, WP-051, WP-060, WP-071 | P0 | T: negative fixtures and fuzzing. | Prevent XXE, unsafe YAML, archive bombs, path traversal and oversized/malformed payloads. |
| AC-SEC-005 | WP-007, WP-014, WP-031, WP-042, WP-061, WP-064, WP-071 | P0 | T: rebinding, redirect, private and metadata destination cases. | Enforce egress/SSRF controls across collectors, connectors, assessments and report rendering; validate resolved IPv4/IPv6 destinations and redirects, deny sensitive targets unless specifically authorised. |
| AC-SEC-006 | WP-005, WP-012, WP-022, WP-024, WP-052, WP-066, WP-071 | P0 | T: negative authorisation matrix. | Prevent cross-domain permission leakage across list/detail/search/export/aggregate/job and evidence paths. |
| AC-SEC-007 | WP-004, WP-005, WP-071 | P0 | T: security regression suite. | Protect sessions, CSRF, XSS, SQL injection, login throttling, token revocation and secure proxy handling. |
| AC-SEC-008 | WP-008, WP-015, WP-020, WP-041, WP-051, WP-070 | P0 | T/B: resource exhaustion fixtures. | Bound task concurrency, queue growth, retries, timeouts, regex execution, payload sizes and retention workload. |
| AC-SEC-009 | WP-001, WP-002, WP-010, WP-068, WP-071, WP-074 | P0 | I/T: pipeline and invalid signature tests. | Pin dependencies, scan source/dependencies/images, produce SBOM and sign public release artifacts; verify signatures before update. |
| AC-SEC-010 | WP-001, WP-045, WP-065, WP-074 | P0 | I: licence inventory and decision record. | Review dependency and external dataset licence/redistribution compatibility with AGPL. |
| AC-SEC-011 | WP-033, WP-071 | P0 | T: network isolation and policy retrieval. | Isolate public MTA-STS service from core database, credentials and management API; serve static policies with valid TLS. |
| AC-SEC-012 | WP-030, WP-071 | P0 | T: activation and data access tests. | Disable RUF by default and require explicit activation, restricted permissions and short configurable retention. |
| AC-SEC-013 | WP-011, WP-014, WP-040, WP-041, WP-043, WP-071 | P0 | T/I: active assessment and scope controls. | Preserve assessment scope independently of ownership, discovery and classifications; no takeover exploitation or resource claiming. |
| AC-SEC-014 | WP-001, WP-071, WP-074 | P0 | I: recorded review against revision. | Document security-sensitive changes and require explicit PO review; escalate independent expert review where warranted. |

### 3.16 — TGT

| Acceptance ID | WP / anchors | Target | Minimum verification focus | Expected outcome (requirement oracle) |
|---|---|---|---|---|
| AC-TGT-001 | WP-010, WP-074 | Cross-cutting target | Timed clean installation. | Fresh installation under 10 minutes with prerequisites and images available. |
| AC-TGT-002 | WP-019, WP-026 | Cross-cutting target | Timed onboarding. | Initial domain registration under 2 minutes excluding async checks and external changes. |
| AC-TGT-003 | WP-026, WP-070 | Cross-cutting target | Load test. | Standard dashboard p95 response under 2 seconds under defined normal load. |
| AC-TGT-004 | WP-009, WP-067, WP-072 | Cross-cutting target | Backup and recovery exercise. | Default RPO 24 hours; standard installation RTO 2 hours. |
| AC-TGT-005 | WP-020, WP-022, WP-026 | Cross-cutting target | Replay fixtures. | No duplicate DMARC message counts on reimport. |
| AC-TGT-006 | WP-010, WP-026, WP-036, WP-044, WP-054, WP-063, WP-069, WP-073, WP-074 | Cross-cutting target | PO release review. | No unresolved release-blocking security findings. |
| AC-TGT-007 | WP-007, WP-045, WP-074 | Cross-cutting target | Dependency and offline review. | Zero mandatory paid services. |

**WP-001 verification:** Apply AC-NFR-006, AC-SEC-009, AC-SEC-010 and AC-SEC-014 to the assigned scope. Discovery evidence consists of traceable proposals and bounded probe results. Package acceptance also requires recorded decisions and revision-specific evidence of approved repository and CI controls. Image scanning, artifact signing and signature-rejection evidence apply when the relevant image, release or update workflow exists. See [WP-001](BACKLOG.md#wp-001--repository-bootstrap-and-architecture-validation) and [the discovery assignment](AGENT_COORDINATION.md#coord-20261214-po-001--wp-001-architecture-discovery).

## 4. Mandatory end-to-end and adversarial scenarios

These scenario IDs supplement the requirement-level catalogue. All scenarios are initially NOT RUN. Use disposable environments; capture actual inputs, results, side effects and evidence. A failed assertion fails the scenario. Freeze fixture versions and expected values before execution.

| Scenario | Setup and execution | Pass criteria |
|---|---|---|
| SC-01 Secure deployment | Start a clean stack; attempt concurrent enrolment with invalid and valid bootstrap credentials; restart services. | Only authorised enrolment succeeds once; no default credentials, public DB/broker ports or repeated setup; configuration persists. |
| SC-02 Access isolation | Create groups A/B, a scoped analyst, auditor and service token; attempt list, detail, search, export, dashboard, job, evidence and direct-ID access to B. Revoke token and repeat. | No unauthorised data or metadata disclosed; writes denied to auditor; revoked token fails; permitted A operations succeed. |
| SC-03 Onboarding and scope | Import equivalent Unicode/canonical names, duplicate and invalid rows; discover a related external name; preview baseline and activate monitoring. | Stable canonical identity, row-level errors, explicit activation and baseline approval; discovered external target remains unauthorised. |
| SC-04 DNS history | Serve fixture MX/TXT RRsets; reorder answers and vary TTL; then alter a value; return NXDOMAIN, NODATA, SERVFAIL and timeout separately. | Semantic change identified once; TTL-only changes follow policy; historical snapshots retained; transport failures never interpreted as record absence. |
| SC-05 DNS perspectives | Resolve same name through distinct internal/public fixtures; inject bogus DNSSEC chain and then an insecure unsigned delegation. | Views remain separate; bogus, insecure, secure and indeterminate states distinct; no false validated chain. |
| SC-06 Authentication checks | Provide SPF dependency loop and excessive lookup fixtures, known DKIM valid/revoked/missing selectors, DMARC valid/invalid/missing policies and transient DNS failure. | Results match applicable normative standards; unknown selector and resolver failure do not imply confirmed missing DKIM or policy. |
| SC-07 RUA ingestion | Use synthetic report with two records of counts 10 and 25, first aligned via DKIM and second failing both alignment mechanisms. Replay identical payload via upload, IMAP and Graph; submit conflicting duplicate identity. | Total remains 35; aligned count 10, failed count 25; conflict isolated for review; authentication versus alignment distinguished; source provenance preserved. |
| SC-08 Hostile ingestion | Submit bounded lab fixtures containing malformed XML, external entity references, unsafe archive paths, excessive expansion and oversized inputs; follow with valid report. | Invalid inputs rejected or isolated; no external retrieval or file escape; resource limits respected; valid subsequent report processed. |
| SC-09 Worker recovery | Interrupt worker before and after durable result commit, restart broker and scheduler, replay jobs and simulate provider throttling. | No lost durable results or duplicate observations; recoverable job state; bounded retries/backoff and health indications; scheduler avoids duplicate dispatch. |
| SC-10 Findings lifecycle | Repeat identical failure, change severity, simulate execution error, submit verified pass, then reproduce failure; accept risk with expiry and advance clock. | One stable finding per fingerprint; error does not resolve; verified pass resolves according to policy; recurrence reopens; expired acceptance re-enters review; full audit trail. |
| SC-11 Score integrity | Use two applicable categories weighted 30 and 25 with scores 80 and 60; other categories explicitly non-applicable. Repeat calculation; then introduce stale data and accepted risk. | Weighted baseline 70.909... before approved rounding/caps; deterministic results; non-applicable excluded; stale/unknown cannot inflate score; accepted risk does not erase technical weakness. Final stale/cap behaviour follows approved scoring ADR. |
| SC-12 Egress controls | In an isolated lab simulate blocked IPv4/IPv6 ranges, redirects, rebinding, unapproved discovered targets and kill-switch changes while a job is queued. | Denied destinations receive no traffic; destination checked at connection/redirect; scope rechecked at execution; kill switch stops further active requests within approved cancellation bound; audit events retained. |
| SC-13 Sensitive report privacy | Verify default RUF disabled; activate under approved role; ingest synthetic forensic data; attempt unauthorised access and export; advance retention clock. | Opt-in required; restricted encrypted data; no sensitive contents in logs or diagnostics; retention deletes eligible data and handles backups according to policy. |
| SC-14 MTA-STS isolation | Deploy optional host separately; publish approved version and reject invalid/unauthenticated update; stop core; roll back policy. | Valid HTTPS policy remains accessible on required path; last good version preserved; no core database/API/credential access; rollback atomic; no automatic DNS write. |
| SC-15 Connector reliability | Test approved provider fixtures and authorised live test account; deny required scope, expire token, paginate, throttle and interrupt sync. | Minimum documented read permissions; actionable error and recovery; no write to infrastructure; no duplicates; mock/live evidence explicitly separated. |
| SC-16 Backup and restore | Seed domains, findings, protected credential and files; create encrypted full backup during supported activity; restore onto clean instance using documented keys; verify sample hashes and decryptability. | Consistent data/files/config; credential usable without leakage; invalid key or corrupt backup fails safely; restore duration and recovery point recorded. |
| SC-17 Upgrade and supply chain | Upgrade supported prior version with seeded data; test invalid signature, failed migration and interrupted update; execute documented recovery. | Untrusted artifact rejected before deployment; migration serialised; no partial schema treated as healthy; recovery restores compatible database/files and services. |
| SC-18 Restricted network | Start stack with internet egress denied and local DNS fixtures; exercise authentication, local assessment, data export and administration. | Core starts without paid/cloud service; local features work; unavailable/stale external data clearly indicated; no silent false PASS. |
| SC-19 Production independence | In lab observe independent SMTP/DNS service during shutdown of AEGIS core; if optional MTA-STS deployed, verify last policy independently. | Mail and DNS remain available; optional policy host remains independent of core; no inline dependency introduced. |
| SC-20 Compliance and exports | Map a versioned test control to technical evidence; add manual exception; export as scoped auditor; change mapping version. | Historical mapping and evidence remain attributable; scope honoured; no claim of certification; reports distinguish manual and automated evidence. |
| SC-21 UI and accessibility | Complete setup, domain onboarding, finding investigation and export using keyboard; test focus, labels, contrast, screen-reader semantics, light/dark and translated fixture strings. | Core flows usable without pointer; no critical accessibility blockers; applicable WCAG 2.2 AA criteria reviewed against approved target; no hardcoded user-facing strings in tested paths. |
| SC-22 Secrets and audit | Seed distinctive fake secrets; exercise connector failures, exports, diagnostics and credential rotation; inspect audit access and attempt modification through API. | Secrets absent from exposed surfaces; old key rotation handled; actor/target/time/outcome recorded; unauthorised alteration denied. |
| SC-23 DNS change governance | Record approved window and expected RRset change; introduce matching and unrelated changes during same window. | Expected change annotated; unrelated change still raises finding; no blanket suppression unless explicitly configured and audited. |
| SC-24 Intelligence and takeover evidence | Import licensed synthetic indicators and lookalike names; expire/revalidate; test dangling and ambiguous provider fingerprints. | Provenance, confidence and lifecycle maintained; uncertain findings clearly labelled; no exploitation, claiming or unauthorised active requests. |
| SC-25 Notifications and retention | Generate duplicate events across two groups and severities; apply maintenance rule; run digest and retention jobs; simulate delivery failure. | Correct scoped routing and deduplication; documented suppression; delivery status/retry; unresolved findings preserved while eligible raw observations expire. |

## 5. Performance and operational acceptance

The numeric targets below originate in REQUIREMENTS.md. They are proposed until PO approval of workload and measurement conditions; no results exist. Establish baseline tests in WP-026 and repeat at WP-070 and before stable release. Do not tune thresholds after seeing results without recording a change decision.

| Measure | Target | Measurement protocol |
|---|---|---|
| TGT-001 installation | Under 10 min | Clean supported host with prerequisites and verified images already present; measure from bootstrap start through healthy services and completed admin enrolment; record exclusions. |
| TGT-002 domain registration | Under 2 min | Time representative guided registration through saved/activated domain; exclude asynchronous assessments and external changes, record those separately. |
| TGT-003 dashboard | p95 under 2 s | Approved normal workload, authenticated role and data scope; measure browser navigation to usable data, plus API latency separately; report cold/warm runs, errors and sample count. |
| NFR-003 small footprint | 2–4 GB RAM target | Measure total stack memory, peak and steady state under approved homelab workload; document cache and host overhead separately. |
| NFR-004 enterprise workload | 1,000 managed domains | Sustained mixed DNS, report, discovery, UI and retention workload; validate correct counts, no unbounded backlog, resource usage and recovery after interruption. |
| TGT-004 RPO/RTO | 24 h / 2 h | Simulate loss at a known timestamp; recover latest usable backup to clean standard deployment; measure lost data interval and time to verified service. |
| TGT-005 report accuracy | Zero double counting | Replay duplicate and conflicting report fixture across sources and concurrent jobs; reconcile exact message counts. |
| TGT-006 security | Zero unresolved release-blocking findings | Review defect register, actual security results and approved risk decisions; no silent waiver. |
| TGT-007 dependencies | Zero mandatory paid services | Inspect required integrations, dependency inventory and restricted-network operation. |

### 5.1 Proposed workload manifest (approval required)

Use a small profile of 10 domains and an enterprise profile of 1,000 domains. Initial enterprise stress example: 50 DNS query targets/domain, six-hour base interval (200,000 base queries/day), 10 reports/domain/day, 100 records/report (1 million normalised records/day). This is an illustrative stress case, not a measured typical workload. The PO must approve representative normal and stress profiles, actual resolver perspectives, report size distribution, burst pattern, user concurrency, historical database size, retention, enabled integrations and hardware before acceptance. Use synthetic traffic against lab endpoints only.

Suggested execution: seed representative history; warm up; run sustained mixed workload for at least 24 hours or approved equivalent accelerated replay with separate real-time checks; interrupt a worker or broker; measure recovery and reconcile submitted/processed/error/duplicate counts. Repeat latency runs with fixed input and sufficient samples (proposed minimum 100 requests per measured workflow). Capture CPU, memory, storage growth, queue lag, completion rate, DB latency, p50/p95/p99, error rates and recovery time. PO must set explicit acceptable queue lag, error budget, sustained throughput, recovery duration and disk headroom before benchmark sign-off; these are not yet established requirements. An accelerated test alone does not demonstrate long-term operational stability.

## 6. Milestone release gates

Every gate requires all applicable package criteria and prior accepted functionality to pass regression. Partial delivery must be documented and approved; no gate automatically passes because a version tag exists.

| Milestone | Gate WP | Minimum scenario coverage in addition to requirement catalogue |
|---|---|---|
| v0.1 | WP-010 | SC-01, 02, 16, 18, 19 (core only), 22. Controlled migrations, CI, secure bootstrap and DEC-050 signing trust. Apply signed-artifact, SBOM and verification gates to release candidates. |
| v0.2 | WP-026 | SC-03, 04, 06–12, 15 (collectors), 19, 25 as applicable; early benchmark and exact RUA counts |
| v0.3 | WP-036 | SC-06, 08, 12–15; protocol fixtures, rollout simulation, sensitive ingestion and independent policy host |
| v0.4 | WP-044 | SC-04, 05, 12, 24 (takeover/discovery); evidence quality and authorised scope |
| v0.5 | WP-054 | SC-10, 11, 23–25; approvals, scoring, baselines, custom check validation and feed rights |
| v0.6 | WP-063 | SC-02, 15, 22, 25; identity provider and infrastructure connector test matrix |
| v0.7 | WP-069 | SC-16–18, 20–22; scheduled reports, backup destinations, offline and supported platform matrix |
| v0.8 | WP-073 | WP-070–073 evidence; full security, recovery, upgrade, performance and release artifact validation |
| v1.0 | WP-074 | All applicable AC and SC cases; all confirmed scope accepted or explicitly deferred; signed artifacts, SBOM, docs and PO approval of exact release candidate |

Where a scenario spans future functionality, execute the implemented subset now and retain explicit outstanding subcases; do not defer prerequisite controls. Full release regression must include all supported AMD64/ARM64 and IPv4/IPv6 configurations with documented test matrix, rather than assuming an image build proves runtime compatibility.

## 7. Evidence and acceptance records

Store redacted evidence in CI artifacts or a controlled repository evidence location with durable references. Never commit secrets, raw sensitive reports, unredacted diagnostics or production exports. Keep acceptance decisions in BACKLOG.md and applicable status/decision records; this file is the stable test catalogue, not a duplicate mutable status tracker.

```yaml
acceptance_id: AC-EML-007
scenario_ids: [SC-07]
work_package: WP-020
requirement_revision: pending
implementation_commit: pending
image_digests: []
environment: pending
fixture_revision: pending
commands: []
expected_assertions: []
actual_results: []
status: NOT_RUN
artifact_references: []
limitations: []
executed_by: DEV
executed_at_utc: null
po_decision: pending
po_reviewed_commit: null
po_reviewed_at_utc: null
```

This is a template, not an execution record. Verify the referenced package matches the current backlog when creating a record. Record pass/fail/skipped/not-run counts, exit codes, test output, observed side effects, environment, tool versions, fixture hashes and known limitations. For manual demonstrations, capture reproducible steps and evidence. PO reviews the actual diff and artifacts, checks relevant requirement and security gates, and records Accepted or Changes Requested with actionable findings. If the PO cannot verify evidence, record the limitation; do not manufacture independent review. Escalate material risk, scope changes or necessary independent expert review to the human project owner under AGENTS.md.

## 8. Maintenance and traceability

- Preserve requirement and acceptance identifiers; update references when work packages split.
- Record changed test oracles, threshold revisions and their rationale in DECISION_LOG.md; re-run impacted tests against the new revision.
- Treat a regression as a reopened acceptance item; keep prior results for audit.
- Before each release reconcile every requirement against its primary package, applicable cross-cutting anchors, test evidence and acceptance decision.
- Use the forthcoming DEFINITION_OF_DONE.md for general completion controls; this document defines product verification and does not replace those controls.

Initial state: 227 requirement-level acceptance entries, 25 reusable scenarios, 9 milestone gates. No tests run, no work packages accepted. Exact test implementations, standards fixtures, runner commands, approved performance thresholds and live integration environments remain to be established during development.
