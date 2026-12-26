# AEGIS — Decision Log

| Field | Value |
|---|---|
| Version | 1.0 |
| Initial baseline date | 2026-12-14 |
| Owner | Product Owner (PO) |
| Technical contributor | Developer (DEV) |
| Status | Implementation underway with revision-specific approvals |

## 1. Purpose and authority

This register records product decisions, architecture proposals, trade-offs, exceptions and outstanding approval gates. It complements [VISION.md](VISION.md), [REQUIREMENTS.md](REQUIREMENTS.md), [ROADMAP.md](ROADMAP.md), [BACKLOG.md](BACKLOG.md), [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md), [DEFINITION_OF_DONE.md](DEFINITION_OF_DONE.md) and [AGENTS.md](../AGENTS.md). Detailed technical ADRs belong in `docs/adr/`; this register indexes their status and consequences. Do not duplicate competing sources of truth.

The initial entries distinguish explicit human requirements from assistant-authored engineering recommendations. Historical entries identify their original baseline status. The PO bootstrap review and its approval are recorded in DEC-052. Historical ADR identifiers from the consolidated specification are preserved; their presence here does not imply that individual ADR files exist.

## 2. Decision lifecycle

| Status | Meaning |
|---|---|
| Confirmed | Explicit human product requirement recorded during discovery; not implementation acceptance. |
| Proposed | Candidate decision awaiting review, evidence or authority. |
| Accepted | Explicitly approved by the appropriate authority against an identifiable revision. |
| Rejected | Reviewed and declined with rationale. |
| Superseded | Replaced by a linked later decision; historical record retained. |
| Deferred | Decision postponed with an owner, deadline and stated impact. |

DEV may make routine reversible choices within approved contracts. PO approval is required for consequential architecture, shared schema, public API, security design and mandatory dependency decisions. Material scope, licensing, production dependency and risk changes require human project owner approval after PO recommendation. Destructive actions, production access, external publication and infrastructure changes require applicable human authorisation. An accepted ADR is not authorisation to execute such actions.

A proposal must include alternatives, security and maintenance consequences, evidence, validation and recovery considerations. Silence, CI success or a draft ADR is not approval. Material revisions require renewed review. Do not mark a work package Ready if a prerequisite decision is unresolved, except for explicitly approved investigation or decision-preparation work.

## 3. Confirmed product decisions

Source: requirements engineering interviews 1–3 and subsequent explicit team adjustment, as consolidated in VISION.md and REQUIREMENTS.md. The baseline date above is the register creation date, not an asserted timestamp for each historical approval.

| ID | Decision | Rationale / consequence | Status |
|---|---|---|---|
| DEC-001 | Self-hosted open-source email and DNS security posture management | Local data control and centralised monitoring; no mandatory SaaS. | Confirmed |
| DEC-002 | Homelab, SMB, enterprise, public sector and critical infrastructure audience | Progressive disclosure and scalable workers; avoid enterprise-only prerequisites. | Confirmed |
| DEC-003 | Monitoring, detection, reporting and configuration assistance; no automatic infrastructure remediation | Keep core outside production mail and DNS paths. | Confirmed |
| DEC-004 | Docker Compose, internal-first hybrid connectivity | Simple default deployment with optional public component. | Confirmed |
| DEC-005 | Single organisation with domain groups; no MSP multi-tenancy | Scoped access within one organisation. | Confirmed |
| DEC-006 | Target 1,000 managed domains and balanced small-installation resource use | Benchmark representative workloads; capacity is not yet demonstrated. | Confirmed |
| DEC-007 | AGPL-3.0 licensing | Network copyleft; exact SPDX variant requires confirmation. | Confirmed |
| DEC-008 | Balanced email and DNS MVP followed by phased releases | Deliver useful vertical slices before full scope. | Confirmed |
| DEC-009 | No AI functionality | Deterministic assessments and reporting. | Confirmed |
| DEC-010 | Read-only email/DNS infrastructure collection and manual configuration application | No RFC 2136 write operation or automatic remediation. | Confirmed |
| DEC-011 | Optional isolated MTA-STS host with export and administrator-initiated publishing | Explicit exception to production-independence principle; last policy remains served. | Confirmed |
| DEC-012 | Local MFA, OIDC/Entra ID, LDAP and SAML; granular RBAC | Preserve local emergency access and scoped evidence access. | Confirmed |
| DEC-013 | Adaptive scheduling, versioned policies and baselines | Configurable intervals, inheritance and safe limits. | Confirmed |
| DEC-014 | Deterministic scoring, separate coverage/freshness/confidence and residual risk | Accepted risks do not erase technical weaknesses. | Confirmed |
| DEC-015 | Category-specific retention and limited original report preservation | Minimise sensitive data; exact defaults subject to validation. | Confirmed |
| DEC-016 | Declarative custom checks only | No arbitrary user-supplied executable scripts. | Confirmed |
| DEC-017 | Explicit active scope, kill switch, rate limits and no takeover exploitation | Discovery never grants active authorisation. | Confirmed |
| DEC-018 | Versioned public REST API; English-first i18n; light/dark themes | Maintainable interfaces and accessible administration. | Confirmed |
| DEC-019 | Configurable approval workflows | Four-eyes controls where enabled; usable single-admin deployments. | Confirmed |
| DEC-020 | Signed releases, SBOM, offline packages and controlled host-side updates | No unattended privileged application updater. | Confirmed |
| DEC-021 | Single-instance default, future HA readiness | No mandatory HA cluster or external database/broker deployment profile. | Confirmed |
| DEC-022 | One PO and one DEV | Superseded in team size by DEC-087: one PO and up to five DEV streams. DEV owns full-stack implementation; PO reviews and accepts; escalate independent review needs. | Superseded by DEC-087 |
| DEC-023 | Guided setup, health, diagnostics, backup and restore | Routine administration through UI/API; host operations documented separately. | Confirmed |
| DEC-024 | In-app, email, Teams, Syslog and scheduled digests | Discord, Slack and generic outgoing webhooks outside confirmed scope. | Confirmed |
| DEC-025 | Versioned BSI, ISO 27001 and NIS2 evidence mappings | No claim of certification; distribution rights require review. | Confirmed |

## 4. Architecture decision register

Each row is a summary or proposed ADR scope, not a completed ADR. DEV prepares the detailed ADR and evidence; PO records acceptance where authorised. Confirmed rows capture product constraints; their implementation still requires review. Work package references use the current 74-package BACKLOG.md, not the earlier illustrative numbering.

| ADR | Topic and baseline | Status | Gate / affected WP |
|---|---|---|---|
| ADR-001 | Modular monolith with scalable workers | Accepted at design level against e9df9fdd33f5. See DEC-027 review. | WP-001 |
| ADR-002 | Docker Compose primary deployment | Confirmed | WP-002 |
| ADR-003 | Python 3.14 and Django 6.1 for bootstrap with hash-locked dependencies | Accepted for WP-001. DRF/OpenAPI adoption at WP-003. | WP-001 |
| ADR-004 | React/TypeScript/Vite frontend | Accepted for WP-003 (DEC-067) | WP-003 |
| ADR-005 | PostgreSQL 18, separated principals and pure Psycopg with Debian system libpq | Accepted for WP-002 functionality (DEC-067). | WP-002 |
| ADR-006 | Celery/Valkey/Beat; verify interoperability and durability | Proposed | WP-008 |
| ADR-007 | Unified asset inventory and typed relationships | Proposed | WP-011 |
| ADR-008 | Shared assessment engine and versioned check contract | Proposed | WP-013 |
| ADR-009 | Central findings lifecycle and stable deduplication | Confirmed | WP-017 |
| ADR-010 | Deterministic scoring and explicit coverage | Confirmed | WP-023 |
| ADR-011 | Single organisation | Confirmed | WP-005 |
| ADR-012 | Read-only infrastructure integrations | Confirmed | WP-007 |
| ADR-013 | Declarative custom checks | Confirmed | WP-051 |
| ADR-014 | Versioned REST API | Confirmed | WP-003 |
| ADR-015 | Internal-first deployment | Confirmed | WP-002 |
| ADR-016 | Isolated optional MTA-STS host | Confirmed | WP-033 |
| ADR-017 | Authenticated application-level credential encryption | Proposed | WP-006 |
| ADR-018 | Scoped RBAC and custom roles | Confirmed | WP-005 |
| ADR-019 | No unrestricted Docker socket access (AGENTS.md and NFR-010) | Confirmed constraint. Verified for WP-002 (DEC-067). | WP-002 |
| ADR-020 | No mandatory commercial services | Confirmed | WP-001 |
| ADR-021 | No AI functionality | Confirmed | WP-001 |
| ADR-022 | Category-specific retention | Confirmed | WP-025 |
| ADR-023 | Transactional outbox and idempotent event processing | Proposed | WP-015 |
| ADR-024 | Protected file storage for raw reports and evidence | Proposed | WP-009 |
| ADR-025 | English-first internationalisation | Confirmed | WP-003 |
| ADR-026 | AGPL-3.0-only (DEC-026) | Accepted by human project owner | WP-001 |
| ADR-027 | AMD64 and ARM64 releases | Confirmed | WP-002, WP-068 |
| ADR-028 | Future HA readiness | Confirmed | WP-001 |
| ADR-029 | Host-side controlled updates | Confirmed | WP-068 |
| ADR-030 | Primary policy group to resolve inheritance ambiguity | Proposed | WP-014 |
| ADR-031 | Explicit active assessment scope enforcement | Confirmed | WP-014 |
| ADR-032 | Phased release strategy | Confirmed | WP-001 |
| ADR-033 | Staged Compose deployment and controlled migrations | Accepted for WP-002 functionality (DEC-067) | WP-002 |
| ADR-034 | Local identity, enrolment, sessions, MFA, recovery and client-address policy | I1–I3c accepted in isolation. D7 proxy integration only under DEC-067. Protected routes gated. [ADR-034 r3](https://github.com/Patgart/AEGIS/blob/86eff9de9ff770cb8dff81235d1ba8d14b4cabacb67fd03ece00d3d6a4236930/docs/adr/ADR-034-local-identity-enrolment-and-sessions.md) | WP-004 / DEC-029 |

## 5. Outstanding engineering decisions and gates

These entries are Proposed and block affected implementation until resolved, not necessarily unrelated work. DEV owns proposal preparation; PO approves unless human authority is indicated. The listed evidence is the minimum expected for a decision, not a claim of completed validation.

| ID | Decision required / recommended direction | Required evidence | Before | Authority |
|---|---|---|---|---|
| DEC-028 | WP-002 migration ownership and recovery design approved. API revision 5 accepted for WP-003. Later schemas and operations require separate review. | Product migration and recovery evidence (WP-002); entity constraints and OpenAPI review (WP-003) | WP-002/003 | PO |
| DEC-029 | UI sessions, API tokens, enrolment and MFA recovery | Threat model; CSRF, revocation, bootstrap and recovery tests | WP-004 | PO |
| DEC-030 | Resource-scoped permissions and aggregation/export filtering | Permission matrix and negative isolation fixtures | WP-005 | PO |
| DEC-031 | Encryption key bootstrap, rotation and recovery | Key lifecycle ADR, rotation and restore exercises; no secrets in repository | WP-006 | PO |
| DEC-032 | Egress control, resolver trust and proxy behaviour | Destination policy, SSRF/rebinding tests, explicit internal allowlists | WP-007; expand WP-014 | PO |
| DEC-033 | Durable jobs, retries, scheduling and broker compatibility | Interruption/replay tests, reconciliation and idempotency design | WP-008/015 | PO |
| DEC-034 | Database/file backup consistency and key recovery | Fresh-instance restore, failure handling and protected key procedure | WP-009 | PO |
| DEC-035 | Asset identity, DNS view semantics and policy precedence | Canonicalisation and conflicting-group fixtures | WP-011/014 | PO |
| DEC-036 | Check versions, evidence schema and finding fingerprints | Stable identity and recurrence/resolution fixtures | WP-013/017 | PO |
| DEC-037 | Protocol standards and RUA parser/deduplication contract | Current standards review, malicious and duplicate report fixtures | WP-018/020 | PO |
| DEC-038 | Scoring weights, caps, applicability and confidence thresholds | Versioned formula with reproducible unknown/stale/critical cases | WP-023 | PO |
| DEC-039 | Retention defaults and deletion propagation | Data inventory, expiry tests and backup treatment; privacy review | WP-025 | PO |
| DEC-040 | Representative workload and initial benchmark limits | Fixtures, hardware profile, measurements and threshold rationale | WP-026 | PO |
| DEC-041 | RUF privacy and TLS-RPT processing | Opt-in privacy design, access/retention and malformed payload tests | WP-030 | PO |
| DEC-042 | DNSSEC validation trust model, including early DANE prerequisite | Trust-chain, bogus/insecure/indeterminate fixtures | WP-031; expand WP-038 | PO |
| DEC-043 | MTA-STS publication transport and recovery | Isolation, authentication, atomic publication and last-policy tests | WP-033 | PO |
| DEC-044 | Active discovery scope and quotas | Kill-switch, redirect, IPv6 and per-target scope tests | WP-041 | PO |
| DEC-045 | Intelligence sources and dataset redistribution | Provider terms, licence and privacy review, backoff and confidence design | WP-045 | PO |
| DEC-046 | Approval workflows, risk and residual scoring | Separation-of-duties tests, expiry and technical-score invariance | WP-048/049 | PO |
| DEC-047 | Declarative check language and evaluation bounds | Schema, safe parsing and regex/resource exhaustion tests | WP-051 | PO |
| DEC-048 | Enterprise identity and provider interfaces/permissions | Supported interface matrix, scoped credentials, test environments | WP-055–061 | PO |
| DEC-049 | Compliance catalogue distribution rights and mapping accuracy | Source/version/licence inventory; expert review where necessary | WP-065 | PO |
| DEC-050 | Release signing trust, offline packaging and update recovery | Verification trust model and signed artifact tests; establish before first public distribution, expand WP-068 | WP-010 or first distribution, whichever earlier | PO |
| DEC-051 | Final workload, RPO/RTO, security and accessibility thresholds | PO-approved benchmark plan and reproducible evidence | WP-070–072 | PO |

## 6. Scope exclusions and alternatives

These are scope boundaries or engineering recommendations, not fictional rejected ADRs. Revisit only through the appropriate decision authority.

| Alternative | Disposition | Rationale |
|---|---|---|
| SMTP gateway, protective DNS resolver or authoritative DNS server | Out of scope | Production availability and enforcement are not product objectives. |
| Automatic DNS changes or exploitation/resource claiming | Out of scope | Manual change control and authorised monitoring only. |
| Multi-tenant MSP architecture | Out of scope | Single organisation confirmed. |
| AI-based assessment or summaries | Out of scope | Deterministic evidence-based functionality. |
| Kubernetes, Kafka, Elasticsearch, separate graph or time-series database | Not selected for initial baseline | Additional maintenance burden without demonstrated need; reassess against benchmark evidence. |
| Mandatory distributed HA or external database/broker profiles | Not selected | Single-host default; future readiness only. |
| Arbitrary executable check scripts | Out of scope | Declarative extensions with bounded evaluation. |
| Two-developer governance | Superseded by DEC-022 | Human explicitly selected one PO and one DEV; no fictional peer reviewer. |

## 7. Decision record template

```markdown
### DEC-NNN — Title
- Status: Proposed / Accepted / Rejected / Superseded / Deferred
- Date and proposer:
- Decision authority:
- Related ADR / requirement / work package / risk IDs:
- Context and constraints:
- Options considered (including no change):
- Proposed or chosen approach:
- Rationale and trade-offs:
- Security, privacy, licensing and operational consequences:
- Migration, rollback and recovery considerations:
- Validation plan and evidence links:
- Affected documents and implementation revision:
- Approval decision, date, approver and reviewed revision:
- Conditions, owner and review deadline:
- Supersedes / superseded by:
```

For technical choices, create `docs/adr/ADR-NNN-short-title.md` using the same fields and reference it from this register. Use relative links once files exist. Never fabricate a commit hash, approver or evidence link.

## 8. Exception and deferral template

```markdown
### EXC-NNN — Exception title
- Status and decision reference:
- Affected requirements, AC/DOD/REL IDs and work packages:
- Reason and alternatives considered:
- Risk and impact:
- Compensating controls:
- Responsible owner:
- Expiry / review date and closure criteria:
- Evidence and revision:
- Approving authority and approval date:
```

No exceptions or deferred requirements are approved in this initial register. An exception cannot turn an unexecuted or failed test into a pass, waive a mandatory release blocker, or bypass legal/security/production authorisation obligations. Material risk or scope changes require human approval. Track risks in `RISK_REGISTER.md` once created; retain expired or revoked exceptions for audit.

## 9. Maintenance and handoff

1. DEV records a proposal before consequential implementation, links affected IDs, and updates its status/handoff file.
2. PO reviews actual evidence, records acceptance, rejection or requested changes against the revision, and escalates where necessary.
3. PO reconciles REQUIREMENTS, ROADMAP, BACKLOG and acceptance criteria when decisions affect them; DEV updates technical documents and tests.
4. Reassess accepted decisions when dependencies, standards, threats or workload assumptions materially change. Preserve prior entries and link replacements; never reuse IDs.
5. Update agent coordination records for actions required by the other role. Keep decisions in this log rather than relying on chat history.

## 10. Bootstrap decisions and reconciliation

### DEC-067 — Foundation acceptance and WP-004 integration (2026-12-24 UTC)

PO at 2026-12-24T11:19:24Z, tested `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4`, submitted `efe657862fc64e5b9892324ba9e69700facd73885727956d40373f9c60e6df7b`. See [PO-005](AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review). Independent decisions under DEC-066.

- **WP-003 Accepted.** ADR-004/014 and DEC-028. Accept the packaged English-first shell, browser preferences, revision 5 contract and public metadata implementation. HTTPS same-origin sessions and CSRF remain the design boundary. No approval for protected operations, identity or job activation. The recorded contract digest, hosted tests, actual route and preview evidence support this scope. Revision 6 stays draft.
- **WP-002 Accepted for functionality.** ADR-005/033, DEC-028/053/057. Accept the verified Compose, proxy, controlled migration, update and recovery behaviours. No candidate or image approval. Keep the two failing F-076 checks and both OpenSSL copies under WP-010. Require exact-build evidence, known misses and fresh scans. F-018 still belongs only to WP-075 commit and v1.0.
- **WP-004 Ready for D7 implementation only.** ADR-034 r3, DEC-029. Move the reviewed deterministic edge plan and effective proxy checks into installer and bundle integration without activating identity. This prerequisite can be verified without changing revision 5, database state or application trust decisions. Do not register protected routes until separate PO review of D7/D8, revision 6 parity and lock, recovery, migration and K1/C-15i evidence. Re-review affected WP-002/003 behaviour on new builds.
- **Readiness.** DEC-060 after each review gives 0 applicable Critical and 0 High. No speculative WP-016 issuance. No main integration, release, material risk acceptance or production action.

### DEC-099 — One API form and one permission catalogue (2026-12-26)

- **Decision (PO, applies ADR-014 and the locked contract revision 6 to all v0.1 streams; amends DEC-094 D5):** every new operation follows the existing contract. Fields, paths and query parameters are snake_case. Collections answer `{data, page}` with signed cursors. Problems use `urn:aegis:problem:<code>` as type and `application/problem+json`. A missing session is 401 `unauthenticated`.
- **Status codes:** malformed or unknown input is 400 with `errors[]`. A well-formed change that a rule refuses is 422 with its reason code. A version conflict is 412 `version-changed`, and a missing `If-Match` is 428. An unknown object and one outside the scope get the same 404. An object in the wrong state is 409.
- **Permissions:** the WP-005 catalogue is the only source of names, written in `x-aegis-permission`. A stream that needs a new one asks the PO.
- **Existing operations stay as they are.** A stream implements an operation of the locked contract as written and does not define a second one.
- **Revision 7:** the PO merges the fragments of WP-005, WP-007 and WP-008 into one additive revision. Until then no fragment is served.
- **Reason:** the interface and later clients need one form. Changing it after the first release would break clients and need a new API version.

### DEC-098 — A credential value belongs to one binding; two audit actions (2026-12-26)

- **Decision (PO, amends DEC-097 and DEC-096):** a sealed credential value belongs to exactly one binding, not to a reference. The owner in the associated data is `<full reference>#<binding id>`. Revoking a binding deletes its value in the same transaction. A new binding starts without a value, even with the same reference, so the secret must be entered again.
- **Reason:** connector, destination and header of a binding cannot change. With this rule, a secret can only go where it was entered for. Otherwise an administrator could point an existing secret at another host and read it there (F-176).
- **Attach path:** the check of connector, host, port, revocation and enabled destination happens in the same statement that reads the value.
- **Audit actions added:** `credential-value-set` (binding and key ID in the detail, never the value) and `repair-disposition-recorded` (host only). WP-006 owns the list.
- **Limit:** backups made before a revocation still hold the sealed value. A secret that may be known must be replaced at the provider.

### DEC-097 — Sealing of integration credentials (2026-12-26)

- **Decision (PO, under DEC-031, DEC-092 and the accepted ADR-036 D3 to D6):** integration credentials are sealed with AES-256-GCM from the `cryptography` package that is already pinned and shipped for the identity key ring (K1, DEC-029). This adds no dependency and no new algorithm. The code is written for isolated work only. Activation needs its integration review.
- **Rules:** a 32-byte key from the separate data ring, a random 96-bit nonce per value, and the key ID in the header. The associated data is `aegis/data/<purpose>/v1|<owner>|<key id>`, where the owner is the full credential reference. A key is never chosen by trial. The active key comes from `data_key_state` under the shared lock, and the use counter is written in the same transaction with the limits of ADR-036.
- **Interface:** `put(reference, value)` replaces a value and never returns one. There is no general `get`. Only the host's attach path may open a value, after `may_attach` has confirmed connector, destination and binding, and it passes the value straight into the fixed request header. Administration can see that a value exists, its age and its key ID.
- **Place:** one library of its own that imports neither identity code nor connector code, so that report data can use it later. WP-007 writes it, WP-006 reviews it against ADR-036, and the PO accepts it.
- **Alternatives:** reuse of the identity ring (refused in ADR-036, because a reset of identity would destroy credentials), encryption inside PostgreSQL (keys would reach the server and its logs), or an external key service (not an approved dependency).
- **Limit:** this protects a stolen database or dump. It does not protect against a compromised application process, which holds the key ring.

### DEC-095 — WP-004 acceptance, revision 6 lock and integration order (2026-12-26)

- **Status:** decided by the PO at `5cbc557c033020fdc6c4646f1652ef9d158c034d0ef64773839824f4c2f59006`, under DEC-079 and DEC-085. Evidence and limits are in [PO-036](AGENT_COORDINATION.md#coord-20261226-po-036--wp-004-accepted-revision-6-lock).
- **WP-004 is accepted** for ADM-001, ADM-002 and ADM-020 in v0.1. The standard product serves sign-in and setup on the development branch. This approves no public activation, merge to `main`, release or risk acceptance.
- **Revision 6 is locked** with the content of the reviewed draft, SHA-256 `06dbd41ed444aa7c886b52ef669a79f1c29efc576342c7859796435c85eb5c09`. Promotion to `backend/contracts/openapi/aegis-api-v1.yaml` may change only the header comments and `info.version` to `1.0.0-proposal.6`. A test proves that the rest equals the draft. Record the new digest, keep revision 5 for the compatibility test and remove the staged copy. The job operations stay in the contract but unserved until their own integration.
- **Integration order:** WP-006 audit store, then WP-005 permissions, then WP-008 jobs and WP-007 outbound connections. Each integration needs its reviewed plan, an exact head with the full matrix, and PO acceptance. This follows the migration order of the WP-005 plan.
- **Open gates:** F-076 stays with WP-010, and F-018 with the WP-075 implementation commit and v1.0.

### DEC-096 — One audit action list and the scope of the first WP-006 integration (2026-12-26)

- **Decision (PO, under DEC-030 and DEC-087):** `identity_securityevent` is the only audit store. WP-006 owns its action list. A refused attempt is written under the same action with outcome `refused`. Opposite changes keep separate actions, because the record must show whether a right was given or taken.
- **Actions added to the product list:** `role-created`, `role-changed`, `binding-added`, `binding-removed`, `group-membership-changed`, `domain-group-created`, `service-account-created`, `service-account-deactivated`, `token-issued`, `token-revoked`, `administrator-repaired` (host), `access-refused` (refused reads and refusals before a change is reached), `destination-added`, `destination-changed`, `destination-removed`, `destination-internal-authorised`, `credential-bound`, `credential-revoked`, `credential-job-summary` (system), `job-cancelled`, `schedule-changed`, and the WP-006 names for keys, retention, export and availability. `binding-changed` and `service-account-changed` have no product writer and leave the draft. A successful token list is not audited.
- **Details:** one optional `detail` column, a JSON object of at most 2 KiB with allowed keys per action. It never holds secrets, tokens, names of people or free error text. The separate `outbound_audit_event` table of WP-007 stays in isolation and is not integrated.
- **Scope:** the first WP-006 integration covers the audit migration, the maintenance role, the role check and the retention command. The data key lifecycle of ADR-036 is integrated with its first user, the WP-007 credentials.
- **Alternatives:** one table per stream (no single order of events, separate grants and retention), or few general actions (loses the direction of a change).
- **Recovery:** the migration is additive. Return to the previous release uses the dump that `aegisctl` takes before the update.

### DEC-094 — WP-005 integration decisions (2026-12-26)

- **Status:** decided by the PO on the WP-005 documents at `911976026286bc66f4bbae879b682c0a09198b9b226e879752bcea9300d8d9e9`. The API fragment is not approved yet. No integration or activation follows.
- **Approved as recommended:** D1 binding-set lock, D2 narrowing to no permission, D3 organisation scope for ungrouped domains, D4 final states in the database, D6 the second factor stays in the WP-004 session layer, D8 the WP-006 audit store in the same transaction, D10 SHA-256 digests, because tokens carry 256 random bits, D11 matrix rows before closure.
- **D5 amended:** use the `Problem` schema of the product contract with `code`. An identifier outside the editor's scope and an unknown one get the same 404, so that answers do not reveal which groups or accounts exist.
- **D7 amended:** no additional logins. The product's `aegis_app` and `aegis_migrator` take the parts of `authz_app` and `authz_migration`. The runtime role never owns the tables. The host repair keeps its separate path from ADR-018.
- **D9 amended:** measure on the CI runner with recorded plans and data size at integration. The reference host for the release claim belongs to WP-010.

### DEC-093 — Connector credentials and destination administration (2026-12-26)

- **Status:** decided by the PO on the WP-007 design documents at `2de6b30e9125583a2dfce5e0376fb7d98feb6789e70f8aafd2000e05b07fc8f5`. Design direction only. No integration, credential storage or encryption code is approved.
- **Approved as proposed:** D1 closed rule `unavailable:credential`, D2 header placement only, D5 resolver pool of four, D6 image CA bundle with an operator override, D7 stale data with the age of the last success, D8 five redirects with a check at every hop, D9 storage under ADR-036 after its model passes review.
- **D3 amended:** the allowlist lives in PostgreSQL with audit. An internal address range needs organisation scope, a fresh second factor and its own audit event (DEC-032). Loopback, link-local and metadata addresses and AEGIS's own networks can never be authorised.
- **D4 not approved:** a mandatory egress proxy is a new service, which DEC-032 does not approve and the human owner decides. v0.1 ships no real connector, so no container receives an outbound route for connectors. Before the first real connector, submit a comparison of a proxy with existing components, a separate network and host rules. No enforcement component reads the database directly.
- **D10 amended:** one event per job and credential with counts, not one per request, so that a connector cannot flood the audit record.
- **Credential binding, added:** the administrator binds a credential to one connector and to exact destinations when it is created. The host refuses a reference that belongs to another connector or destination. A change of connector settings or allowlist never redirects a credential. Values are write-only. The header name comes from a fixed list, and values with control characters are refused.

### DEC-092 — Data key lifecycle design, ADR-036 (2026-12-26)

- **Status:** ADR revision 3 at `48c7143a4c082be92b01f7988463d73ff19152b9d82f8bbdd9c96f2a3d70855c` approved by the PO as ADR-036 in direction, with the four amendments below. Encryption code stays closed until the amended ADR and its offline model pass review.
- **One source for the active key:** D3 names an `active` file and D6 a database row. The database row decides. Remove the file, or make it a checked copy that never decides.
- **Lock:** every encrypting transaction holds a shared lock on that row until it commits. The switch takes the exclusive lock, so no write with the old key can commit after `verified`.
- **Restore with retired keys:** D8 refuses a dump whose key is only in the retired archive, although D6 keeps that key for exactly this case. A restore first returns the needed archived keys to the ring for decryption only, checked against the custody record. It then compares the ID sets and creates a new active key.
- **Reset and rotation events:** `data-key-reset` is missing from the allowed actions. Name the role that writes it and `key-rotated`, because the application role may not.
- **Model:** add restored usage counts, the key switch with a late writer, restore from the retired archive and an interrupted reset.

### DEC-091 — Outbound trust and connector contract (2026-12-26)

- **Status:** Accepted by PO for isolated work under DEC-087.
- **Trust:** the outbound client requires an explicit CA bundle. This narrows DEC-032 P6, which allowed the system default. At integration the host passes the bundle of the image, or the operator's own bundle.
- **INT-001:** version 0.1 as corrected in WP-007 is the approved contract for isolated connectors. Real connectors still need the resolver pool, the credential reference design and egress enforcement from DEC-089.

### DEC-090 — PostgreSQL-only background jobs for v0.1 (2026-12-26)

- **Status:** Accepted by the human project owner, Patrick Zander, on 2026-12-26 at 14:24:55 UTC, by choosing "PostgreSQL only" on the decision card "Choose what runs AEGIS background jobs in v0.1".
- **Decision:** AEGIS runs background jobs and schedules on PostgreSQL with its own runner. No broker service, Celery, Kombu, Valkey or Celery Beat is added. This replaces the Celery/Valkey/Beat baseline in AGENTS.md, VISION.md, REQUIREMENTS.md, ROADMAP.md, the acceptance criteria and the backlog. Older discovery records keep their wording as history.
- **Basis:** the WP-008 evidence at 552c924. Killed jobs were recovered by both options at similar speed. With lease renewal and fencing, a job longer than its lease ran and committed once. An enforced queue limit held.
- **Known gaps told to the owner:** the scheduler is not built, and the runner evidence on ARM is open. ADR-035 records the design and closes these gaps before integration.
- **Unchanged:** PO review of schema, database roles and design, the integration slot, and every human-reserved decision. Reopen this decision if measured load exceeds what PostgreSQL supports within the resource targets.

### DEC-089 — Connector contract direction and binding-set lock (2026-12-26)

- **Status:** Accepted by PO for isolated work under DEC-087. No integration or activation.
- **INT-001:** the shape of version 0.1 is approved as the direction. The host builds the fetcher and holds all secrets; connectors never open sockets. The version stays a proposal until the conformance corrections in F-117 are reviewed. Requests that need credentials require a host-side reference design with WP-006 before any real connector.
- **Resolver:** a bounded resolver pool is required before any real connector is integrated. Network-level egress enforcement belongs to the integration slot holder.
- **Binding set:** one `authz.binding_set` row lock is the approved serialisation point. Role edits, group membership changes, service-account state changes, token issuance and the disposition row take it as well. WP-004 account state changes must take the same lock at integration, so that a disable cannot race a repair or a grant.

### DEC-088 — WP-006 data key lifecycle direction (DEC-031)

26 December 2026 · PO · DEV-601 at `e02409340fe87c4ed00ff2a2c4ede6568d0c6286d2615813b7eec5634348d549`. Direction only. Encryption code stays closed until the PO reviews the revised ADR with its offline model.

- **Approved in direction:** D1 separate data ring, D3 key identity and one active key, D5 redaction, D9 separation from identity. Reuse of AES-256-GCM from the installed `cryptography` package, without a new dependency or algorithm.
- **D2 amend:** specify interrupted, repeated and older-installation bootstrap with `initialising` and `established` states. Apply the lessons of F-104, F-107 and F-108. A missing installation ID or lost ring never leads to a new key over an existing record.
- **D4 amend:** 2^32 random-nonce encryptions per key is the NIST SP 800-38D limit, not "far below" it. Require rotation by 2^30 and refusal before 2^32, and show how the count stays correct across processes, crashes and restores.
- **D6 amend:** a database transaction cannot include the removal of a key file. Specify the ordering, crash points and running workers that still hold the old active key. Keep retired keys as long as any retained backup needs them.
- **D7 confirmed:** with the ring and its off-host copy lost, the data is unreadable and the feature fails closed. Add an explicit, confirmed and audited reset after which credentials are entered again.
- **D8 amend:** decide by installation and key IDs, not by which side is newer.
- **D10 confirmed:** use the WP-009 D12 custody requirements and no new service. WP-009 owns archive and delivery.
- **Residual risk R1**, a compromised application process that can read the mounted ring, is not accepted here. It goes to the human owner with the release evidence.

### DEC-087 — Parallel work packages with up to five developers

26 December 2026 · Human owner direction, Patrick Zander: "Update the governance and prompt files. We should work on more work packages in parallel. We can start up to 5 devs in parallel." Recorded by the PO.

- **Limit.** At most five developers at the same time across the whole project, normally on different packages. This is the PO's reading of the direction. It replaces the five-per-package wording in DEC-086, the one-stream default in DEC-022, DEC-060 and DEC-066, and the resulting text in AGENTS.md, VISION.md and the prompts. The other parts of those decisions remain.
- **Order.** Dependencies govern integration and acceptance. They no longer prevent isolated implementation that the PO authorises against a named revision. AGENTS.md §5 defines isolation, the integration slot, stream records and interface ownership.
- **Opened now.** WP-005, WP-006, WP-007 and WP-008 in isolation, alongside WP-004, which holds the integration slot. DEC-060 check: zero applicable open Critical or High findings. F-107 and F-108 are Medium and belong to WP-004.
- **Not opened.** WP-009 needs the installer files held by WP-004 and the quiescence contract from WP-008. WP-010 is the release gate. WP-011 onward stays closed while v0.1 packages fill the five streams. The pause on discovery beyond WP-015 remains until a stream is free and the PO opens one.
- **Unchanged.** Security, schema, contract, dependency and acceptance gates, exact-revision review, and every human-reserved decision. No merge, activation, release or accepted risk follows from this decision.

### DEC-085 — WP-004 integration and WP-005 design boundaries

26 December 2026 · PO · [PO-004](AGENT_COORDINATION.md#coord-20261226-po-004--wp-004-product-integration) at DEV-102 `baad03190606e2d1bf0ae1c6d30ec7f9e7f2aaf5ff84f4eff6ccf1624037def3`. Accept PO-003 corrections only. WP-004 continues in progress.

- Approve exactly the five DEC-084 application dispositions in deploy/security/vulnerability-dispositions.json and the .github/ci/development_scan.json diff from de48b7b. The [SQLite](https://security-tracker.debian.org/tracker/CVE-2026-159452) component exists but the reviewed PostgreSQL application has no FTS5 processing path. The [Kerberos](https://security-tracker.debian.org/tracker/CVE-2026-144715) matches are client packages without the affected server database role. Both system platforms have package, positive control, process and inventory evidence. Process samples alone would be insufficient. Reopen for changed use, image inputs, fixes or contrary evidence. Preserve raw severity, all scans and exact DEC-081 comparison. No general exemption, release clearance or accepted risk.
- Approve ADR-033/034 fresh installation preflight and interrupted-install recovery as tested. Authorise a single product integration change on the development branch. Implement the standard build, production settings, installer and proposed revision 6 contract together. The isolated candidate supports this step. Only PO review of actual product parity can lock revision 6 and approve activation under DEC-079. Revision 5 remains authoritative meanwhile. No external publication, job activation or protected business operations.
- [DEV-501](https://github.com/Patgart/AEGIS/commit/0b6fc7cee508d4137cfe7f2eff42c5822f95a77297173339c572eb04f6e5ccab) · ADR-018 design only. Confirm D1–D5 under DEC-030/032. Permit a fresh host evaluation of stale evidence by appending an installation-bound row with its own atomic audit event. Require serialization with repair, revalidate the newest row at commit and never grant from evaluation itself. Reject foreign, corrupt or missing provenance. Preserve the minimum enrolment-completed evidence needed for R15 through retention and paired restore, with restricted access and no secrets. No blanket retention exception for other audit data. Digests detect corruption, they confer no authority. Schema, roles, cross-installation recovery and implementation remain gated.

### DEC-084 — WP-004 candidate evidence and changed scan results

26 December 2026 · PO · DEV-101 at 6d5ec22cc32fb00359c762ecb4b3f408883dbabf23c502c27b9b3681b74957f9 · [PO-003](AGENT_COORDINATION.md#coord-20261226-po-003--wp-004-scan-review-and-installation-proof). Changes Requested. Keep the custody corrections, semantic case checks and isolated candidate design under DEC-083. Retain revision 5, require fresh installation and exact artifact evidence before deciding revision 6 and product activation together. No new dependency or release approval.

**DEC-081 decision.** Comparing [run 51923109814](https://github.com/Patgart/AEGIS/actions/runs/51923109814) with 51894162518 on each architecture, the raw High/Critical match counts for app-image and app-candidate each rose from 84 to 89. The five added High matches marked not-fixed are [SQLite](https://security-tracker.debian.org/tracker/CVE-2026-159452) on libsqlite3-0 3.46.1-7+deb13u2 and [Kerberos](https://security-tracker.debian.org/tracker/CVE-2026-144715) on libgssapi-krb5-2, libk5crypto3, libkrb5-3 and libkrb5support0 1.21.3-5+deb13u2. PostgreSQL rose from 157 to 163 with those five plus [ICU](https://security-tracker.debian.org/tracker/CVE-2026-137326) on libicu76 76.1-4. Caddy stayed at 58. These counts describe the archived scanner data, not current upstream fix availability.

The app uses PostgreSQL. §35 process evidence and absence of Kerberos server packages support investigating non-applicability for SQLite FTS5 processing and KDC administration. Fixture evidence alone cannot dispose of shipped library matches. Reject automatic rebasing or a severity change. Authorise a reviewable DEV proposal for precisely these five application rows per report and platform under the existing disposition mechanism, only with version-specific proof under PO-003. Carry the six official database deltas at the unchanged digest under F-018, without extending that gate beyond the WP-075 implementation commit and v1.0. Preserve F-076 for WP-010. DEV may submit the matching development-only fingerprint diff together with the proof. PO must verify it before integration. Keep strict release checks, no waiver or material risk acceptance.

### DEC-083 — WP-004 candidate integration and custody gates

PO · 2026-12-26 · DEV-100 at `f7cc9d54df1e08ed7be782ef956b0af780547114d0f82ef8fc6f52690058b316`. [Review and assignment](AGENT_COORDINATION.md#coord-20261226-po-002--wp-004-custody-corrections-and-integrated-candidate). DEC-060 applicable Critical 0, High 1 (F-103). Continue authorised WP-004 corrections only within this package. No new issuance. DEC-066 exceptions and release gates unchanged.

Retain DEC-082. Require validated custody parents on all paths and affirmative first-use evidence. Keep correction and integration in one assignment. Approve the proposed activation sequence in ui-harness.md §6 for a disposable, non-distributed candidate with the following ordering change. Prove the actual packaged candidate before locking revision 6. Keep revision 5 public and the normal build unchanged. Keep jobs and protected operations outside the approved identity draft disabled.

After the correction checks, authorise building the complete candidate profile from the reviewed identity chain through 0005 and invalidator together, including the verified read-only app mount, explicit initialisation, terminal-only setup-token wrapper over the existing enrolment service, installer-validated source configuration and browser setup and sign-in routes. Limit same-origin transport to the reviewed identity operations under /api/v1 with CSRF rotation, no external calls or browser credential persistence. Retain the CSP and no-network rule outside this boundary. Use the actual build, migration and host workflow under test without a second auth implementation or fixture bypass. No extension of the API, schema, trust model or mandatory dependencies. Reconsider public routing, revision 6 lock and release packaging together only on exact evidence. No risk exception, live operation or merge approval.

### DEC-082 — Identity custody, operator access and verification

PO · 2026-12-26 · DEV-099 at `4c5dd054659b1c806966749e3002d2dcdeea3c280dd773504f27ee0093f0fa97`. [Custody proposal](../docs/architecture/wp-004-evidence/po013/key-custody-proposal.md) reviewed under DEC-079. Approve the following amended design for implementation and verification in isolation. Keep ADR-033/034 product activation, public revision 6 and live recovery gated.

1. Approve installer-managed storage outside the database, read-only app mount and explicit creation. Reject the proposed reset mount as written. UID 10001 cannot traverse or rename entries in root-owned 0700 identity. Keep a root-only outer directory. Use a dedicated private subdirectory for the ring and same-filesystem reset siblings writable by 10001 only during the offline maintenance workflow. Bind only the live ring read-only for normal service. Keep evidence outside the writable mount. Preserve 0700/0600 reset staging required by keyring_reset.py, ensure final privacy on all creation paths and verify the actual container IDs. No broad permissions, privileged app, socket or secrets in diagnostics.
2. Approve versioned pairing with the installer capture subject to these invariants. Bind the installation, update, dump, active selector, complete key set and content digests to immutable private evidence. Matching IDs alone cannot authorise recovery. Reject missing, extra, linked, substituted or corrupt material before selection. Prove the restored database can use the ring. Never consume the evidence copy. Stage a verified copy, journal and synchronise transitions with stopped writers, resume after interruption and preserve both versions. Require a compatible record reader and explicit legacy identity-free handling. Never infer absence of identity from a missing field. Full backup stays WP-009.
3. Approve init, read-only keyring-check, explicitly confirmed offline keyring-reset and terminal-only host recover under existing D9/K1 semantics. Use installation locking, exact project and release checks, no fallback on lost keys, no automatic reset or restoration by ID. Keep outputs private. Invalidate sessions and prove re-enrolment on reset. Never restore revoked credentials silently. Document operator choice, rollback limits and conflicting in-flight operations.
4. Retain private retired and superseded material pending explicit operator disposal after backup dependency review. Inventory references without secrets and document retention, access and offline removal. No automated deletion or residual risk acceptance.

Keep real UI transport and routing in WP-004. Authorise a non-shipped integration harness against the actual identity fixture using existing dependencies, including same-origin, CSRF, MFA and recovery tests. Manual TOTP entry remains sufficient. No new QR dependency. Continue the three-group CI approach with F-100 corrections. Preserve DEC-081 and the original scan exits. No merge, release or production change.

### DEC-081 — Separate development verification from release scan results

2026-12-25 · Human owner requested the gate adjustment and integration of PR #5 after verification. PO approved the following narrow scope on base 3fcdb50, reviewed head 44268cd. [Prior run](https://github.com/Patgart/AEGIS/actions/runs/51852658849) jobs 160309121026 and 160309121033 each recorded 1,575 successful checks, four scan failures and 16 informational results. This refines DEC-080 under DEC-066. No severity, disposition, product acceptance or release decision changes.

- Only development PRs from ci/wp-004-delivery or a dedicated feature/fix branch for WP-004 to the active DEV branch may separate these results. Main, other packages, tags, scheduled and manual runs retain strict checks. No change to release tooling or the full suite. Roll back by removing the development classifier call and propagating the original suite exit code.
- Require completed teardown, exact failure accounting, valid scan database evidence, retained raw reports and SBOMs on amd64 and arm64. Compare every High/Critical report row including multiplicity with the reviewed gate output. Reproduce the baseline with development_scan.py records() on the archived 90-sbom-and-scan.log for each platform. The sorted normalised findings include severity, ID, package, version, type, fix status and disposition. Exclude only the per-build image ID from artifact comparison. Keep base, libpq, official image digests, architecture and gate summaries. Changes require fresh PO review. Never regenerate automatically.
- Report the failed application and candidate scans under F-076 for WP-010 and the PostgreSQL and Caddy failures under F-018 for WP-075 and v1.0. Preserve both OpenSSL inventories and scans. A development pass grants no release clearance. No new risk acceptance.

### DEC-080 — Continuous integration, evidence and progression

PO · 25 December 2026 · owner requested CI implementation, automated gates and progression, governance consolidation and delivery measurements. [Delivery policy](DELIVERY.md) extends DEC-077–079. The owner authorised cleanup. PR #3 closed unmerged. Three superseded branches were removed after their histories were verified on both retained branches. No main merge or publication is implied.

- Main at 666fb81. First clean candidate [PR #4](https://github.com/Patgart/AEGIS/pull/4) starts with the accepted WP-001 snapshot and the byte-identical previously reviewed scan inventory. Delivery checks added at 55e8279. [Push](https://github.com/Patgart/AEGIS/actions/runs/51848540394) and [PR](https://github.com/Patgart/AEGIS/actions/runs/51848546937) passed including the PR merge result check. Recheck after changes. Closed bootstrap work remains historically traceable. WP-002/003 extraction follows separately.
- Adopt three levels and a single reporting result. The proposed main rule adds a strict GitHub Actions status, preserving the existing PR, squash, thread resolution and history restrictions. No live rule change. Keep zero mandatory human reviews for one account. Review privileges and independent approval needs when additional accounts participate.
- CI reports timing and the live queue. Codex checks for new work hourly when available. External DEV pickup depends on its own authorised environment. Never auto-accept, merge or publish. Archive closed records once and preserve inbound references. DEV verifies the expanded matrix before closing F-100. No residual risk or product change approved.

### DEC-078 — Review branches and verification cost

PO · 2026-12-25T20:52:53Z · [PO-012](AGENT_COORDINATION.md#coord-20261225-po-012--installer-and-ci-review). Applies to AGENTS.md §5, prompts and DoD. Updates the earlier WP-001 review convention. This is governance and DEV authorisation. No workflow or repository setting changed by PO.

- At `fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27`, PRs [#2](https://github.com/Patgart/AEGIS/pull/2) and [#3](https://github.com/Patgart/AEGIS/pull/3) share claude/project-thread-phgq1p. Bases main and codex/wp-001-discovery-review differ. The former spans 383 commits and 1,525 files, the latter 377 and 1,468. Both still describe WP-001. Push and both PR events start ci and deploy. Per-ref cancellation keeps these separate. DEV-098 reports 43–47 minutes per completed deploy job, one cancellation at the 60-minute budget and 22–31 minutes for contention. Duplicate events multiply runner use. They do not explain all elapsed time.
- Transition exception. Keep #2 as the single main comparison and CI target on the existing DEV head, never merge it wholesale. Treat #3 as historical only. Preserve both until authorised disposition. Use this existing PO review branch for the pending handoff, reconcile once and retire the role-branch cycle. For the next integration prepare a clean accepted-tree candidate against current main, reconcile PO and DEV history, exclude intentional failure history and unapproved work, inventory all unique commits and verify the exact diff and required checks. Move subsequent changes to short-lived outcome branches. No implicit permission to open, edit, close, merge or delete remote records.
- Approve one main-target PR validation route with fast feedback, deduplicated full candidate coverage and explicit post-merge and release checks. Allow an equivalent verified fallback where no PR exists. Compare head and integration tree before relying on equivalent inputs. Retain distinct obligations where inputs differ. Do not rely on manual dispatch until available on the default branch. Keep required contexts reporting even when a cheap classification job selects a smaller set. See [GitHub flow](https://docs.github.com/en/get-started/using-github/github-flow), [events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) and [workflow filters](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax).
- DEV owns implementation under PO-013. Prioritise removing redundant triggers and measuring section costs. Split expensive independent scenarios only with demonstrated isolation and parity. Budget increases alone do not solve growth. No new infrastructure, privilege, untrusted cache sharing, skipped security checks or suppressed failures.

### DEC-079 — Installer recovery and activation decisions

PO · 2026-12-25T20:52:53Z · [DEV-098 proposal](https://github.com/Patgart/AEGIS/blob/fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27/docs/architecture/wp-004-evidence/po010/README.md) at `0c55722c53cdc9240e665fa5b542671179b08d8bf9d72c6ec0dddbd6bfa11974`, submitted `fcf061a26cf86423a5d58fd5a08a307d62f766932e50e390bb9df17c7005bd27`. [PO-012](AGENT_COORDINATION.md#coord-20261225-po-012--installer-and-ci-review). Changes Requested on WP-004. Apply to ADR-033 decisions 9–11 and ADR-034 D5/D7/D9. DEV records this scope in the ADRs.

1. Keep revision 5 public. Decide revision 6 lock together with activation on actual product parity, including GET session challenge compatibility. No job activation.
2. Approve ordering before finalization for verified transitions and restores. Require the complete identity chain through 0005 and invalidator together in the first identity image. No intermediate legacy release. F-099 evidence remains mandatory.
3. Keep refusing recovery into an incapable identity image. Reject installer-side substitute SQL and operator bypass.
4. Approve installer-managed custody outside the database as direction. Require concrete location, permissions, backup pairing, recovery and reset wrapper design before implementation. Retain existing K1 policy. Full backup stays WP-009.
5. Require startup refusal on contradictory trust or undeclared raw storage. Keep intentional unavailable mode distinct from bad configuration.
6. Approve installer-derived client address from validated rendering as the sole source with exact peer checks. No independent overrides.
7. Authorise isolated browser setup and sign-in against the reviewed draft using existing components. No shipped activation.
8. Accept F-098 correction for observed PostgreSQL 18 CHECK representations at this revision. Preserve sensitivity to actual schema changes. No broader equivalence assumption. Include cross-version refusal evidence in PO-013.
9. Preserve recovery from paired pre-update state, refusal on unsupported targets and forward finalization under DEC-070. Image rollback alone is insufficient.
10. DEC-078 governs runtime. RSK-023 remains open. No material risk acceptance or release. DEC-060 applicable Critical 0, High 0. Keep one stream under DEC-066/077, WP-005 implementation still lacks product identity.

### DEC-077 — Complete outcomes in one assignment

PO · 2026-12-25T17:59:28Z · Governance review of `bca5689e4dd67c9eff67f7dd88b2350c85a2682608f257831055f29a095be2f8` at the human owner's request. Applies to AGENTS.md §5, all six prompts, coordination, backlog, roadmap and DoD. No scope, security, acceptance or release exception.

The coordination index contains 29 PO assignment rows referencing WP-004 dated 20–25 December, including combined and correction rows. Five reviews on 25 December concerned DEV-093–097. Some addressed real security defects. Multiple separate assignments for proof, adoption and integration also imposed serial handoffs. These counts do not measure elapsed engineering time. DEC-060 governs issuing work but does not determine how much to include.

Default to one review of the complete ready outcome. Group authorised corrections, tests, documentation and evidence. Use explicit gates only where an approval, dependency, safety condition or independent review is necessary. A progress checkpoint alone never requires a new assignment. DEV retains routine implementation discretion. PO retains approval, scope and exact-revision acceptance. Keep one primary stream and the DEC-060/066 exceptions.

At the next two WP-004 reviews, record criteria completed and remaining, any intervening stops and their reasons. Adjust assignment size if avoidable handoffs persist or reviewability suffers. No deadline or automatic acceptance. [PO-011](AGENT_COORDINATION.md#coord-20261225-po-011--wp-004-assignment-extension) applies this immediately.

### DEC-076 — Isolated sessions and recovery ordering

PO · 2026-12-25T17:45:35Z · DEV-097 `1ec7c78940aa73355b7b459e8885b6aa4b6d514edb679c998e6fdb31df713a72`, submitted `8e47c2dda7246d190905c3b7f5f86be1f185f741617161c7e3b116191a90b63f`. [PO-009](AGENT_COORDINATION.md#coord-20261225-po-009--isolated-session-acceptance). Accept PO-008 in isolation under DEC-075 and [ADR-034 D5](https://github.com/Patgart/AEGIS/blob/8e47c2dda7246d190905c3b7f5f86be1f185f741617161c7e3b116191a90b63f/docs/adr/ADR-034-local-identity-enrolment-and-sessions.md). Explicit transactional deletion replaces signal reliance. The additive 0005 and manifest are approved for the fixture only. Close F-097. Accept the bounded 35-minute contention job budget after a 25-minute cancellation and successful handoff CI with checks retained.

Approve implementing DEC-075 P-2/P-3 in the host installer against disposable releases. Require trusted release and schema evidence for the selected target. Invalidate while quiesced after verifying the target and before finalizing its outcome or making it available. A restore can revive revoked sessions. Reject a post-start cleanup or reliance on operator memory. Preserve DEC-070–073 marker, selection, writer exclusion and forward resolution semantics. Retry before selection must be safe. Never repeat invalidation on a live, already finalized target. Preserve verified identity-free paths. Missing or contradictory evidence must fail closed.

No change to the journal format, signed contract or recovery outcome model without review. No operator activation, revision 6 lock or release. DEC-060 applicable Critical 0, High 0. DEC-066 prioritises WP-004 while WP-005 lacks an activated identity baseline.

### DEC-075 — Isolated session store adoption

PO · 2026-12-25T15:48:00Z · WP-004 · DEV-096 `2f94714b22e872af900d069b3bcf6c085fb79220e1806707f6a7b683922b0582`, submitted `39d37eba6871a082328a5cc111d28e3af735c9ae8bca73043d33741abff9c7a9`. [PO-007](AGENT_COORDINATION.md#coord-20261225-po-007--session-proof-review). [Proposal](https://github.com/Patgart/AEGIS/blob/39d37eba6871a082328a5cc111d28e3af735c9ae8bca73043d33741abff9c7a9/docs/architecture/wp-004-evidence/po006/session-store-proposal.md) under ADR-034 D5. Applies only to synchronous isolated identity and its disposable deployment.

1. P-1 approve E for Django-generated random session keys. Use the existing SHA-256 registry representation for lookup and retain framework generation, signing, expiry, rotation and concurrent deletion semantics. No raw bearer row or fallback. A keyed index would add key distribution and rotation without a demonstrated need for these random identifiers. Reject using this design for passwords or short codes. Protect payloads and backups separately.
2. P-2 invalidate all sessions during a quiesced transition. No conversion. Require fresh authentication. Rollback must prevent reuse of old state and must never silently select the raw store.
3. P-3 require invalidation on every restore before serving, including recovery from a pre-update dump. The restored-cookie positive control proves this is necessary. Fail closed on interruption or error and allow safe retry. Approve the aegisctl requirement only. Production wiring, operator recovery and rollback need separate review.
4. P-4 authorise an additive identity migration and explicit engine-aware reset and revoke in isolation only. Use the next unused migration number, preserve history and verify the manifest. Remove temporary signal reliance. No product migration, activation, K1 policy change, revision 6 lock or new dependency. DEV records this scope in ADR-034.

DEC-060 has zero applicable Critical and zero High after the scoped proof correction. DEC-066 prioritises WP-004 as the sole stream. WP-005 implementation still lacks integrated identity. No release or risk exception.

### DEC-074 — Isolated identity contract and session protection

PO · 2026-12-25T14:08:56Z · DEV-095 `cd0f49567e52fbe4b2aeffadac937b835a261d93481ddc5263272b463f2c33fb` submitted `79dcdcef996dd93f43a57bd43657351d2af31d2da7cc68911659bd7cab4d194f`. [PO-005](AGENT_COORDINATION.md#coord-20261225-po-005--isolated-identity-review). Applies to ADR-014 and ADR-034 r3 within the isolated profile. No product activation, public contract change, new dependency or material risk acceptance.

1. **D-1.** Keep 415 `unsupported-media-type` for non-empty non-JSON bodies reaching the shared media check. Declare the response, code, headers, media and example for all seven unsafe identity operations including DELETE. Preserve authentication, CSRF, unavailable and empty-body precedence. Reject remapping to 400. Remove the parity exception after updating the draft.
2. **D-2.** Use `enrol_totp` consistently with the enum and existing response. Correct draft prose and examples. No alternate spelling on the wire.
3. **D-3.** Reject raw bearer session identifiers at rest. The registry digest does not protect the separate framework table. Backup encryption remains required and cannot replace safe database storage. Prefer a digest-indexed server-side store using established framework primitives. Require an ADR-034 D5 proposal and disposable proof before adopting a backend or migration. Preserve rotation, revocation, expiry and logout. Invalidate pre-existing sessions at transition and on restore. Do not recover live sessions from a backup. No custom cryptography or new mandatory service. See [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
4. **D-4.** Reconcile design AC-33 with the fail-closed method-specific behaviour, superseding “unregistered” for the isolated profile. Without a trusted client address, credential and factor operations return 503 identity-unavailable without verifying secrets or advancing state. Session GET and protected reads return 401 even with an existing cookie. CSRF-checked sign-out remains possible (204 on valid request). Public CSRF and read-only setup state retain normal 200 or closed-setup 404 semantics. No sensitive peer data in public health. No change to product 404s or mandatory source controls.
5. **D-5.** Require installer-derived attestation from validated mode, peer and relay configuration before activation. Integrated peer, validated strict relay relay-trusted, unattested relay unavailable. Reject inconsistent settings. Fixture derivation is evidence only. No user-controlled header or override may establish trust. Production wiring requires separate review.
6. **D-6.** Require same-origin HTTPS authority including effective port. Preserve external Host at the trusted boundary, never rewrite Origin to force acceptance. Prove a real browser relay path. Non-default ports remain unverified until demonstrated. No broad trusted origins or CSRF exemptions.

DEC-060 count zero Critical and one applicable High (F-095). Continue WP-004 corrections only. DEC-073 installer acceptance remains scoped. No WP-005 implementation or release.

### DEC-073 — WP-004 edge prerequisite and isolated identity integration

PO · 2026-12-25T11:01:30Z · DEV-094 tested `4fcea0d4394b15fb6ba95550a798e13e9d55ed31fbcf891cc01dbb1a84670db5`, submitted `1a400e22f4bd289eb7162a760348b4b0ddc7ede5ddc32bd59a0b787691ea2cd5`. [PO-003](AGENT_COORDINATION.md#coord-20261225-po-003--edge-replacement-acceptance). Accept only the O1 installer and proxy prerequisite against DEC-067/070–072 and ADR-034 D7. Close F-091 and F-094. The approved IDs are immutable, changes to membership cause refusal and the operator guide requires independent authority. Preserve the final Docker removal timing limitation and recovery instructions. No waiver or claim of atomic host operations.

Authorise the next isolated WP-004 implementation under PO-004. Exercise the existing I1–I3 identity code through the actual packaged middleware, HTTPS boundary and disposable database using a test-only entry point. This provides evidence for the revision 6 decision without activating unverified identity in the product. Revision 5 remains authoritative. No new dependency, public route, production trust, schema change or contract lock.

DEC-060 after this review: zero applicable Critical or High. New scanner matches on the pinned official Caddy image remain in F-018 under WP-075. Keep raw severity and reassess. No new disposition. F-018 gates only WP-075 implementation commit acceptance/integration and v1.0. F-076 Low and application scan evidence remain with WP-010. No additional primary package or speculative discovery.

### DEC-072 — Edge replacement must protect every affected container

PO · 2026-12-25T07:43:15Z · DEV-093 tested `ea29a9aff8ca98991853c3af0c9d91b852df06cef7e172427471067ee5634e71`, submitted `3c9eae8122031ef3c655891e7b49053697d2c0f0cac680d80dde5e2b43ef8e7d`. [PO-001](AGENT_COORDINATION.md#coord-20261225-po-001--network-transition-review). WP-004 Changes Requested.

- Retain DEC-071 and the installer-managed external network design. The original name/time attribution cases now pass. Ownership of a network does not confer authority over its users. Reject selection for stop or removal from a fresh list whose members were never checked. Require an immutable set of verified installation container IDs and refusal on new or uncertain users. No forced disconnection, cleanup by name or expansion of the approved set during the operation.
- Retain DEC-070 recovery and F-092 attachment checks. Close F-093 for the bounded readiness test at this revision. Preserve those regressions on resubmission. Reconciliation requires independently verified authority, including for legacy and replaced networks.
- DEC-060 count zero Critical and one applicable High (F-091). Only WP-004 corrections continue. No trust activation, risk exception, milestone acceptance or publication.

### DEC-071 — Installation-owned Docker networks

PO · 2026-12-24T21:55:22Z · [DEV-092 proposal](https://github.com/Patgart/AEGIS/blob/6e1af60f07206d18a5ef05ecfbaed60de7fe71479073e5c7a2e05fd920f87503/docs/architecture/wp-004-evidence/o1-proxy/f091-provenance/README.md) at `807a920bcffefb55bded2796ca04f3e824c75f955daf111c0d4e1de554fdc61d`. [PO-012](AGENT_COORDINATION.md#coord-20261224-po-012--provenance-and-recovery-review). Approve **C with the amendments below** for implementation under ADR-034 D7. Retain the same host installer, Compose deployment, services, ports and trust boundary. No new service, dependency or production authorisation. F-091 remains open.

- Reject A and B. Observed Compose replacement can occur between preflight and recording regardless of command result or labels. Reject C' because it depends on an internal Compose hash. Under C the installer owns the lifecycle of backend, edge and ingress. Compose only attaches services. Validate this on old bundles too, including migration, rollback and one-off commands. Do not invoke network-managing Compose against unverified resources. Use a validated external projection without modifying signed inputs or refuse unsupported transitions safely before any change.
- Amend the proposed configuration source. [Compose external networks](https://docs.docker.com/reference/compose-file/networks/#external) cannot also carry IPAM, internal or IPv6 settings. Derive a single validated plan from trusted release policy, installer configuration and the existing allocator. Check external references and service attachments in rendered Compose, and actual driver, isolation, IPv6, IPAM, addresses and IDs against the plan in Docker. Backend and edge stay internal. Preserve both proxy modes.
- [Docker creation guidance](https://docs.docker.com/reference/cli/docker/network/create/) does not guarantee name-conflict detection. Require unambiguous exact-name lookup and returned immutable ID, expected installation and role labels, topology and endpoint checks. Fail closed on duplicates, substitutions, conflict or lost evidence. Revalidate around use and before any cleanup. No deletion by name.
- Use durable restricted local state, atomic format 2 records and a per-creation pending intent persisted before Docker mutation. A Docker-visible label is a public identifier, never a secret or sufficient authority. Bind interruption recovery to that pending operation, installation, role, expected plan and unique live match. Never accept a copied label alone. Protect state across retry, crash, restore and clone. Host administrators and Docker daemon remain trusted.
- Format 1 and legacy entries require independent installation evidence. Do not silently adopt stale IDs or infer permission to delete from use alone. Require safe refusal and documented operator reconciliation where origin is uncertain. Account for networks retained by [Compose down](https://docs.docker.com/reference/cli/docker/compose/down/). Preserve DEC-070. No risk waiver.

### DEC-070 — WP-004 network attribution and recovery after cutover

PO · 2026-12-24T19:55:45Z · DEV-091 tested `835525a223d1f69276fe75300c7190394f7942a611775426f50bb796f1aec03c`, submitted `dafa9b5b4e57e7358b829b3b92638f43f0d62625d1802f9ea7728a27538847d5`. [PO-010](AGENT_COORDINATION.md#coord-20261224-po-010--network-correction-review). Changes Requested. WP-004 belongs to v0.1 despite the v0.2 handoff label.

- Close F-092 for the effective and live attachment checks. Retain the ADR-034 D7 exact-peer design. Reject time and Compose labels as evidence of who created a network. An immutable ID identifies a resource but cannot by itself prove the original attribution. F-091 remains High. Require installation-specific evidence at creation or refusal on ambiguity, including failure paths. No approval for protected routes or application trust.
- Approve **A, resolve forward**, for an already selected release in finalization. This clarifies PO-009 item 2. Preserve the previous service on preflight refusal and existing migration gate and restore decisions before finalization. Once the marker closes, preserve its outcome, selected database and journal. Repair the cause and retry finalization with resolve. Do not report success until live checks pass. Reject B, reopening the outcome to switch back, because it could discard writes or contradict the durable marker. Availability may be interrupted. Require live failure/retry evidence under PO-011. No change to F-015 or acceptance of residual release risk.
- Approve a bounded, event-based section 37 readiness test correction. Retain failure on missing recovery, excess events or incorrect reasons. No runtime change or relaxed assertions. DEC-060 count 0 Critical, 1 applicable High. Continue corrections only.

### DEC-069 — Edge ownership and bounded job corrections (2026-12-24 UTC)

PO at 2026-12-24T16:46:58Z, submission `b56cc5ffc6454e556651b6d9662598378bdb254f51852acd11e897a5a8be769e`, [PO-008](AGENT_COORDINATION.md#coord-20261224-po-008--edge-and-job-review).

- DEV-089 `8b3555acf3b59e4b33cc29792acbab15bc1575f9ff75bb82ca62fb3e9ddd915e` — Changes Requested. Retain ADR-034 D7 exact peers, strict relay and single-source allocation. Reject inferred ownership from a Compose name and incomplete effective topology checks. Require positive installation attribution, refusal on ambiguity and verified app attachment before accepting O1. Prior WP-002 functional acceptance applies to its recorded revision only. No activation or new release decision.
- DEV-090 `670340c0a0a31fe2a620037eef2ebae8aad3232f6e8df10cb4585318c0e8340c` — Discovery reviewed. Approve reserved capacity across unfinished jobs, renewal checks, independent reconciliation and commit fencing for the model. This avoids an additional deferred state. Close F-089/090 only at that level. DEC-068 remains in force. Require measured runtime bounds and database contention evidence before relying on them.
- DEC-060 count after each review is 0 Critical and 1 applicable High (F-091). Continue only corrective work for WP-004. No new package, dependency, contract, infrastructure change or risk exception.

### DEC-068 — Durable job design (2026-12-24 UTC)

PO at 2026-12-24T11:19:24Z on DEV-088 `8b031cd1fe376072d4f98d1ecafc2b30099ae03b7c9293d69304a5d309a99ae4`. Changes Requested in offline discovery. No schema, runtime service, API amendment or dependency approved.

- J-1 prefer PostgreSQL as authoritative store with polling and optional wake-ups. Avoid additional services until benchmarks justify them. Reject broker-only authority. J-2 treat suggested thresholds as test inputs only. Size leases, renewal, concurrency, queue and rate budgets against measured contention, recovery and stop bounds. A lease does not extend assessment permission.
- J-3 accept bounded transient retries and capped jitter, never retry a confirmed adverse result as an execution error. J-4 coalesce missed slots to latest with skipped count. J-5 support 503 with Retry-After in design only, require ADR-014 compatibility review before adding a problem type.
- J-6/7 keep fenced commits, unique logical results by job and scoped deduplication key, atomic attempts, schedules and trigger outbox. Preserve WP-013 perspective evidence. Require crash, concurrency and backpressure proof on real PostgreSQL before acceptance. J-8 keep the locked 24-hour idempotency window. Ninety days is a planning value only. Prove bounded cleanup, privacy and deduplication across retention boundaries.
- J-9 defer cancellation exposure until F-029. Keep job failure separate from assessment meaning. Scope stops publish no check result and must preserve UNKNOWN assessment-stopped for coverage, never resolve findings. J-10 allow aggregate health design without sensitive labels or new routes. J-11 allow adaptive timing inside policy and rate bounds only. Prevent error storms and require full current success for reset. Test with WP-014 before implementation.

### DEC-066 — Independent package acceptance and v0.1 implementation (2026-12-24 UTC)

Human owner direction recorded by PO at 2026-12-24T08:35:03Z against governance revision `5ceb767bdcb96ca8173048d10ecc4a0ac6b0946b9713a1da7df0c22842a31dd4`. Supersedes earlier instructions coupling package acceptance to WP-002 closure, including joint WP-003 review and the F-076 prerequisite for O1 review.

- **Dependency rule.** Open WP-002 status cannot block another package's assignment, implementation, review or acceptance, directly or transitively. DOD-002 permits reliance on the reviewed development baseline. Record the exact revision and prove each relied-on behaviour. A real failure affecting a package remains a blocker for that package. Name its impact, required evidence and responsible role. Revalidate on change.
- **Functional acceptance.** Apply the approved package criteria and DoD at the reviewed revision. For WP-002, verify all deployment, migration, recovery and security work including actual SEC-009 execution. Retain the existing Low F-076 on the reviewed baseline as a separate WP-010 release obligation. A failing release scan remains FAIL. DEV tracks both OpenSSL copies, vendor fixes, SBOMs and exact-image retests on both platforms. Reassess exposure changes immediately. No suppression, other exception or residual risk acceptance.
- **Release.** WP-002 acceptance is still required for the v0.1 milestone. Keep all candidate gates including SEC-009, REL-003 and TGT-006. No package decision grants release or publication authority. F-018 still applies solely to WP-075 commit acceptance/integration and v1.0.
- **Sequence.** Review WP-003 now on its own merits and WP-002 functionality separately. Next prioritise WP-004 operator-facing integration once its specific prerequisites are verified. Then advance eligible v0.1 implementations in dependency order. DEC-060 remains the issuance rule. Keep authorised WP-014 corrections and WP-015 discovery, then pause speculative discovery beyond WP-015 until v0.1 implementation is complete. Permit targeted blocker investigation. Maintain one primary DEV stream.
- **Effect.** No package accepted by this decision. See COORD-20261224-PO-004.

### DEC-065 — Export snapshots, evidence access and policy design (2026-12-24 UTC)

PO at 2026-12-24T08:25:03Z on DEV-084–086, `87a9cf3b71f8e9c04255c2717c1829ff9b6a60d51541590da20182caa65b3f89`, [PO-001](AGENT_COORDINATION.md#coord-20261224-po-001--window-replay-and-policy-review). Design direction only. No runtime, contract or risk exception approved.

- X-1 permit a dated immutable export within retention if all released fields and anchors remain authorised now. Never silently refresh a historical export. Deny missing authority, expiry or deletion.
- A-7b use opaque, installation-local handles independent of payload for restricted viewers. Keep canonical digests internal to replay and authorised evidence views. Do not expose derived IDs in links or summaries. This avoids correlation without new key custody. Confirm A-4a/b, C3a and C2a. Preserve adverse results at low confidence when coverage is incomplete. Partial favourable evidence gives UNKNOWN. All failures give ERROR. Newer attributable invalid evidence supersedes older data. Reject and count unattributable input at ingestion. A-6a seven days is a configurable initial unverified marker, never a resolution rule.
- D-1 use explicit primary group or sole eligible group. For ambiguity use no group layer, show conflict and block new active starts until resolved. Never merge by iteration order. D-2 organisation settings.manage may tighten mandatory checks, maximum intervals and minimum severities within typed platform bounds. Restrictions never grant assessment authority. D-3 retain suppressed values and show effects before audited loosening. D-4 allow weaker local defaults only within all floors.
- D-5 require organisation scope.authorise with fresh MFA for active enablement, separate per-target authorisation and separate discovery approval. A domain manager may disable within scope. D-6 use one-second tick and ten-second hard step deadline as design targets, eleven seconds maximum to stop. Require measured worst-case evidence before activation. D-7 refuse cross-target redirects, require exact authorised HTTPS host and port throughout. D-8 use the same designated human scope.authorise authority as D-5 for per-name internal grants. Permit only approved private unicast ranges with /24 IPv4 or /64 IPv6 maximum breadth. Never override platform hard denials. Reject noncanonical or ambiguous inputs.
- D-9 stopped work yields UNKNOWN assessment-stopped, resolution failure or deadline yields ERROR. Neither resolves findings. Recheck before publishing the last result. D-10 withhold hidden group names, candidate identities and identifying source details including suppressed layers. Return a generic source or conflict to unauthorised viewers. D-11 start with absolute UTC half-open intervals. Recurrence needs a later time-zone review.
- DEC-060 after each review 0 applicable Critical and 0 High. F-018 remains exclusively WP-075 commit and v1.0. WP-015 discovery may use stubbed policy outcomes. No active work or dependent implementation authorised.

### DEC-064 — Registration, replay and release evidence (2026-12-23 UTC)

PO at 2026-12-23T22:40:27Z, DEV-081–083 at `143a6eaf5e5ddfa87761a907da842942a6a67370cd9a16e42e7ccfab9807ab00`, [PO-011](AGENT_COORDINATION.md#coord-20261223-po-011--import-replay-and-image-review). Offline design directions only.

- WP-011/012 I-3b/c and I-8. Choose uniform refusal before lookup for scoped direct registration and import, including preview and single-name creation. Require organisation-wide view and manage. Preserve scoped management of visible existing assets. This avoids revealing availability through later creation and avoids storing pending names. No review queue, reviewer role or retention period for v0.2. Supersede the review option in DEC-063. Recheck access to every released field as well as each anchor at retrieval.
- WP-013 A-1/2/3. Keep perspective records and one aggregate. Version freshness with the check, using 24 h only as the model default. Conflicting usable outcomes give UNKNOWN with low confidence. Reserve aggregate identity. Record required perspectives and coverage separately from confidence.
- A-4/6. Reject resolution on partial success. Preserve observed adverse results. With incomplete required coverage, a favourable observation alone yields an inconclusive aggregate. All execution failures give ERROR. Only a current, fully covered aggregate PASS may resolve. Prolonged uncertainty may flag an open finding as unverified. Historical and duplicate results must never change current state.
- A-5/8. Keep sorted compact UTF-8 JSON with a strictly validated bounded input subset and SHA-256 for offline fixtures. No floats or implicit coercions. Version rules and contracts, retain immutable results and replay by frozen input references including policy, asset context, evidence, versions and evaluation time. Reject unsupported requests. No canonicalisation library or wire contract approved.
- A-7. Require findings.view and separately scoped evidence.view for payloads. Limit summaries to safe metadata and assess digest correlation before API approval. Recheck every anchor, handle unavailable retained evidence explicitly.
- WP-010. Require traceability from each exact candidate and platform to source, build inputs, SBOM, scans, signature and any specific disposition. Different IDs invalidate reuse. Investigate variance before candidate review, retaining DEC-063. No additional bit-identical build gate or changed pins.
- DEC-060 after each review gives 0 applicable Critical and 0 High. F-018 remains exclusive to WP-075 commit acceptance/integration and v1.0. WP-014 policy fixtures need no running assessor. No implementation or release approved.

### DEC-063 — Image evidence, backup delivery and inventory boundaries (2026-12-23 UTC)

PO at 2026-12-23T12:28:39Z on DEV-076–080, `bcf365bfb0de7364ff58e43dee3d6f278809592dab3980c09c56dedee05cd6f5`, [PO-007](AGENT_COORDINATION.md#coord-20261223-po-007--evidence-and-import-review). Design and evidence decisions only.

- WP-002. Keep DEC-062 Low and both SEC-009 gates. The runtime snapshot supports limited exposure but cannot establish non-applicability for every path or future build. Decline R5 disposition. Defer R4 stripping because libssl remains required. Prefer R1 supported Debian fix or R2 fixed base after comparison, plus R3 fixed wheel independently. Record known misses alongside per-copy SBOM and raw scans even with a passing control. Reopen applicability on section 7 triggers. No changed pin, exception or activation.
- WP-009. Choose H for design. A signed bundle with a platform-specific age executable verified before install and use, outside PATH, supports recovery without a running app or pulling a tool container. Retain the proposed v1.3.0 reader floor and hybrid recipients, two independently held identities, no classic fallback. Test every retained archive generation on reader changes. Latest compatible pin, provenance, licences, SBOM, scans, rollback and fresh-host drills on both architectures remain prerequisites. Use 64 GiB as a configurable default ceiling only. Enforce the lesser host budget with reserve, preflight free space and enforce limits during staging. No archive may raise the limit.
- WP-011/012. Retain DEC-061 and proposed ADR-018 design boundaries. I-1 preview first, atomic default, explicit valid-only. I-2 proposed limits for modelling only, enforce before expensive processing and measure before adoption. I-4 no updates on duplicate. I-5 require view and export over every domain anchor, restrict group fields to visible groups, recheck at execution and retrieval, audit without content. I-7 CSV and versioned JSON only.
- I-3 reject bulk availability disclosure to scoped managers. Hiding IDs still permits membership inference. Model direct creation and preview only for organisation-wide view plus manage, with scoped submissions routed for authorised review or uniformly refused before lookup. Compare the same issue for single registration before API approval. No fake success. I-6 retain quoting and escaping, extend to line feeds and account for locale-sensitive prefixes. Document client limits and test both CSV paths against [OWASP guidance](https://owasp.org/www-community/attacks/CSV_Injection). No general spreadsheet safety claim.
- DEC-060 after each review gives 0 applicable Critical and 0 High. F-018 remains exclusive to WP-075 commit acceptance/integration and v1.0. Release WP-013 offline design using synthetic identities. All implementation dependencies stand.

### DEC-062 — F-076 severity override (2026-12-23 UTC)

- **Authority and scope:** The human project owner directed a Low rating for F-076. PO recorded this at 2026-12-23T09:58:24Z against `e32cba0f041d4a85f332f3126d3535f480e9050aa65a98dea23f9c6b0cb4684e`. Supersedes the High project classification and WP-012 readiness hold in the earlier DEC-056/059/060 review. Applies only to CVE-2026-120664 on the reviewed application baseline.
- **Basis:** [OpenSSL](https://openssl-library.org/news/vulnerabilities-3.5/#CVE-2026-120664) assigns Low. The reported cost depends on certificate validation continuing past errors. [Debian](https://security-tracker.debian.org/tracker/CVE-2026-120664) describes the issue as minor and postpones the trixie fix. Both Debian 3.5.10 and wheel-bundled 4.1.1 remain in scope for applicability review.
- **Effect:** F-076 is open, Low. Preserve Grype's High result for the Debian packages, original SBOMs and failed SEC-009 checks. No finding suppression, non-applicability decision, release waiver or material residual risk acceptance. DEV continues PO-002 on both architectures. Reassess upon changed advisories, components, certificate handling or new exposure evidence.
- **DEC-060:** Zero applicable open Critical and zero High. F-018 retains its WP-075 and v1.0 scope. [PO-005](AGENT_COORDINATION.md#coord-20261223-po-005--openssl-severity-and-readiness) releases independent WP-012 design only. Runtime dependencies and acceptance gates remain in force.

### DEC-031/034 — D3 age dependency approved (2026-12-23 UTC)

- **Authority:** Human project owner explicitly approved age as the AEGIS backup encryption dependency. PO recorded this at 2026-12-23T09:55:35Z against `5c435d8c07f7d99d7b0df5e46dc3c06da1c7c26784a498cb89c75bcab21aaf20`. This resolves WP-009 D3 (E1) and supersedes earlier pending entries. See [COORD-20261223-PO-004](AGENT_COORDINATION.md#coord-20261223-po-004--age-dependency-approved).
- **Scope and rationale:** Use age for encrypted full, database and configuration backups and independent recovery under ADM-008. The maintained format avoids custom archive encryption and supports recovery without a running AEGIS installation. No permanent service required.
- **Implementation decisions:** [DEV evaluation](https://github.com/Patgart/AEGIS/blob/1929cb6d658be95c5d6097cfa4773fcdb9fbf467f02e9bdcd37759ecab65e121/docs/architecture/wp-009-evidence/e1-age/README.md) used v1.4.0. Select and verify the actual pin under DEC-056. Host installation versus an on-demand tool container remains a PO design decision. Preserve Compose simplicity and an independently usable recovery path.
- **Acceptance evidence:** Verify provenance, licences, notices, SBOM, scans, amd64 and arm64 execution, reader compatibility for retained backups, failure disposal and independent restore. Document offline identity custody, redundancy, rotation and loss. D12 origin checks still apply. No implementation acceptance, risk exception or deployment authorisation.

### DEC-056/059/060 — Application image and official image gates (2026-12-23 UTC)

PO reviewed [PO-001–003](AGENT_COORDINATION.md#coord-20261223-po-001--corrections-and-asset-discovery) at `1929cb6d658be95c5d6097cfa4773fcdb9fbf467f02e9bdcd37759ecab65e121`. Retain the SEC-009 High gate as F-076 for the application image. [OpenSSL](https://openssl-library.org/news/vulnerabilities-3.5/#CVE-2026-120664) rates CVE-2026-120664 Low and lists both 3.5.10 and 4.1.1 in affected ranges. [Debian](https://security-tracker.debian.org/tracker/CVE-2026-120664) lists trixie security 3.5.10-1~deb13u1 as vulnerable with remediation postponed. Scanner severity, version match and actual exposure are separate questions. Require evidence for each copy and platform before any disposition. No suppression, exception, dependency change or risk acceptance.

After each DEV-071–075 review, 0 applicable Critical and 1 High. Hold new WP issuance including WP-012. Existing corrections and evidence work may continue. [Survey 51255324846](https://github.com/Patgart/AEGIS/actions/runs/51255324846) satisfies the 23 December recheck. Neither required official image has a passing candidate on both platforms. Keep current official Compose pins. Recheck on upstream rebuild or relevant scanner change and before WP-075. F-018 still gates only WP-075 implementation commit acceptance/integration and v1.0 release.

### DEC-029/031/034 — Isolated controls and custody (2026-12-23 UTC)

PO accepts ADR-034 D7 corrections in the isolated profile at `c88e3b941134a6751328fea65b7a39e9b6eba6bbdd94aa86d0eb6b88d2af90e0` with the fixture correction `3641d1f59934b61bfc07b0229b38cf7bd4153fd04e13b3f65ef46aaec24f2239`. Production wiring and public API remain gated. Accept DEV-073 D12 separation of duties. Operators enforce independent off-host write control. The product must check what it can observe, refuse unavailable or conflicting trust evidence and document the independent custody requirement and its verification limits. Never infer independent write control from identical content. D3 was pending at review and was subsequently resolved by COORD-20261223-PO-004.

### DEC-061 — WP-011 asset identity design (2026-12-23 UTC)

PO decisions on DEV-075 at `867db06c33c9bc20a78b7b8de34b8304fce189d464029ffc147e371c74bc8102` for offline design only. Preserve stable identity across states and separate observation, ownership and permission. No schema, library adoption, active checks or implementation approved.

- W-1/W-2 require non-transitional IDNA processing, strict validity and round-trip checks. Reject invisible format characters before mapping. Require reviewed maintained library, version, licence and conformance evidence before adoption. The synthetic codec is insufficient for production.
- W-3 require warning and explicit confirmation for mixed-script manual registration. Display Unicode and ASCII forms. Never merge by resemblance. Discovery remains unconfirmed.
- W-4 accept the four contradictory pairs in section 4.6. Defensive does not imply non-mail. W-5 use separate labels for external classification and third-party lifecycle, retaining the AST-014 external state mapping.
- W-6 approve the proposed global scope.authorise permission in design only, for organisation-wide platform and security administrator defaults, fresh second factor under R13, no service token or group grant. Require WP-005 registry and delegation review before wiring. Permission alone grants no target access. Explicit bounded authorisation and central enforcement still apply.
- W-7 organisation-level authority and audit for exclusion and lifting. Never restore revoked authority automatically. W-8 public multi-label names only in v0.2. Internal namespace support waits for AST-010. Internal classification is separate. W-9 hide archived and excluded by default. Explicit filters still enforce visibility.
- Require management authority over both the existing resource and target group. An unavailable name may convey no identity, group or lifecycle detail. Review exposure of name availability before API approval.

### DEC-029/060 — Proxy verification and readiness (2026-12-22 UTC)

PO reviewed DEV-068 at `6b671ed43d48bdda777ed982243e34f5c243f72c28eb83ebbaa90dec1e37826e`. Under [PO-024–026](AGENT_COORDINATION.md#coord-20261222-po-024--proxy-backup-and-evidence-review) approve ADR-034 D7 direction for one exact address per enabled family using AEGIS_PROXY_PEERS and AEGIS_PROXY_EDGE_SUBNETS. Require consistency with the validated allocation and no ambiguous overwrite (F-073). Approve 405 before identity checks only for methods without handlers in the isolated profile. Retain revision 5, CSRF, challenge, Allow and no-side-effect checks. Approve a process-local counter as an internal diagnostic. A bad request alone must not make service health fail. Missing or invalid trust configuration must still fail closed and be observable. Keep peer addresses out of public health responses. Require effective configuration and live verification before O1.

After each DEV-068/069/070 review there are zero applicable Critical and zero High. Release only WP-011 offline design under DEC-060. WP-004 corrections remain the sole primary implementation. WP-010 formal completion precedes WP-011 implementation. F-018 still applies only to WP-075 implementation commit acceptance/integration and v1.0 release.

### DEC-031/034 — D12 operator custody and D3 recommendation (2026-12-22 UTC)

PO reviewed DEV-069 at `010495eb196bdd2ab20dd90f50f5fe0bcac01ee84914ede0480c88d9d8674adb`. D12 approved for design. Write the operator record atomically under installer control in a restricted state directory (root 0700, file 0600). Include archive and approved recipient-policy digests, set and installation IDs, kind, creation time and release binding. Require a separately protected off-host copy with independent write control. A mutable sidecar under the archive writer's credentials cannot establish origin. Keep the decryption identity offline and separate. Require explicit selection of the expected set and refuse missing, stale or conflicting evidence. Verify origin before decrypting. Quarantine bounded output privately until successful process completion and full validation. Discard failed output. No streaming into extraction or restore. Reconcile T-8 with this custody requirement.

D3 pending human authority. Recommend [age v1.4.0](https://github.com/FiloSottile/age/releases/tag/v1.4.0) as a pinned host prerequisite only for encrypted backup and recovery. This supports recovery independently of AEGIS without a new service or custom format. DEV supplied provenance checks and amd64 synthetic evidence. Require supported reader compatibility for retained backups, arm64 execution, trusted recipient policy, version and provenance checks, inventory, notices, SBOM, scan, bounded staging and independent recovery evidence before adoption. No dependency added or installation authorised.

### DEC-056 — Development inventory G-3 (2026-12-22 UTC)

PO accepts DEV-070 G-3 investigation at `764854d5ca3974f8dc8e707e3f4a485474c126b6b1f595271933a2019759bc60` for the two locked development wheels only. Preserve the metadata parser limitation, wheel evidence and licence, NOTICE and bundled data obligations. No redistribution clearance or change to the AEGIS licence. DEC-050 remains open.

### DEC-029/056/060 — K1 correction and development scope (2026-12-22 UTC)

PO accepts DEV-066 F-069 correction and ADR-034 D4 item 7 for the tested development images at `a495f40a14dfc320d4b196248d747593d450247ed48a7d0be68f398c20591fdb` under [PO-020–023](AGENT_COORDINATION.md#coord-20261222-po-020--correction-and-inventory-review). Wheel hashes, explicit OpenSSL identifiers, native module evidence, component edge and scanner controls now support C-15i for those two builds. Rebuilds require fresh evidence. No exception, activation, distribution or release approval. Accept the inventory baseline with declared gaps tracked under WP-010.

DEC-060 after DEV-066 and again after DEV-067 gives zero applicable open Critical and zero High. Release WP-010 for offline evidence mapping only. WP-004 D7 isolated integration verification is the sole implementation. No production trust or API change. WP-009 corrections remain with DEV. F-018 still gates only WP-075 implementation commit acceptance/integration and v1.0 release.

### DEC-031/034 — Backup discovery dispositions (2026-12-22 UTC)

PO reviewed DEV-067 at `3aa33a76e16120f850cab5c2df17bdc1d496a4302b7286b1e57259f074a0ee1e`. Close F-070 in discovery. Section 10 remains proposed pending F-071/072, dependency choice, WP-008 quiescence, O1 paths and final design review.

- D3 prefer investigating the maintained [age implementation](https://github.com/FiloSottile/age) for independent recovery without custom framing. Do not approve the custom E2 format or add a dependency. Bring one concrete version, provenance, licences, resource and support assessment for human production dependency approval. Confirm sender provenance independently of recipient encryption.
- D10 reject full-only scope. ADM-008 explicitly requires full, database and configuration backups in v0.1. Full is the default for fresh recovery. Document partial recovery prerequisites and refuse inconsistent pairings.
- D11 accept consistency metadata inside the authenticated set. Capture actual lock and quiescence evidence before and through capture. Independently establish trusted origin and expected set identity from protected operator records before restore. An archive cannot vouch for itself. No separate signing service mandated. Verify target state before cutover.

### DEC-029/056/060 — K1 runtime and assignment gate (2026-12-22 UTC)

PO reviewed DEV-064 at `c352f895b8896ee57d1feb0680b34a366091a08d0079820d32296678c1d49b73`. Admit the reviewed cryptography 51.0.1 (Apache-2.0 OR BSD-3-Clause), cffi 2.1.1 (MIT-0), pycparser 3.12 and bundled OpenSSL 4.1.1 notices for this DR-19 closure only. Upstream terms and notice obligations remain. No blanket licence exception or AEGIS licence change. Build inventory plus runtime observation addresses the static copy that OS patching misses. DEV owns wheel refresh and revalidation on advisories or rebuild. Accept per-platform image configuration ID scope and limiting libpq5 dispositions to added Debian packages. This keeps generic OpenSSL outside that exception. No vulnerability disposition granted. WP-010 must bind evidence to signed distributed digests. F-069 blocks C-15i and O1. DEC-060 holds WP-010 with one applicable High.

### DEC-031/034 — Backup discovery decisions (2026-12-22 UTC)

PO reviewed DEV-065 at `f6e2a1e5c3e207629197a90886a47505af2eb4259913b6124d3a97958643fd92`. Design direction only under [PO-016–018](AGENT_COORDINATION.md#coord-20261222-po-016--image-and-backup-review).

- D1/D2 use a maintenance window covering all writers, workers, proxy state and host mutations. Use the pinned Compose database client for custom dump and restore. Avoid another installed client. Reconstruct and verify cluster roles and grants separately.
- D3 remains open. Reject E3 alone because ADM-008 requires encrypted archives. Compare maintained authenticated archive tooling (E1) with E2 using existing K1, including provenance, recovery, bounded resource use and independent review needs. No new dependency or cryptographic design approved. Seek human approval before adopting any new production dependency.
- D4/D5 default to one authenticated encrypted full set including key material and Caddy state to preserve CA continuity. Keep decryption credentials independently recoverable off host. Bind recipient policy and membership. Split custody optional only with verified pairing. Restrict access as for all included secrets.
- D6 revoke restored sessions and invalidate outstanding enrolment and recovery authority before access. D7 refuse missing keys. Keep operator reset separate, no restore bypass.
- D8 retain restricted retired rings until explicit audited disposal after proving retained backup recoverability. D9 operator controls retention and off-host copies. Record outcomes, no automatic deletion. WP-008 quiescence, O1 paths, F-070 and explicit design approval precede implementation.

### DEC-029/033 — Isolated recovery and logging corrections (2026-12-22 UTC)

PO accepts DEV-061 F-064 at `17a2af3fb3ea7cfb2397007233caea541b3ff564b8d6c8f824513d8ce771afcc` and DEV-062 F-065 at `d4d3d4b4af564d910b123b95849b2e1fbc4430046372972029999a4a716ba29d` within [PO-013 through PO-015](AGENT_COORDINATION.md#coord-20261222-po-013--correction-review-and-readiness). Accept ADR-034 D9 exit 4 for declaration recorded with credentials unchanged. Keep exit 3 for uncertain commit and 5 for committed activation failure. Repeat only the named declaration to continue. Preserve previous marker and lost record together while restart depends on them. Retain retired rings separately with restricted access until replacement verification, dependency and backup review, and explicit audited operator disposal. No automatic deletion or disposal implementation approved. I3c accepted in isolation. Approve only DR-19 runtime packaging and C-15i verification before further O1 decisions. Keep structured access events, readiness change logging and negative canaries mandatory. Document trusted application templates under M-5.

### DEC-030/032 — Design evidence corrections (2026-12-22 UTC)

PO accepts DEV-063 F-066–068 at `8ae817b9dc36f80a6313f7ae460a17d9649066763363e9761d3360ee4123f465` as design evidence. For ADR-018 choose a protected, versioned R15 migration disposition row linked to evidence and installation. This keeps it consistent with the restored database. Require explicit provenance and integrity checks, restricted writes, fail-closed missing or stale disposition and locked target and binding revalidation. No caller-supplied disposition or host file as authority. No schema or runtime approval.

Keep one monotonic outbound deadline. Require a bounded shared resolver pool and bounded admission for product design. Timed-out work must occupy capacity until it ends, with saturation reported as unavailable. Test exhaustion, recovery and shutdown. No per-request abandoned threads in production. Require verified CA and route/sink controls in isolated fixtures. Public ACME policy and connector implementation remain gated.

### DEC-060 — Readiness after DEV-061–063 (2026-12-22 UTC)

F-064 closure removes the applicable High hold. Zero applicable Critical or High after each review. Release WP-009 discovery only under [PO-013 through PO-015](AGENT_COORDINATION.md#coord-20261222-po-013--correction-review-and-readiness). WP-004 image verification is the sole implementation. No release, residual risk acceptance or change to WP-075.

### DEC-029 — Pending activation (2026-12-22 UTC)

PO closes F-060/061 at [DEV-059](https://github.com/Patgart/AEGIS/commit/36f6938449889a86907ea80dd303f948d701156ab513680cb9cf382d3d95aeee) for the isolated profile. Retain the named loss flag plus typed installation ID on a trusted terminal. No second operator required. Show the attempt and consequences before confirmation. Preserve the lost record through replacement and backup review, then allow explicit audited operator disposal under a documented retention policy. No automatic removal on success. F-065 requires truthful partial-failure outcomes before I3c acceptance. See [PO-011 and PO-012](AGENT_COORDINATION.md#coord-20261222-po-011--reset-and-foundation-review).

### DEC-030 — Host repair and event integrity (2026-12-22 UTC)

PO reviews [DEV-060](https://github.com/Patgart/AEGIS/commit/38ff4f3de4d8b5d12c0daa9636534baff64234976157c0e4fba93bd3946b54d2). Require a recorded R15 disposition and current locked proof of zero bound administrators. Reject granting to inactive or pending re-enrolment targets. Recover first, then revalidate stable identity and active unrestricted state under lock. A restricted bound administrator still prevents repair. Approve proposed repair success and refusal actions in concept only. No schema or runtime approval.

Keep separate application, host and NOLOGIN retention roles. Use existing AEGIS names where possible, proof names are disposable. Restrict host issuance, recovery, reset, repair and maintenance actions to their authorised writers. Reject currval comparison as sole proof of origin. Require column grants excluding explicit IDs and trusted enrolment provenance before any migration. No reliance on caller-supplied open attempts without authoritative reconciliation. Preserve ambiguity. Minimise expired client addresses without changing evidence fields through a narrowly authorised procedure. Require an atomic counts-only retention summary. No production grants, retention changes or DEC-031 approval.

### DEC-032 — Local outbound proof (2026-12-22 UTC)

PO supports P1–P9 as design objectives, standard library first, pending F-067/068. Only designated organisation administrators with fresh MFA and audit may grant narrowly scoped per-name internal CIDRs. No blanket sensitive-destination exceptions or implicit assessment authority. Prefer explicitly configured filtering proxy for public ACME discovery over automatic host firewall modification. Require proof for follow-up hosts, TLS and isolation. No mandatory service approved. Prefer OCSP stapling off for restricted files mode to prevent undeclared connections, subject to verified certificate compatibility and refusal of incompatible configurations. No Caddy change authorised here.

### DEC-033 — Operational logging and health boundaries (2026-12-22 UTC)

PO approves an allowlist of bounded structured JSON fields for F-064. Use event, time, severity, status, duration and a server-generated correlation ID where available. Exclude raw request line, paths, query, headers, bodies, untrusted IDs and exception text. Prefer suppressing unsafe duplicate access output. Record readiness state changes with bounded reason classes. Keep minimal probes private. Prefer authenticated operator detail and host diagnostics, private opt-in metrics with bounded labels. Defer runner, Celery/Valkey adoption and new ports until compatibility, durability and operational evidence. No new service approval.

DEC-060 after DEV-060: one applicable High, no Critical. Correct existing work under [PO-011 and PO-012](AGENT_COORDINATION.md#coord-20261222-po-011--reset-and-foundation-review). No new package, integration or release approval.

### DEC-029 — DEV-057 isolated correction decisions (2026-12-22 UTC)

PO approves [DEV-057](https://github.com/Patgart/AEGIS/commit/bad4a74be8fda025f09412f4a6c455c4488ad0d4fdd1758bfa6ef3e2783793cc) exit 5 stages and distinction between pre-rename and unconfirmed activation. A transient injected read-back failure alone does not establish restart safety. Require continuing failure across processes and exact transaction records under [PO-008 through PO-010](AGENT_COORDINATION.md#coord-20261222-po-008--reset-corrections-and-design-review). Approve 503 identity-unavailable for failed audit at password verification in draft revision 6. Keep revision 5 authoritative. Close F-062 and F-063 in reviewed scope only.

### DEC-030 — Provenance and audit controls (2026-12-22 UTC)

PO reviewed [DEV-058](https://github.com/Patgart/AEGIS/commit/9d06af845b328dc820ebdf5983a4f68a0835a5ba984e6adf87eb0fec6a46294b). Keep E1–E7 including equal times for the current single-time writer. Equality is a consistency check. Historical trust requires separate verification before migration. Distinguish no proven administrator from a restricted one. Never grant via ordinary recovery. Require separate repair design.

Prefer additive typed actor and subject columns with constraints, retain existing id ordering, omit duplicate sequence absent demonstrated need. Preserve populated fields on rollback or fix forward. Accept host login UID as a source when trusted and available, explicit unknown otherwise. No asserted environment identity. Retain identity-unavailable for state transitions with a recovery counterpart. For ordinary denied reads test one sanitised sample per principal per minute with an installation cap of 60/minute and bounded anonymous bucket. Count all denials. Do not sample required administrative events.

Approve direction for removing app mutation privileges and isolating maintenance behind a NOLOGIN role. Require explicit public execute denial, safe fixed search path, narrow owner and no direct table deletion. INSERT still permits forged evidence. Prove trusted marker and enrolment writes and sequence protection before reliance. Pin newest reset, open attempts and all relevant enrolment evidence until migration disposition. Retention must never turn ambiguity into a grant. Minimise retained personal fields. Review retention and restore proof before schema approval. DEC-031 remains open.

### DEC-032 — Outbound inventory direction (2026-12-22 UTC)

PO reviewed DEV-058. Require central application allowlisting with address validation at connection and every redirect, plus enforceable network isolation. Include Caddy egress under ADM-022, distinguish operator host pulls. Inventory ACME follow-up destinations and certificate status traffic. Proxy resolution cannot bypass policy. Prefer existing infrastructure. No mandatory egress service or new client approved. Compare standard library and maintained alternatives against local fixtures before selection.

### DEV-058 — Secret scan and readiness (2026-12-22 UTC)

PO inspected commit 8784248 R15 real-event test line 54. The reported expression constructs a disposable synthetic password with fresh random bytes at runtime. Accept only the exact historical fingerprint added at 9d06af8. No general exclusion. 51024472694 belongs to 5ee3cf7, a descendant of 8784248. Require successful scan before push. DEC-060 gives zero applicable Critical/High across both handoffs. Release independent work under [PO-008 through PO-010](AGENT_COORDINATION.md#coord-20261222-po-008--reset-corrections-and-design-review). F-018 scope unchanged.

### DEC-029 — Isolated recovery review (2026-12-22 UTC)

PO reviewed ADR-034 D9/D10 at [DEV-054](https://github.com/Patgart/AEGIS/commit/1ab71dc21e0f84c11e4923c0a1d093cd980c63fe56fbd4a5b9fd85d265681e50). F-058 closed. Migration 0004 and guard retained. Changes Requested for reset and audit under [PO-005 through PO-007](AGENT_COORDINATION.md#coord-20261222-po-005--recovery-and-audit-review). Accept no-other-client check as an isolated preflight only. A connection snapshot cannot prevent a new arrival. Require stopped services and exclusion through activation in O1. Require installation ID when installed, database name/OID only for isolated tests. Keep exit 5 for committed but incomplete or unverified activation with precise stage reporting. Preserve newest completed reset by insertion ID across retention and restore. Refuse uncertain cleanup. No implementation acceptance of I3c or exposure.

### DEC-030 — F-059 closure and audit principals (2026-12-22 UTC)

PO approves [ADR-018 revision 2](https://github.com/Patgart/AEGIS/blob/c40515f441807ea2fc9968905465256076226bb31993d85868323800eafca234/docs/adr/ADR-018-scoped-rbac-and-service-accounts.md) for design only. R11–14 now require named group authority, atomic holder validation, fresh second factor and bounded reissue. R15 requires positive prior administrator proof while preserving restrictions. Reject using host-recovery-completed alone. Both paths in recovery.commit emit the same action and account/session target without a creation flag. Enrolment completion with matching account actor and trustworthy unsuperseded provenance is eligible. Missing or ambiguous evidence means unbound and reported. Review actual mapping, historic integrity and loss of all administrators before migration. No implicit grant via recovery.

PO disposition of [DEV-056](https://github.com/Patgart/AEGIS/blob/c40515f441807ea2fc9968905465256076226bb31993d85868323800eafca234/docs/architecture/WP-006-audit-inventory.md) for design:

- P1 retain host as actor kind with trusted local invoker or installer identity where available. Distinguish shared/unknown operators explicitly. No self-asserted environment identity.
- P2 require typed principal kind plus stable identifier to avoid collisions. No token material. P3 retain anonymous before authentication, no guessed account attribution.
- P4 prefer additive evolution preserving history and reset references. Require comparison and review of schema, rollback, access and restricted alteration before implementation. Existing application DML is insufficient. Resolve G2/G8 before operator exposure. DEC-031 remains open.
- DEC-060 after all three handoffs gives zero applicable Critical and zero High. [PO-005 through PO-007](AGENT_COORDINATION.md#coord-20261222-po-005--recovery-and-audit-review) releases only isolated corrections and independent design/inventory. No risk exception.

### DEC-029 — I3c discovery decision (2026-12-22 UTC)

PO approves [DEV-053](https://github.com/Patgart/AEGIS/commit/9616a7a305c75f216d4acacc1ccafdee982888509f6fd5253bdc76b2543b99c4) ADR-034 D9 direction for isolated implementation under [PO review and assignments](AGENT_COORDINATION.md#coord-20261222-po-001--identity-recovery-and-permission-review). Prefer matched restore. For confirmed loss only, require exclusive maintenance, verified host terminal and installation confirmation, refuse usable rings. Stage and sync before a single account-ordered database transaction revoking all factors, contexts and sessions, advancing versions and requiring re-enrolment. Activate afterwards so a failed transaction preserves the old installation. Reconcile unknown commit before retry. Permit identity.0004_keyring_reset_events for completed/aborted constraint expansion only. Completed denotes DB commit, never proof of activation. Fix forward once events exist.

Require keyring-reset-incomplete at recovery preparation and commit until the intended active key is verified. Protect the current marker from pruning and ambiguous wall-clock ordering. Validate staged identity, ownership, permissions and contents before activation, not just file existence as in the probe. Refuse ambiguous states without further mutation. Resume activation once. Quarantine retired keys with restricted access pending explicit operator removal after backup review. No automatic purge or indefinite retention policy. Approve bounded Ctrl-C correction before O1. Require separate review for any durable marker schema change. O1, C-15i, real deployment and specialist gates unchanged.

### DEC-030 — Scoped permissions design review (2026-12-22 UTC)

PO reviews [DEV-052](https://github.com/Patgart/AEGIS/commit/c9407f92acd02a878cf93e38ae07ef50063333f21fddf1c65d85ffc11e0d4b03). ADR-018 remains Proposed pending F-059. Confirm code-defined permissions, immutable built-ins, default deny, one policy service, capability before visibility (403/404), query filtering before counts, reauthorisation at execution and retrieval. Keep short-lived scoped opaque service credentials, digest-only storage, one-time display, redaction, expiry and next-request revocation. No blanket promotion of local accounts. Prove prior administrator status and preserve restrictions before any migration. No schema, bearer contract or runtime approval.

- **a/i:** All anchors must be covered for the same permission. Allow multiple groups by union, deduplicate results. Partial views could disclose unrelated domains.
- **b/c:** Host-only audited repair only when no administrator remains, separate D9-grade proposal before implementation. Never grant via ordinary recovery. Require fresh second factor within 15 minutes for issuance and role/binding changes.
- **d/e:** Separate additive revision after identity revision 6 locks. Bounded denial metrics and sampled sanitised events for ordinary reads. Fully audit administrative and credential actions including refusals.
- **f/g:** Measure list and aggregate p95 separately against provisional 300 ms target at 1,000 domains, 20 groups and 100,000 findings with documented hardware, load and plans. Review misses before acceptance. Defer RLS pending WP-008 worker context evidence to avoid competing enforcement paths.
- **h:** Reject delegation beyond issuer permissions and explicit scope, including token replacement. Revalidate all holders on role edit. Service subset remains mandatory.
- **DEC-060:** Zero applicable Critical/High across both reviews. [PO review and assignments](AGENT_COORDINATION.md#coord-20261222-po-001--identity-recovery-and-permission-review) releases isolated I3c, WP-005 corrections and independent WP-006 inventory only. All acceptance and F-018 boundaries retained.

### DEC-029 — WP-004 I3b acceptance and O1 proxy direction (2026-12-21 UTC)

- **PO decision on [DEV-051](https://github.com/Patgart/AEGIS/blob/00048153e913e4b7d7665a5c5f245cb5c8cdf60e22433e321a63f2633792c590/docs/architecture/wp-004-evidence/i3b/corrections/README.md), tested `4150fff9a53bbea83ca5900a39ef4789e98b100f1c46c1e2b118479b069bfae4`, submitted `00048153e913e4b7d7665a5c5f245cb5c8cdf60e22433e321a63f2633792c590`.** Accept isolated I3b and close F-056/F-057 under [COORD-20261221-PO-012](AGENT_COORDINATION.md#coord-20261221-po-012--wp-004-i3b-acceptance-and-key-ring-reset-discovery). Accept the value-level denial evidence. WP-004 remains in progress.
- **ADR-034 D5/D8:** Activity means use of a valid session at the required level after applicable CSRF, body and source checks. Accept a later throttle or incorrect confirmation code as activity for that already authorised caller. This grants no additional capability and never moves absolute expiry. Make this distinction explicit in comments and tests before O1.
- **D7 design:** Select a dedicated installer-managed Caddy address per enabled address family on the private edge network for O1. Require exact immediate-peer comparison and a common validated configuration. Do not trust a subnet or substitute peer for client. Demonstrate collision handling, stable allocation through restarts and upgrades, no indirect backend access and compatible health checks before exposure. Defer the extra shared socket or certificate lifecycle. Require the effective adapted Caddy configuration guard and a controlled live overwrite check as proposed, including every upstream path, strict relay settings and negative controls. A genuine peer alone cannot prevent N2. Preserve locked revision 5 responses. No product wiring or public contract change approved.
- **DEC-060:** Zero applicable open Critical and zero High. F-018 remains exclusively WP-075/v1.0. WP-005 design is the next priority under PO-009, independent of key reset implementation. WP-005 runtime still depends on WP-004 and PO design review. WP-006 depends on WP-005. Permit bounded I3c discovery only before a separate reset design decision.

### DEC-029 — WP-004 I3b boundary review (2026-12-21 UTC)

- **PO review of [DEV-050](https://github.com/Patgart/AEGIS/blob/c9cd185e892d1a709a75f15dd74690f17dbbb12bda4a8c3674a8ecf62c23ec1d/docs/architecture/wp-004-evidence/i3b/README.md), tested `1e007f2013d10ba8ca7c2775477c75a305c8a6bff68be692574b6c9daec1db91`, submitted `c9cd185e892d1a709a75f15dd74690f17dbbb12bda4a8c3674a8ecf62c23ec1d`.** Changes Requested under [COORD-20261221-PO-011](AGENT_COORDINATION.md#coord-20261221-po-011--wp-004-source-policy-corrections). Accept the I3a expired-status follow-up. ADR-034 D7/D8 dispositions for the internal profile follow.
- **(a) Proxy trust.** Require backend verification of the immediate Caddy peer before O1 exposure, alongside network isolation and mandatory header replacement. Peer verification alone cannot detect a missing overwrite on genuine Caddy traffic (N2). Require a validated effective proxy configuration and a regression that rejects the broken configuration. DEV to propose a stable Compose-compatible peer identity before product wiring. Do not trust the entire shared network or substitute the peer for the client.
- **(b) Operation semantics.** Preserve revision 5 session 401 on source refusal and retain CSRF-protected logout. Permit CSRF bootstrap and coarse setup state while unattested, without granting authority. Retain fixed 503 for disabled credential operations. Missing or ambiguous address evidence must fail closed on session and enrolment operations even without a configured admin allowlist. Denial must never refresh idle time.
- **(c–e)** Approve relay CIDR validation in the app as a cross-check, generated from the same validated input as Caddy. Approve explicit degraded identity readiness without failing an otherwise healthy service for deliberately unattested relay mode. Keep genuine readiness failures intact. Approve deployment check plus mandatory WSGI startup validation independently of migrations and host recovery.
- **DEC-060:** Zero applicable Critical and zero High. F-056/F-057 Medium remain DEV-owned under PO-011. WP-005 design under PO-009 stays Ready independently. WP-005 implementation requires WP-004 and design review. WP-006 depends on WP-005. F-018 gates only WP-075 implementation commit acceptance/integration and v1.0.

### DEC-029 — WP-004 I3a acceptance and internal source policy (2026-12-21 UTC)

- **PO review of [DEV-049](https://github.com/Patgart/AEGIS/blob/7c7ab9375769385023eec11557d6a63403172f8b0200b28e5d82e19cbb4a51c6/docs/architecture/wp-004-evidence/i3a/corrections-2/README.md), tested `9e2abc18e0e711f7461921cec229a8749e6dc83d863d4daf361f4343e773491d`, submitted `7c7ab9375769385023eec11557d6a63403172f8b0200b28e5d82e19cbb4a51c6`.** Accept isolated host recovery I3a, including affected I2 sign-in paths. Close F-053/F-055 under [COORD-20261221-PO-010](AGENT_COORDINATION.md#coord-20261221-po-010--wp-004-internal-client-address-and-source-policy). No operator or package acceptance.
- **ADR-034 D9/D10:** Approve exit 4 for superseded credentials, the non-secret attempt.xid.version reference and 30 seconds as the polling budget. An atomic completion event specific to the attempt and account remains positive evidence when transaction status ages out. Without either status or matching evidence return unknown. Only a settled rollback can establish no change after an uncertain commit. Limit checks to the originating database history. Bound connection and query delays and prove restore behaviour before O1.
- **D7/D8:** Authorise I3b in isolation. Resolve design AC-33 versus §6/C-12a by keeping identity handlers disabled for unattested relay mode. Unavailable identity entry points may return a fixed 503 identity-unavailable without invoking handlers. Existing protected operations retain 401 without authentication. Report the reason through readiness. Invalid or unknown enabled-mode configuration fails startup. No revision 5 change.
- **DEC-060:** Zero applicable Critical and zero High. F-018 remains exclusively WP-075/v1.0. WP-005 design stays Ready under PO-009, independently of proxy wiring. Its implementation depends on WP-004 and PO review. WP-006 depends on WP-005. No additional implementation stream.

### DEC-060 — Readiness after any review outcome (2026-12-21 UTC)

Evaluate DEC-060 after every review, including Changes Requested and Blocked. With zero applicable open Critical or High findings, the PO may mark the next package Ready and assign it without waiting for prior package acceptance. Medium and Low findings stay with their owner and verification plan. Limit the assignment to work whose dependencies and approvals are satisfied. The human owner reaffirmed the severity threshold. A prior Changes Requested status alone cannot hold the queue. Where a dependency is incomplete, record why the authorised scope can proceed independently. Acceptance, security controls, integration and publication retain their own gates.

At DEV-048, zero applicable Critical and zero applicable High findings remain. F-018 remains High solely for WP-075 implementation commit acceptance/integration and v1.0 release. F-053 and F-055 are Medium and remain DEV corrections under PO-008. Release WP-005 for design under [COORD-20261221-PO-009](AGENT_COORDINATION.md#coord-20261221-po-009--wp-005-design-assignment). The reviewed I1/I2 identity model is sufficient to specify permissions and service-account boundaries. Recovery outcomes and locking remain outside this design dependency. No WP-004 acceptance or protected implementation approval.

### DEC-029 — WP-004 recovery corrections (2026-12-21 UTC)

- **PO review of [DEV-048](https://github.com/Patgart/AEGIS/blob/14184cf30c40c2901a65e2ba3288994ac0f166978d95930f0be79a9fded7b26b/docs/architecture/wp-004-evidence/i3a/corrections/README.md), tested `15b53b43e23c5138dfd29ea99d6b10f79a872e7ad3352f52355aaa49f1c3de1f`, submitted `14184cf30c40c2901a65e2ba3288994ac0f166978d95930f0be79a9fded7b26b`.** Changes Requested under [COORD-20261221-PO-008](AGENT_COORDINATION.md#coord-20261221-po-008--wp-004-recovery-outcomes-and-locking). Close F-052 and F-054 for isolated recovery. Accept identity.0003 preservation evidence and the confirmed-success wording. Keep F-053 open and assign F-055. The absence of an applicable High finding permits readiness consideration under DEC-060, but recovery remains incomplete and the next dependent slice stays gated.
- **ADR-034 D9/D10:** Reject username, version and time alone as proof of a particular recovery. Approve an opaque, non-secret per-attempt reference in the existing bounded event metadata and internal check command. Preserve legacy events and counts. Require positive commit evidence for that attempt and a settled transaction before reporting rollback. Unknown remains a valid outcome. No new schema, public API or trust boundary approved.
- **Concurrency:** Establish consistent account-first locking for recovery and second-factor completion. Preserve hard admission, revocation and one-time semantics. Recheck the affected I2 behaviour with I3a. No change to release or production scope.

### DEC-029 — WP-004 internal recovery review (2026-12-21 UTC)

- **PO decision on [DEV-047](https://github.com/Patgart/AEGIS/blob/a3579df755cc2b9bd380e100fe42a9eaba3dc51ef464c0c51fb78345ba8ece15/docs/architecture/wp-004-evidence/i3a/README.md), tested `ffad928f599f0791c793f6ba33e8d5c7b5d093e40f624c5e0aed88b8a69d385f`, submitted `a3579df755cc2b9bd380e100fe42a9eaba3dc51ef464c0c51fb78345ba8ece15`.** Changes Requested under [COORD-20261221-PO-007](AGENT_COORDINATION.md#coord-20261221-po-007--wp-004-host-recovery-corrections). I1 and I2 retain their scoped decisions. No new package, further I3 or production approval.
- **ADR-034 D9/D10 and migrations:** Approve the isolated identity.0003_host_recovery_events shape now. DEV implemented it before the requested schema review. This decision covers only the two additional action values and matching constraint in the 18-migration plan. Keep the prior migrations intact. Future schema proposals must precede implementation.
- **Rollback:** Accept the reversal limitation for this internal increment. Reverse only when no incompatible events exist. Once they exist, retain the expanded schema and fix forward. Never discard audit rows to downgrade. Prove refusal with both event types retained, and verify event data after restore before acceptance. Operator rollback and recovery still require O1 evidence.
- **Terminal:** Align successful output with design §8 now. Report a revoked-session count only on known success. Distinguish confirmed rollback from uncertain commit and require reconciliation before retry. No change to public API or deployment.

### DEC-029 — WP-004 I2 correction acceptance and internal host recovery (2026-12-21 UTC)

- **PO review of [DEV-046](https://github.com/Patgart/AEGIS/blob/794486991cfd5f0794e3da9dc2020762882261285ddfdddee427fe89b53457b5/docs/architecture/wp-004-evidence/i2/corrections/README.md), tested `392da3b207f7c9d623d903842ae7b3e6bc843d0254b2797d7c50110971f1a019`, submitted `794486991cfd5f0794e3da9dc2020762882261285ddfdddee427fe89b53457b5`.** Accept isolated I2 and close F-050/F-051 under [COORD-20261221-PO-006](AGENT_COORDINATION.md#coord-20261221-po-006--wp-004-internal-host-recovery). The budget lock and under-lock recheck prevent double allocation for contending new keys. Invalid marker encoding maps to controlled unavailability. This decision covers ADR-034 r3 D4–D6 only in the internal profile.
- **Correction to DEV-045 (a).** The earlier five-operation removal conflicted with the locked revision 5 getCurrentSession response. Retain its inherited generic 429 unchanged in the additive draft. I2 does not emit it. Do not invent a limiter. Remove generic 429 only from the four new unmetered operations as implemented. Five verification operations retain TooManyAttempts. Validation 400 and the separate migrations stand. No contract lock.
- **ADR-034 D9/D10:** Approve only I3a, the isolated trusted-terminal recovery path with a working K1 ring. Prove credential replacement and revocation as one transaction before tackling key-ring replacement across filesystem and database. Reset, proxy/source policy and O1 require separate review. No approval for production exposure or material risk acceptance.

### DEC-029 — WP-004 I2 review (2026-12-21 UTC)

- **PO decision on [DEV-045](https://github.com/Patgart/AEGIS/blob/6730393166d8ad80b5327f658c16c0e0a1b9f30d129804924413f7721e025bb5/docs/architecture/wp-004-evidence/i2/README.md), tested `39cc8e334444c35e3dffdbba5131a366b7167b2745e1eed819166d9dc39aa465`, submitted `6730393166d8ad80b5327f658c16c0e0a1b9f30d129804924413f7721e025bb5`.** Changes Requested under [COORD-20261221-PO-005](AGENT_COORDINATION.md#coord-20261221-po-005--wp-004-i2-corrections). ADR-034 r3 D6 requires a single effective counter per key per window even at the budget boundary. Reject the submitted reservation sequence. D4 requires controlled failure on malformed key material. I1 remains accepted in its prior scope.
- **DEV-045 (a–b), draft only.** Remove speculative 429 rate-limited responses on getSetupState, getAuthCsrf, getCurrentSession, startTotpEnrolment and deleteSession. They have no applicable limiter in I2. Preserve 429 too-many-attempts with Retry-After on actual D6 refusals. Use 400 validation-error for password policy and invalid setup/enrolment confirmation codes (totp-code-invalid), consistent with the draft and implementation. Preserve generic sign-in failures. Reconcile design §6 and test draft parity. No revision 6 lock or revision 5 change.
- **DEV-045 (c).** Keep identity.0001 and 0002 separately. The tested 17-migration plan preserves the reviewed I1 path and reversal evidence. Reject folding them together. Revalidate the actual plan at integration. No change to K1 or bundled OpenSSL C-15i requirements.

### DEC-029 — WP-004 I1 acceptance and isolated I2 (2026-12-21 UTC)

- **Decision at `c2ea8625300d4a6a4f6c1ab547f4fbfcac49f223194a653dab31d9d75eff5014`:** Accept isolated I1 and close F-048/F-049. Failure audit writes are isolated from the original outcome, successful events remain atomic with enrolment, and completion takes only the current server-held context. The revision 6 draft request bounds match the I1 service. The production routes, packages and contract remain outside this acceptance.
- **ADR-034:** Authorise I2 only for disposable internal sessions, second factor and admission under D4–D6 and existing safeguards. Keep context creation and retrieval server-controlled. The human-approved K1 dependency may be exercised via a separate hash-locked development/test environment. Keep runtime dependency packaging and C-15i exact candidate acceptance under O1. Revision 5 remains authoritative. No new dependency decision or protected route activation. See [COORD-20261221-PO-004](AGENT_COORDINATION.md#coord-20261221-po-004--wp-004-internal-sessions-and-mfa).

### DEC-029 — WP-004 I1 implementation review (2026-12-21 UTC)

- **Decision at `533cbc67e6135e9c0405e126a9448c03c7e58f70503a9d5496099a96e01db518`:** I1 Changes Requested (F-048/F-049). Preserve the production isolation. Approve the temporary internal module path `identity.enrol` through I1; revisit packaging with the O1 decision. The released contract stays at revision 5, and ADR-034 r3 remains accepted for bounded I1 only.
- **Contract and failure handling:** Retain one browser submission of the setup token and a server-held context for completion. Reconcile validation limits before any revision 6 lock. Keep successful audit events atomic with enrolment and record a safe failure outcome without replacing the original result. See [COORD-20261221-PO-003](AGENT_COORDINATION.md#coord-20261221-po-003--wp-004-i1-completion-and-audit-corrections).
- **K1:** Human approval under DR-19 stands. Exact-image C-15i coverage for the bundled OpenSSL remains an O1 requirement. I2, O1, main integration and release acceptance remain separate.

### DEC-029 — WP-004 revision 3 and isolated I1 (2026-12-21 UTC)

- **DR-16:** Accept the design disposition of F-045/F-046 at `f4bc397689dd6c657c28a76e688991aea0cb34a18f6cb5664d79a768ee5fc1f5`. Authorise I1 only, as scoped in [COORD-20261221-PO-001](AGENT_COORDINATION.md#coord-20261221-po-001--wp-004-internal-bootstrap-slice). I2, I3 and O1 remain separate decisions. The admission counter must survive sign-in completion within its aligned window. Use precise aligned versus sliding-window wording and preserve both accounting and verification evidence.
- **DR-17/18:** Accept host-only emergency recovery direction and move the admin source policy into O1. Operator-facing acceptance requires transactional session/credential behavior and fail-closed, restart-safe key-ring reset across filesystem and database. Keep API emergency recovery absent and self-service recovery subject to its own policy.
- **DR-19:** The human project owner approved `cryptography` 51.0.1 in K1 as a mandatory runtime dependency on 2026-12-21, with explicit SBOM and scan coverage for OpenSSL bundled in the wheels. Implement and verify C-15i under DEC-056 and SEC-009. For each supported platform, bind the explicit CycloneDX component to the installed, hash-locked wheel and actual bundled version. Include it in the candidate SBOM and scan, verify policy enforcement with a positive control, and fail if coverage is missing or inconsistent. Retain required notices and patch ownership. Exact-image verification remains required before O1. See [COORD-20261221-PO-002](AGENT_COORDINATION.md#coord-20261221-po-002--k1-dependency-approval-and-image-verification).
- **DR-20:** Review the additive revision 6 draft as an internal design input. Its static check passed. Revision 5 remains authoritative. Require runtime parity, same-origin and CSRF evidence before locking revision 6 and registering any route.

### DEC-029 — WP-004 corrected discovery review (2026-12-20 UTC)

- **DR-12:** Discovery reviewed at `91623ffa10368fe82ae638153979899db49a68dd88ceadbb68618b2bb34b9c00`. Accept the F-044 versioned bootstrap state boundary and the F-047 migration graph direction for design. Defer approval of ADR-034 r2 and I1–I3 until F-045 and F-046 are resolved. Product migration classifications, privileges, restore and release-manifest evidence remain implementation acceptance criteria.
- **DR-13:** Keep K1 as the preferred design. Both architecture probe jobs passed. Defer the recommendation for mandatory `cryptography` adoption until exact-wheel and disposable candidate SBOM and scan evidence cover bundled OpenSSL, licensing/notices and update ownership, and non-root key access and restore are verified. No production pin approval at this review. A mandatory production dependency decision is reserved to the human owner.
- **DR-14:** Approve reserved suite sections 39, 67, 71 and the bounded test stop point 39 for the test plan. Verify on the implementation revision.
- **DR-15:** Approve drafting the revision 6 YAML additively for PO review. Keep revision 5 authoritative until the contract is locked. Include recovery semantics and compatibility/parity evidence and preserve existing CSRF and same-origin contracts. No route registration approved. See [COORD-20261220-PO-010](AGENT_COORDINATION.md#coord-20261220-po-010--wp-004-admission-and-recovery-design).

### DEC-029 — WP-004 identity discovery reviewed (2026-12-20 UTC)

- **DR-1 and DR-5:** Register ADR-034 as Proposed. Revise S1 and provide the narrowly scoped revision 6 contract draft and compatibility/parity plan for review before locking. No registration of protected routes.
- **DR-2:** Prefer K1 as a design direction (dedicated key and established authenticated-encryption library). Reject plaintext and binding identity recovery to the Django signing key. Require lifecycle, backup/restore, dependency, licence, vulnerability and both-platform packaging evidence. No `cryptography` pin or adoption approval. Human authority applies if a new mandatory production dependency is proposed after evidence review.
- **DR-3/4/8/9:** Accept the pinned Django PBKDF2 baseline for the revised MFA-only design and a standards-conformant TOTP reference approach. Require production integration and replay/attempt-limit evidence. Retain mandatory MFA and keep secret/URI enrolment in scope without adding a QR dependency.
- **DR-6/7:** Require explicit trusted relay CIDRs and validated address handling before serving identity in relay mode. Keep admin CIDRs optional with an explicit readiness indication and validate configured values fail closed. Allow design of bounded interim identity events only with retention, data minimisation and WP-006 ownership/migration documented.
- **DR-10/11:** Prefer the custom Account direction once the actual Django migration graph is verified. Bring tested host-side recovery and minimum session expiration into the first operator-facing slice, or leave the incomplete slice disposable. See [COORD-20261220-PO-009](AGENT_COORDINATION.md#coord-20261220-po-009--wp-004-identity-design-corrections).

### DEC-060 — Gate issuance of the next work package on finding severity (2026-12-20 UTC)

- **Human direction:** The PO may release the next work package once there are no open Critical or High review findings. Release here means marking the package Ready and assigning development. PO verifies the finding register and records the result before issuing a package. A reassignment, milestone deferral or checklist change alone does not close an open finding.
- **Readiness:** Existing dependency and approval requirements remain in force. A Medium or Low finding may carry forward with recorded PO disposition, owner and required verification if mandatory security, dependency and acceptance gates are satisfied. Previously authorised corrections and evidence work may continue while issuance is held. This decision does not change implementation acceptance, publication authority or exact-candidate SEC-009.
- **Current application:** The human owner's clarification below supersedes the earlier global hold based on F-018.

### DEC-060 / DEC-059 follow-up — Scope F-018 to WP-075 and v1.0 (2026-12-20 UTC)

- **Human direction:** F-018 belongs to WP-075 and gates only acceptance and integration of the WP-075 implementation commit and the v1.0 release. Earlier development, work-package issuance, acceptance and milestones may proceed while F-018 is open. The Critical/High issuance threshold continues to apply to other open findings. Keep F-018 open at its current severity in WP-075.
- **Verification:** Keep reporting actual official-image scan failures and their scope. Other applicable criteria and evidence must still be reviewed. Release and integration authority remains with the existing decision owners.
- **Action:** Restore WP-002 and WP-003 to readiness for formal PO review and use their reviewed development baseline for bounded WP-004 design discovery under [COORD-20261220-PO-008](AGENT_COORDINATION.md#coord-20261220-po-008--wp-004-identity-design-assignment). Protected implementation is gated on DEC-029 and its prerequisites.

### DEC-028 / DEC-056 / SEC-009 — WP-003 F-043 and exact-image disposition (2026-12-20 UTC)

- **Decision at `7ff5ac13099bc85539e4aea921e95b9759b12f2ca9898119718fc3651dcacd8e`:** Accept F-043. Section 37 keeps independent identity checks and verifies one-worker exhaustion separately from the two-worker aggregate. CI logs support both live negative controls. ADR-014 option C, forwarding trust and production worker defaults remain in force. No new implementation defect found.
- **Selected development images:** Approve the five app-image `not-applicable` determinations (CVE-2026-151128/151129, CVE-2026-119586 and CVE-2026-154739/154740) for amd64 `sha256:2e84b65762d3cc72d95fde552cf1a7219aef19ba4c8a9a04ac48f9ad326b594e` and arm64 `sha256:9bd38dfb0256699b320a56b4ca9537588e25bf5a8d4548eadf59cb55fc814312` in the reviewed configuration only. Section 38 confirms the product image ID and the SQLite library-map observation. Section 90 confirms the exact-image Perl and CLI checks and the app-only scope.
- **Earlier request:** For amd64 `sha256:9f4504abf4e39763be208768eaff475b1a2d38f05640fb30e2c6b1e451398c86` and arm64 `sha256:ae28b2096a0394f29821466559f9a5e909e878cafefcc5d9dc56a2f626a98aa7`, approve the two Perl and one SQLite CLI determinations only. The two FTS5 determinations remain unverified for those images; section 35 used derived fixture f2. Supersede prior FTS5 approvals wherever they relied only on section 35 fixture evidence. Leave the Perl and SQLite CLI approvals scoped as recorded. This evidence correction does not establish exposure in the old images. Reuse an older candidate only after establishing its exact-image applicability.
- **Release:** WP-002 and WP-003 remain Blocked. Exact app-image determinations do not resolve the official runtime image gates. See [COORD-20261220-PO-007](AGENT_COORDINATION.md#coord-20261220-po-007--official-image-gate-follow-up).

### DEC-028 / DEC-056 / SEC-009 — WP-003 F-042 verification and section 37 follow-up (2026-12-20 UTC)

- **Decision at `a1ff461861cb76758f7bda68769e26b24a36ea68c046e206ed9c89dd4a368704`:** Accept F-042 for section 38. Its one-worker fixtures prove the identity behavior and the independent two-worker checks cover the agreed aggregate behavior. Both live negative controls fail as expected. Keep ADR-014 option C, forwarding trust and production worker defaults. Extend the deterministic verification approach to section 37 under F-043. Keep the independent `ident` checks.
- **App-image applicability:** Defer renewal for amd64 `sha256:9f4504abf4e39763be208768eaff475b1a2d38f05640fb30e2c6b1e451398c86` and arm64 `sha256:ae28b2096a0394f29821466559f9a5e909e878cafefcc5d9dc56a2f626a98aa7` pending the exact per-platform mapping, scanner metadata and runtime checks. The summary and section 38 logs do not establish applicability for new digests. Earlier approvals remain limited to their reviewed images.
- **Release:** WP-002 remains Blocked on exact-candidate SEC-009, and WP-003 remains blocked pending WP-002. F-018 closure gates v1.0 only. See [COORD-20261220-PO-006](AGENT_COORDINATION.md#coord-20261220-po-006--wp-003-preview-throttle-and-scan-evidence).

### DEC-028 / DEC-056 / DEC-057 / SEC-009 — WP-002 F-041 and recovery follow-up (2026-12-20 UTC)

- **Decision at `89ef6534e0100f7726f51c8a2c3a1e520a7b2651a75b81a4b20cfc13aa4fc03e`:** Accept F-041 for disposable CI. The archive is imported into a new containerd namespace and compared strictly with the archive-derived manifest for the checked paths. The optional build-host comparison allows only the reviewed pair derived from the pinned base. Accept the tested fail-closed recovery behavior. The original engine stop anomaly was not reproduced in the bounded probe. No change to ADR-033, the production recipe or recovery logic. Defer optional production diagnostics and wait/retry changes pending a recurring issue and separate evidence.
- **App-image applicability:** Renew the five `not-applicable` determinations (CVE-2026-151128/151129, CVE-2026-119586 and CVE-2026-154739/154740) for amd64 `sha256:5b194c089486f1de6a9d777f2f2b22d3fbc440af7944573b8cecc3b70bb3bd4d` and arm64 `sha256:39d38c87a78cbbf5d5d773335df8f87ff7446d8e47866d9424840d1806fda17e` in the reviewed configuration only. This does not alter current official runtime image failures or extend to later builds.
- **Throttling and release:** Retain ADR-014 option C and correct F-042 in test tooling only. WP-002 remains Blocked on exact-candidate SEC-009 and WP-003 formal acceptance remains dependent on WP-002. F-018 closure gates v1.0 only. No risk exception, integration, or release approval. See [COORD-20261220-PO-005](AGENT_COORDINATION.md#coord-20261220-po-005--wp-003-metadata-throttle-verification).

### DEC-056 / DEC-057 / SEC-009 — WP-002 F-040 and export follow-up (2026-12-20 UTC)

- **Decision at `8bf0823a865f5d4671425d687f6657868fe0fb6c29f292f6e183d059f300698d`:** Accept F-040 whiteout correction. WP-002 stays Blocked on exact-candidate SEC-009. Section 10's export check still accepts any difference at the known path (F-041). The initial arm64 deployment attempt also has two section 55 mismatches requiring a targeted replay. Renew the five app-image CVE applicability decisions (CVE-2026-151128/151129, CVE-2026-119586 and CVE-2026-154739/154740) for amd64 `sha256:25d20e6b698be6736de11add1b6c427ccd1197a8f6e35e7a57eb2ac154513cd8` and arm64 `sha256:69b61b210c730b537362acee7f8123d19567852c73ef578820b0790f4e97c6ee` in the reviewed configuration only, based on the separate scan, finding-map and runtime evidence.
- **Architecture:** Maintain ADR-005/033 and app-only packaging with official Compose runtime images under DEC-057. Defer the image-recipe reproducibility proposal pending strict clean-load evidence. Confirm PR #2 as the single proposed main-target PR and PR #3 as the review record. The current head is a development candidate. An exact accepted integration revision and CI, an authorised GitHub merge method, and post-integration verification are required. No merge, close, distribution or material risk decision.
- **Release:** F-018 closure gates v1.0 only. Earlier candidates still require exact-candidate SEC-009. See [COORD-20261220-PO-004](AGENT_COORDINATION.md#coord-20261220-po-004--wp-002-export-evidence-and-recovery-verification).

### DEC-056 / DEC-057 / SEC-009 — WP-002 readiness packet review (2026-12-20 UTC)

- **Decision at `2dbe96527b2ca5bf42961119f4ae0496f6a0333e87a1dfc1ec92fbe2f3717528`:** WP-002 Blocked. DEV-035 provides reviewed evidence for exercised install, upgrade, recovery and proxy paths. The current official PostgreSQL and Caddy digests fail SEC-009 on both architectures. The survey identifies no passing PostgreSQL or Caddy option in its tested set. F-018 closure through WP-075 still gates v1.0 only. The v0.1 candidate's scan requirement is unchanged.
- **App-image applicability:** Renew the five `not-applicable` determinations (CVE-2026-151128/151129, CVE-2026-119586 and CVE-2026-154739/154740) for amd64 `sha256:521a0b1c8dd1b5eae64c1f51ae914e0637ab525fde0f30c1d36b1c2368bf538b` and arm64 `sha256:79fb34ea39d82a6694329e46d4fe689f2894d4137871bed3d95e37ccdaf6b5e3` in the reviewed runtime configuration only. The app-image and merged SBOM evidence verify scope independently of the layer diagnostic. Re-review on a digest, configuration or applicability change.
- **Build and integration:** Defer the image-recipe reproducibility proposal until F-040 corrects the filesystem evidence and identifies what must change. ADR-005/033 design decisions stand. Main ancestry is confirmed. Correct the integration proposal to describe the actual overlapping PRs and exact governing revision before seeking authorisation. No release risk exception or integration approval. See [COORD-20261220-PO-003](AGENT_COORDINATION.md#coord-20261220-po-003--wp-002-image-inventory-evidence-correction).

### DEC-056 / SEC-009 — WP-003 F-039 closure and WP-002 readiness (2026-12-20 UTC)

- **Decision at `5a9900705c4dcef29a39874d8e85a8935eddaca468b079e3ebfeab92dee1048d`:** Accept F-039. Section 90 compares complete npm records in the candidate SBOM with the reconciled fragment, verifies the bundle record and fragment digest, and keeps the existing scan gate. No ADR, runtime, API or dependency decision changes. Formal WP-003 acceptance remains blocked on WP-002 and exact-candidate verification.
- **App-image applicability:** Renew the `not-applicable` determinations for CVE-2026-151128/151129, CVE-2026-119586 and CVE-2026-154739/154740 for amd64 `sha256:abe2a0b87f250976af72e0ce59a45c45b2a90484360f33e1e9e497db27bb70ae` and arm64 `sha256:1ad9c44717420f94d9f89fd6b10b18637d9a0eb00b02630f13fc377fef5f4521` in the reviewed runtime configuration only. Fresh runtime observations and per-finding maps support the same scope as DEV-033. The changed SQLite fix-state label is scanner metadata. The reported amd64 size growth remains unexplained. No determination transfers to another digest or official runtime image.
- **Next action:** [COORD-20261220-PO-002](AGENT_COORDINATION.md#coord-20261220-po-002--wp-002-exact-candidate-readiness) prepares WP-002 evidence for the next acceptance review. F-018 closure gates v1.0 only. Exact-candidate SEC-009, DEC-057 and release authority apply to earlier candidates.

### DEC-028 / DEC-056 / SEC-009 — WP-003 supply-chain correction review (2026-12-20 UTC)

- **Decision at `bccdce8f1adb506abdd1429b3ce3c9c0b36d3b903c53f0ba5832cf39b688d147`:** Changes Requested for F-039. Close F-037 for this candidate: the locked frontend build produces a validated fragment, the deployment workflow merges it and the existing policy scans the exact candidate. Keep the pinned host-build approach documented in ADR-004 and the default-route record in ADR-014. No API or dependency decision remains open for this correction.
- **App-image applicability:** Close F-038. Renew the five `not-applicable` determinations (CVE-2026-151128/151129, CVE-2026-119586 and CVE-2026-154739/154740) only for amd64 `sha256:0657c4963073611b416b7f53feb6db883e30aaffe205956f2313ceb80f6f957f` and arm64 `sha256:4c4784d4de9eedc6970d9a1fd59e48ae8ff7a7a46a7fa02ab488bed0c38c0ecf` and the inspected deployment configuration. Evidence shows the pertinent Perl module and SQLite shell are absent, and the running app does not load SQLite under the exercised configuration. Re-review for changed images, runtime scope or advisory applicability. These decisions do not transfer to the official runtime images.
- **Release:** The merged SBOM is currently produced by the deployment verification path. WP-010 owns exact signed-candidate association and verification for distribution. Official runtime image checks and existing release authority still apply. See [COORD-20261220-PO-001](AGENT_COORDINATION.md#coord-20261220-po-001--wp-003-frontend-sbom-regression-correction).

### DEC-028 / DEC-056 / SEC-009 — WP-003 default-route candidate review (2026-12-19 UTC)

- **Decision at `d584e91654bf03f8963d5c87d73cc248a73aea4d003ea9a71d230d19c7ccd189`:** Changes Requested. The branch-local route and option C wiring is consistent with the accepted public metadata and proxy policy. Approve a pinned host-side frontend build for candidate work under ADR-004, using the hash-verified toolchain, locked install and a traceable bundle from the same revision. DEV records this decision in ADR-004 and the default-route review in ADR-014. The contract, proxy model and runtime service set stay as approved.
- **Supply-chain decision:** Include a validated CycloneDX frontend component fragment in the candidate SBOM and scan the bundled dependency scope. Keep inventory and notices. Prior app-image applicability approvals expire with the reviewed digests and are not renewed for DEV-032. F-037 and F-038 track the release evidence gaps. See [COORD-20261219-PO-004](AGENT_COORDINATION.md#coord-20261219-po-004--wp-003-candidate-supply-chain-corrections).
- **Release:** F-018 closure through WP-075 gates v1.0 only. Each candidate still needs its own SEC-009 evidence. No change to release or material-risk authority.

### DEC-028 / DEC-056 / SEC-009 — Preview acceptance and integration gate (2026-12-19 UTC)

- **PO decision at `a1ba543129cf33215323969f35d876b1c1f25417d84dcb2ba47b3519af8f2978`:** Accept F-036 and disposable preview. Replace the earlier browser identity evidence with UID 61999 and the verified preflight. Accept the new SQLite FTS5 applicability determinations and renew the three earlier determinations for the two exact reviewed app images only.
- **Sequencing:** F-018 still blocks WP-002. Default registration and exact packaged WP-003 acceptance await that gate. Authorise preparation and the existing official-image recheck. See [COORD-20261219-PO-001](AGENT_COORDINATION.md#coord-20261219-po-001--wp-003-preview-acceptance-and-integration-readiness).

### DEC-056 / SEC-009 — Browser execution approval and artifact boundary (2026-12-18 UTC)

- **PO decision at `20aaa6071e1d44cbe72ae6c11a2c9a3b0ef6f8e6894333608c904e69d2dbf707`:** Accept hash-pinned browser staging and non-root sandboxed execution for the tested disposable CI setup. Close F-035. Require correction of the post-browser artifact handoff under F-036 before accepting preview CI.
- **App-image applicability:** Carry forward the three existing decisions for the exact reverified candidate app images only. Keep the default registration and release gates. See [COORD-20261218-PO-002](AGENT_COORDINATION.md#coord-20261218-po-002--wp-003-browser-execution-approval-and-artifact-isolation).

### DEC-028 / DEC-056 / SEC-009 — Packaged preview and browser verification (2026-12-18 UTC)

- **PO decision at `ff555e2ef8495c30f1d270c8fd986f6ba623b730d903dc30fed40c2ee9c4eabe`:** Approve explicit refusal of invalid proxy mode while preserving absent-mode integrated throttling. Approve locked Playwright for tests only. Require F-035 browser privilege isolation and revalidation on both architectures before the preview slice is accepted.
- **App-image applicability:** Carry forward the three existing decisions for the exact reviewed app images only. Keep the default registration and release gates. See [COORD-20261218-PO-001](AGENT_COORDINATION.md#coord-20261218-po-001--wp-003-preview-review-and-browser-ci-isolation).

### DEC-028 / SEC-007 / SEC-009 — Isolated boundary correction acceptance (2026-12-17 UTC)

- **PO decision at `547f6b38c1705a60d7eb42d375f2d899d45ab42e0dd428f0a9f3eff87842cf72`:** Accept F-033/F-034 for the unregistered boundary and its fixture scope. Preserve the locked API contract. Require production request-framing, identity and permission evidence at the owning protected-route gate.
- **App-image applicability and sequence:** Carry forward the three existing decisions for the exact reverified candidate images only. Advance PO-008 to a disposable packaged preview. Default registration and packaged acceptance remain gated. See [COORD-20261217-PO-011](AGENT_COORDINATION.md#coord-20261217-po-011--wp-003-boundary-acceptance-and-packaged-preview-assignment).

### DEC-028 / SEC-007 / SEC-009 — Isolated pager and boundary review (2026-12-17 UTC)

- **PO decision at `be620f74ac424ab00254876f8cd7146561ccbec9cc00ddc1b37250ad6177f741`:** Accept isolated pager behavior and request changes for the unsafe HTTP boundary and sanitized diagnostics. Preserve the exact locked contract. No production exposure authorized.
- **App-image applicability:** Carry forward the three existing decisions after exact-image evidence recheck for this candidate only. No risk exception. See [COORD-20261217-PO-010](AGENT_COORDINATION.md#coord-20261217-po-010--wp-003-pager-approval-and-protected-boundary-corrections).

### DEC-053 / SEC-009 — App-image candidate acceptance (2026-12-17 UTC)

- **PO decision at `c03ea9b482581281c0ae59c435ce24eeb3a4ca09795312cc679694db5378622c`:** Accept F-031 and F-032 for the bounded image candidate. Approve both Perl applicability entries and close the prior provisional SQLite determination for the exact reviewed image IDs and package versions. Require revalidation on a rebuilt image and reassessment on upstream fix or component changes. No risk exception. See [COORD-20261217-PO-009](AGENT_COORDINATION.md#coord-20261217-po-009--app-image-correction-acceptance-and-api-foundation-next-slice).
- **Sequencing:** Continue the isolated API foundation under PO-008. WP-002 and F-018 still gate default registration, packaged integration and v0.1 release.

### DEC-028 / DEC-053 / DEC-058 — Metadata preview and app image corrections (2026-12-17 UTC)

- **PO disposition at `dd294b205ea36f9718dd6c72b12b9652be5dc19d97169ac8381cb08cb602824b`:** Accept the bounded verification evidence. Select option C for later metadata registration: integrated best-effort per-worker throttle, with any relay-side public limits owned by the operator's proxy. Preserve the existing trust boundary and contract. Keep registration gated on WP-002.
- **App image:** Authorise candidate notice inclusion and disabling the unused Gunicorn control socket. The two Perl applicability requests require exact runtime evidence on both architectures. F-018 remains a release blocker. See [COORD-20261217-PO-007](AGENT_COORDINATION.md#coord-20261217-po-007--app-image-corrections-and-metadata-throttle-decision).

### DEC-028 / DEC-058 — WP-003 metadata slice acceptance (2026-12-17 UTC)

- **PO disposition at `60713ca93fece3f54d6d2e612e611b676d463071dc599827303f0e620f9177bd`:** Accept the bounded development/CI metadata implementation. F-030 is resolved by RFC 6901 token encoding and the reviewed regressions. Keep ADR-014 and the revision 5 contract lock. The best-effort development throttle remains approved.
- **Sequencing:** Authorise disposable proxy, throttle and packaged preview verification only. The production throttling decision, default registration and packaged integration remain pending. See [COORD-20261217-PO-006](AGENT_COORDINATION.md#coord-20261217-po-006--wp-003-metadata-slice-acceptance-and-pre-registration-verification).

### DEC-028 / DEC-056 — WP-003 metadata candidate review (2026-12-17 UTC)

- **PO disposition at `621d5cf64dea8b4702d2ae677668ff5fbce53f4a71baa76c8b91122020913ac8`:** Runtime DRF and development-only schema generator isolation are verified in the candidate. Revision 5 remains locked. F-030 requires a correction in the shared query problem formatter before accepting the metadata slice.
- **Throttle:** The 60/minute per-worker best-effort default is approved for the development/CI metadata route. Before registering the product route, verify measured multi-worker behavior and trusted client-address handling in both proxy modes. A new service or shared limiter is outside this assignment. See [COORD-20261217-PO-005](AGENT_COORDINATION.md#coord-20261217-po-005--wp-003-metadata-error-pointer-correction-and-throttle-disposition).

### DEC-028 / DEC-056 — WP-003 contract lock and bounded backend adoption (2026-12-17 UTC)

- **PO approval at `8362ed67fb2c116d0c157005019faddd049938e2e60c7c8c4f4d4dfe36b8974c`:** Accept ADR-014 and lock version `1.0.0-proposal.5` at SHA-256 `9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba`. This records approval of the reviewed bytes. Runtime jobs and session behavior require separate implementation evidence.
- **Adoption:** Proceed with runtime DRF 3.18.3 and CI/development-only drf-spectacular 0.30.0 in the public metadata candidate. Real PostgreSQL reference evidence closes F-027 in the reviewed scope. The isolated runtime-only boot and schema tests close F-028 in the reviewed scope. Preserve F-029 for the future jobs decision and runtime review. See [COORD-20261217-PO-004](AGENT_COORDINATION.md#coord-20261217-po-004--wp-003-contract-lock-and-public-metadata-implementation).

### DEC-027 D-03 / DEC-028 / DEC-056 — WP-003 revision 4 and dependency placement (2026-12-17 UTC)

- **PO decision at `0d1f1cb9301e39426828c94e23e2bf513c861fa0d502c694d58e9544aafe65d1`:** Accept bounded waiting and atomic transition/replay semantics as the API design direction. Keep ADR-014 Proposed until aggregate timing is supported by code and synchronized PostgreSQL evidence (F-027).
- **Dependency placement:** Adopt DRF 3.18.3 within the existing WP-003 framework baseline on Django 6.1.4 and CPython 3.14 in the bounded backend candidate. Use drf-spectacular 0.30.0 in CI/development only. Preserve generation and parity tests and prove runtime-only startup. Recheck upstream compatibility at version or support changes and after parity failures. [DRF 3.18.3](https://pypi.org/project/djangorestframework/3.18.3/) · [drf-spectacular 0.30.0](https://pypi.org/project/drf-spectacular/0.30.0/).
- **Scope:** [COORD-20261217-PO-003](AGENT_COORDINATION.md#coord-20261217-po-003--wp-003-retry-budget-and-api-dependency-separation) covers the isolated candidate. Product routes, WP-004 identity, WP-005 resource permissions, and WP-002 integration remain gated.

### DEC-028 follow-up — WP-003 API contract revision 3 (2026-12-17 UTC)

- **PO disposition at `0a6be6ab19f1d7e770c4c136c55fe5458fbe5032c97976a5c98fc5ffc6e4e190`:** Approve the revision 3 authorization-before-replay boundary and live keyset consistency semantics. Keep the exact v1 lock and ADR-014 Proposed. F-027 requires achievable same-key contention semantics verified in PostgreSQL.
- **DEC-058 sequencing:** Authorise isolated API foundation checks for problem responses, strict query parsing, version-only metadata and schema parity. Production adoption of DRF or drf-spectacular remains subject to DEC-056 and PO review. Protected routes and shared schema remain gated. See [COORD-20261217-PO-002](AGENT_COORDINATION.md#coord-20261217-po-002--wp-003-retry-contract-and-isolated-api-foundation).

### DEC-028 follow-up — WP-003 API contract revision 2 (2026-12-17 UTC)

- **PO disposition at `727f2586c9919d5ca9452ff90badab173881af546234bf3ba0e3e8975355d4e4`:** F-023 resolved at design level. Approve the private `AEGIS-Session` challenge on 401 and the strict same-origin CSRF boundary. Fetch Metadata is an additional signal. Preserve SameSite=Lax and DEC-029's authority over issuance, MFA, revocation and recovery.
- **API compatibility:** Approve open response objects and enumerations, strict requests and explicit job terminal-state signalling as design choices. ADR-014 remains Proposed. Contract lock, shared schema and runtime dependency adoption are outstanding. Cancellation replay requires current permission and scope before lookup can affect a response (F-025). Cursor pagination needs a consistent description of concurrent changes (F-026). See [COORD-20261217-PO-001](AGENT_COORDINATION.md#coord-20261217-po-001--wp-003-api-contract-lock-corrections).

### DEC-027 / DEC-028 follow-up — WP-003 shell and API review (2026-12-16 UTC)

- **Decision:** Changes Requested at `d1ebe1b169875aaec5434d3a39772e643d6b149d781308dc24da1c782d48111e`. Approve ADR-004 for frontend architecture and isolated shell scope, including the TypeScript pin exception. Product integration depends on WP-002.
- **API direction:** Prefer cursor pagination without totals, strict collection parameters, version-only public meta and SameSite=Lax with Django's CSRF protection. ADR-014 and the v1 contract stay Proposed until HTTP/authentication and compatibility issues are corrected. Protected endpoints and shared schema changes remain gated. See [COORD-20261216-PO-006](AGENT_COORDINATION.md#coord-20261216-po-006--wp-003-shell-review-and-contract-corrections).

### DEC-059 — Move F-018 to the final backlog package

- **Human direction:** Move F-018 to a new work package at the end so project development can continue.
- **PO disposition:** Place F-018 in [WP-075](BACKLOG.md#wp-075--official-runtime-image-release-gate) and remove it from the development sequencing dependency. Authorise branch-local WP-003 product-shaped candidate integration under [COORD-20261219-PO-002](AGENT_COORDINATION.md#coord-20261219-po-002--f-018-resequencing-and-wp-003-candidate-integration). This supersedes the earlier requirement to wait for WP-002 acceptance before candidate integration.
- **Release:** Preserve SEC-009, official upstream image retrieval under DEC-057 and all existing release authority. The initial gate applied to each affected release. The follow-up below supersedes that milestone assignment. The 23 December recheck remains scheduled. No material risk exception or publication approval.

### DEC-059 follow-up — F-018 gates v1.0 only (2026-12-19 UTC)

- **Human direction:** Remove F-018 as a v0.1 release gate and make its closure through WP-075 a v1.0 release gate. This supersedes the earlier F-018 release milestone assignments in DEC-058 and DEC-059.
- **Release criteria:** Apply SEC-009 and the Definition of Done to the exact candidate at every milestone. A candidate with scan results that fail policy still needs passing evidence or a disposition authorised under that policy. Official upstream image retrieval under DEC-057 and release authority continue to apply.
- **Execution:** Continue WP-003 candidate integration and retain the 23 December official-image recheck as monitoring for WP-075. See [COORD-20261219-PO-003](AGENT_COORDINATION.md#coord-20261219-po-003--f-018-gates-v10-only).

### DEC-058 — Continue development while F-018 is open

- **Human direction (2026-12-16 UTC):** Continue project development now. Move the manual F-018 official PostgreSQL and Caddy image recheck to 23 December 2026 at 05:17 UTC (06:17 Europe/Berlin).
- **PO sequencing decision:** Authorise bounded WP-003 development independent of WP-002 production deployment. Keep WP-002 acceptance and v0.1 release gated on passing official image scans and exact-candidate verification. Keep DEC-057 and SEC-009 in force. No risk exception, merge or publication approval.
- **Scope and evidence:** Implement the isolated application shell and prepare the API and same-origin design for PO review. WP-003 integration and final acceptance still depend on WP-002. See [COORD-20261216-PO-005](AGENT_COORDINATION.md#coord-20261216-po-005--wp-003-development-and-f-018-recheck).

### DEC-057 follow-up — Recovery verification and official image blocker (2026-12-16 UTC)

- **Decision:** WP-002 Blocked at `f97a967f4d78d42566933cdf1f9539902c50358bda1991b62f2de31a5965e660`. F-021 and F-022 are verified for the exercised paths. Close the provisional SQLite item for the tested app images, which lack the affected shell. Official image findings F-018 still fail SEC-009. No exception granted.
- **Next gate:** Run a manual survey while the workflow is absent on the default branch. The existing official Compose image and app-only package decisions apply. See [COORD-20261216-PO-004](AGENT_COORDINATION.md#coord-20261216-po-004--wp-002-recovery-closure-and-official-image-blocker).

### DEC-057 follow-up — Compose pull correction review (2026-12-16 UTC)

- **Decision:** Changes Requested at `d3a0a0d8376e469258423c2058c8083e31386dff86bcee03e6883c52ac940ccc`. The official Compose pull mechanism addresses F-021. F-022 tracks remaining preflight ordering in interrupted-update resolution. F-018 remains a release blocker, with no exception. See [COORD-20261216-PO-003](AGENT_COORDINATION.md#coord-20261216-po-003--wp-002-resolve-preflight-and-official-image-gate).
- **Applicability:** SQLite CLI check addresses the prior evidence request in design. Keep the exact-image outcome open pending accessible results. The PostgreSQL 18 development decision and official-image release policy remain in force.

### DEC-057 follow-up — Official-image implementation review (2026-12-16 UTC)

- **Decision:** WP-002 Changes Requested at `6157e899d06fdfc0e71fdfbf16249ac43a81c17842bed7290ce720be3c242b48`. The app-only packaging and removal of derived runtime images follow the approved direction. F-021 requires Compose to perform runtime pulls against validated, official digest references. F-018 remains a release blocker. See [COORD-20261216-PO-002](AGENT_COORDINATION.md#coord-20261216-po-002--wp-002-compose-pull-and-scan-recheck).
- **Dependency and risk decisions:** Keep PostgreSQL 18.7 as the development and recovery reference. The bounded 19.0 workflow passed, with no scan advantage or tested 18-to-19 migration. The 12 Kerberos app assessments are accepted as configuration-scoped applicability classifications. Verify the SQLite shell omission before closing the remaining app assessment. No production acceptance or material risk exception.

### DEC-057 — Official runtime images through Docker Compose

- **Human direction, 2026-12-16 UTC:** Keep third-party runtime software such as PostgreSQL outside the AEGIS release package and pull it through Docker Compose from its official repository. Apply this to PostgreSQL, Caddy, BusyBox and other separate runtime images. Use official Docker Hub references pinned to verified digests under DEC-056. Preserve AEGIS application signing and its AGPL-3.0-only licence.
- **PO disposition:** Supersede DEC-055's bundled runtime image design. The derived-image adoption, distribution and Caddy launcher approval requests are closed because the shipping path uses upstream images. Existing third-party components embedded in the application retain their applicable obligations. Operator pre-staging outside the AEGIS archive is the offline direction for ADM-017/WP-068.
- **Open gate:** WP-002 remains Changes Requested. Official-image scans and exact deployment evidence still gate acceptance. PostgreSQL 18.7 remains the development baseline while DEV compares stable 19.0 and supported official 18 digests. A major change needs separate migration/restore evidence. See [COORD-20261216-PO-001](AGENT_COORDINATION.md#coord-20261216-po-001--wp-002-official-image-review-and-assignment) and [PostgreSQL versioning policy](https://www.postgresql.org/support/versioning/).

### DEC-056 — Current stable dependencies

- **Authority and status (2026-12-15 UTC):** Human owner directed AEGIS to use the latest dependency versions. PO sets the release engineering policy: use the latest stable upstream release compatible with the supported deployment and approved architecture. Check current upstream versions and advisories for direct dependencies, locked transitive dependencies and deployed images when updating and preparing a candidate. Record upstream references, checked versions, exact tested versions and image digests.
- **Verification:** Keep exact lockfiles and image digests. Apply the existing compatibility, security, licence, migration and recovery gates. Use a supported prior version when the latest candidate fails a gate or requires a separately approved architecture change. Record the reason, owner and next check or resolution trigger. The policy does not bypass SEC-009 or confer a production dependency decision.
- **WP-002 application:** Check current stable PostgreSQL and Caddy upstream artifacts before selecting derived replacements, and check the candidate build and application dependencies. Prefer passing upstream images. Apply approved updates within WP-002 scope, and submit any material dependency or deployment change through the existing approval path. See [COORD-20261215-PO-002](AGENT_COORDINATION.md#coord-20261215-po-002--dependency-version-and-application-licence-direction).

### DEC-055 — Signed archives for the WP-002 image remediation candidate (superseded by DEC-057)

- **PO decision, 2026-12-15 UTC:** Select signed release archives for the isolated integration candidate. The project keeps the single existing operator trust path and avoids a new mandatory project registry. Test all required offline images and preserve a documented update path for the existing manifest format. Registry distribution is deferred.
- **Evidence:** [DEV-013 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7717843967) at `f3f777781f8d7e9e41b2f1cfada495c0e0ee6d4f24a27cb87749e0ad6f99fe71`. [image-candidate run 49419073202](https://github.com/Patgart/AEGIS/actions/runs/49419073202) confirms 414 matched checks on each architecture in fixture mode. The bundle still uses the official images, and the proposed signed delivery mechanism is absent from both installer and release builder. F-019 and F-020 remain open.
- **Authority and recommendation:** Seek human approval to use the two derived images as temporary product dependencies and take on maintenance and corresponding-source distribution responsibilities, with the separate upstream launcher retaining its Apache-2.0 terms. DEC-026 continues to apply to AEGIS code. Prepare complete source and notices alongside the candidate archives. Review exact product evidence and residual security applicability before acceptance. No risk exception, merge or publication.
- **Next action:** [COORD-20261215-PO-001](AGENT_COORDINATION.md#coord-20261215-po-001--wp-002-candidate-review-and-signed-package-assignment). DEC-050/WP-010 retains production signer trust and release policy.

### DEC-054 — WP-002 integrated image remediation candidate

- **PO decision, 2026-12-14:** Approve option B for candidate engineering only, beginning with Caddy, with a patched official image preferred for either service whenever it passes. Keep the existing default bundle pending product adoption. Do not accept the scan failures or recommend a time-limited exception. Human authority for production dependency and material risk decisions remains as defined in AGENTS.md.
- **Reviewed evidence:** [DEV-012 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7716236874) at `70f0b2f6956157bed4135ff9c948f935ac8a260dbeb6a789100f78c6c5ad65e4`. [derived-image study 49407100088](https://github.com/Patgart/AEGIS/actions/runs/49407100088) independently confirms passing smoke checks and zero fixable Critical/High for both derived images on amd64 and arm64. Derived PostgreSQL still reports one Critical and 90 High matches, and derived Caddy one High. [product deploy run 49407100118](https://github.com/Patgart/AEGIS/actions/runs/49407100118) still fails on the official image set. [Official PostgreSQL packaging](https://github.com/docker-library/official-images/blob/master/library/postgres) · [Official Caddy packaging](https://github.com/docker-library/official-images/blob/master/library/caddy)
- **Rationale:** Passive waiting leaves both scan blockers open, including the externally exposed proxy. Isolated candidate work can verify both replacements while preserving a return to official digests. The disposable builds use mutable archives. Product adoption requires pinned inputs, supply-chain and operating ownership, licence and source review, signed artifacts, supported storage transition and passing product CI. Submit the decision package under [COORD-20261214-PO-014](AGENT_COORDINATION.md#coord-20261214-po-014--wp-002-review-and-image-candidate-assignment).
- **Acceptance:** WP-002 Changes Requested. Existing ADR-005, ADR-033 and DEC-053 remain in force. No merge, publication or residual risk exception. Production signing trust remains DEC-050/WP-010.

### WP-002 correction review and image decision — 2026-12-14

- **Disposition:** Changes Requested for [DEV-011 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7714100539) at `71e402b01835edb642e2371488e2c47130ab01dca5e842d92bfeb2dfadcc4ad1`. See [COORD-20261214-PO-013](AGENT_COORDINATION.md#coord-20261214-po-013--wp-002-correction-review-and-image-remediation). Retain ADR-005 and ADR-033 and the Gunicorn decision.
- **Approved direction (PO):** Prefer patched upstream images on the existing PostgreSQL 18/Trixie and Caddy 2 lines. Authorise candidate digest replacement, testing and a disposable fallback study. Derived product images require a separately reviewed proposal covering ongoing maintenance, licences, signing, storage compatibility and operator impact. Upstream packaging sources: [PostgreSQL](https://github.com/docker-library/postgres) and [Caddy](https://github.com/caddyserver/caddy-docker).
- **Rejected for this review:** Accepting the existing image set, disabling or weakening SEC-009, or treating the 92 disposition entries as residual-risk approval. [deploy run 49391206038](https://github.com/Patgart/AEGIS/actions/runs/49391206038) failed on both architectures. Fixable Critical/High findings on a required image block acceptance. No human exception is requested.
- **Outstanding:** Restart-safe reconciliation and candidate-specific applicability proof. DEC-028 API/schema design remains at WP-003; production signing trust remains DEC-050/WP-010.

### WP-002 implementation review — 2026-12-14

- **Disposition:** Changes Requested for [DEV-010 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7710411061) at `1e5db57ee444f76c4dd970567e053a648d8606b49d88d8785d4318a677c1e63a`. See [COORD-20261214-PO-012](AGENT_COORDINATION.md#coord-20261214-po-012--wp-002-implementation-review-and-correction). The approved design and Gunicorn approval remain in force.
- **Approved (PO):** `deploy.yml` replaces the discovery workflow as disposable regression CI. It uses pinned actions, read-only permissions, hosted two-architecture runners and synthetic test keys. It has no production signing or publication authority.
- **Returned for correction:** WP-002 runtime scan evidence and the DEV applicability request. The 64 app-image High rows reconcile to raw evidence at this revision. The gate does not enforce version or artifact scope and the other deployable images have no scan evidence. No risk exception granted.
- **Outstanding:** Restart-safe finalization and verified artifact continuity as implementation evidence under ADR-033 / DEC-028. DEC-028 shared schema and API remain with WP-003. Full-instance recovery remains with DEC-034/WP-009. Production signing trust and release policy remain with DEC-050/WP-010.

### WP-002 r3 design approval — 2026-12-14

- **Disposition:** Discovery reviewed. [DEV-009 in PR #3](https://github.com/Patgart/AEGIS/pull/3#issuecomment-7708038239) at `fa8a88778f4228b451eb21e6f711cb722693e5095aa52fb5987c7d3a300547c5`. Probe inputs `71a811c783b4e95d70aa03ea7ff3d264c0cb61c07134fdf055e3caf3c7a5f43b`, [run 49346505621](https://github.com/Patgart/AEGIS/actions/runs/49346505621). WP-002 is Ready for implementation under [COORD-20261214-PO-011](AGENT_COORDINATION.md#coord-20261214-po-011--wp-002-design-approval-and-implementation-assignment). F-011 and F-014 closed at design level.
- **Approval (PO):** ADR-033 r3 and the WP-002 portion of DEC-028. Use the one-shot locked migrator, maintenance with writers stopped, installer-owned binding and a fail-closed previous-release decision. Verify fresh restore before cutover. Keep the previously accepted ADR-005 and Caddy modes, DEC-053 Gunicorn approval and deferred workers.
- **Implementation gate:** Verify pinned real image digests, protection of installer evidence, serialization of the complete update, and fresh-restore behavior in the shipped deployment. The probe's simulated releases share one image. Preserve raw evidence, with the discovery-only workflow excluded from the integration candidate unless adapted and separately reviewed.
- **Open decisions:** WP-003 shared schema/API portion of DEC-028, DEC-032/WP-007, DEC-034/WP-009 and DEC-050/WP-010. No risk exception, merge or release approval.

### WP-002 r2 design review — 2026-12-14

- **Disposition:** Discovery reviewed at `0280a786eadf8be50347945b4217216a48d90156fc72378326b121daa62c497d` ([PR #3](https://github.com/Patgart/AEGIS/pull/3)). WP-002 remains Proposed pending the recovery decision contract. F-010 and F-012 are resolved for design. F-013 is resolved for packaging design and scanner availability. F-011 remains open through F-014. No deployment implementation was submitted.
- **ADR-005 / D-04 and D-05:** Accept PostgreSQL 18, the bootstrap/migrator/runtime role split, and pure Psycopg using signed Debian `libpq5` as the design baseline. The closure is packaging for the same database capability under D-04. It adds no separate mandatory service and requires no separate human decision in this scope. The binary wheel stays disposable-only. Record exact package provenance, licenses and scanning in implementation evidence.
- **ADR-033 / D-07 and DEC-028:** Accept Caddy integrated or authenticated relay mode, internal app/database networks, no published backend port, and exactly one explicit certificate source at design level. Accept the one-shot migrator and maintenance rule in principle. Keep ADR-033 and the WP-002 recovery portion of DEC-028 open until the release gate verifies the recovery record and compatibility before permitting a previous release to run. The API-contract portion remains for WP-003.
- **SEC-009:** Require a successful scan with a current advisory database and artifact-linked results. Block fixable Critical/High findings on a candidate and require explicit disposition of unresolved Critical/High findings based on applicability and compensating controls. Scanner labels such as `wont-fix` are input to that review. The 64 High probe matches are open assessments. No residual risk exception or distribution is authorised.
- **CI:** Retain the read-only, secret-free, hosted discovery workflow for the bounded correction. It is not a product acceptance or release job. Remove it from the eventual main-target candidate or submit a separately reviewed implementation CI proposal. The submitted run includes `pipefail`; earlier evidence is supported by its raw console results.
- **Human decisions:** DEC-053 already authorises Gunicorn. No additional human decision is needed for the correction. Material residual risk acceptance and merging or publication remain separate.
- **Next gate:** [COORD-20261214-PO-010](AGENT_COORDINATION.md#coord-20261214-po-010--wp-002-recovery-design-correction).

### DEC-053 — Gunicorn production WSGI server for WP-002

- **Status:** Accepted by the human project owner on 2026-12-14. The owner explicitly approved Gunicorn in this chat in response to the PO recommendation. Authority is AGENTS.md §6.
- **Scope:** Use Gunicorn as the production WSGI server inside the WP-002 Django app container. Gunicorn 27.0.1 (MIT) was the version evaluated at discovery revision `0ac011c1d40194b76d4d27b8513f4da1f86aa669a0924e7a99f61b1ac2d30046`. Record and verify the actual pinned version and licence in the implementation evidence.
- **Remaining gates:** WP-002 implementation still awaits the corrected database roles, migration recovery, proxy boundaries, and driver/image evidence under [COORD-20261214-PO-008](AGENT_COORDINATION.md#coord-20261214-po-008--wp-002-design-review-and-correction-assignment). This decision does not extend to other new production dependencies, acceptance, merging or publication.

### WP-002 deployment discovery review — 2026-12-14

- **Disposition:** Discovery reviewed, design corrections required against `0ac011c1d40194b76d4d27b8513f4da1f86aa669a0924e7a99f61b1ac2d30046` ([PR #3](https://github.com/Patgart/AEGIS/pull/3)). Probe inputs were `41f78761a38ff8896ef4ca71852c75b0ef1c822db329f3bccbd8105e03353b5d`. WP-002 stays Proposed and implementation remains gated. The design commit contains no product implementation.
- **D-05:** Select PostgreSQL 18 from the official Debian-based image at design level. Keep the private network, digest pinning, SCRAM and data checksums. The amd64 probe supports this direction. Adoption requires the separated role model, selected digest verification and target-platform evidence. ADR-005 remains Proposed pending revisions.
- **D-04:** Prefer system libpq managed by Debian for the production proposal. Prove a single selected Psycopg variant, its actual linked libraries, patch and licence inventory, and target-platform builds. The binary-wheel probe demonstrates compatibility. It does not authorise a production fallback with bundled libraries missing from the package SBOM. [Psycopg installation options](https://www.psycopg.org/psycopg3/docs/basic/install.html).
- **D-07/D-13:** Select Caddy as the integrated candidate and retain the existing-proxy requirement and staged service sequence. The proposed existing-proxy trust and network design is returned for revision. ACME must name the operator's chosen issuer and pass local issuance and trust tests before claiming support. Reserve ADR-033 for the revised deployment proposal.
- **Proxy initialisation:** Permit the design to retain the separate, one-shot `proxy-init` on dedicated Caddy volumes only, with `CAP_CHOWN`, no network, no host bind/sensitive mount, no Docker socket and no recursive changes. Keep an operator-prepared ownership path for hosts where the init model cannot be used. This is a narrow design choice within NFR-010, not approval of the deployment.
- **DEC-028 (WP-002 portion):** Accept the one-shot migrator, advisory-lock direction and host-managed migrate-first sequence as principles. Require separate database roles, precise partial-progress recovery and verification before approval of the detailed design. Preserve the WP-003 API contract gate and WP-009 full recovery gate. [Django migration transactions](https://docs.djangoproject.com/en/6.1/topics/migrations/#transactions).
- **New production dependency:** Gunicorn 27.0.1 is the recommended WSGI server for this stack, based on the probe and its operationally simple fit. The human project owner subsequently approved this production dependency in DEC-053.
- **WP-001 integration:** Prefer a single main-target squash candidate containing precisely the accepted bootstrap tree plus its acceptance records (`9c265841a03d`). Keep intentional CI failure history and WP-002 probe changes outside that candidate. The DEV's local-only candidate and exact-tree equivalence must be verified on a named branch, with passing main-target CI, before an authorised merge. No integration or merge was authorised by this review.
- **Disposition record:** [COORD-20261214-PO-008](AGENT_COORDINATION.md#coord-20261214-po-008--wp-002-design-review-and-correction-assignment).

### WP-001 implementation acceptance — 2026-12-14

- **Accepted by PO** at [PR #3](https://github.com/Patgart/AEGIS/pull/3) head `75b44e1dd4909383e632628015a6671b434c363b124d6e1e48bd24ba56675f04`. The isolated replay generates a unique internal project name, refuses caller overrides and scopes Compose to the generated project. F-006 through F-009 are closed for the assigned bootstrap scope. DEC-026, DEC-027, ADR-001 and ADR-003 retain their earlier scopes.
- Acceptance evidence comprises the bootstrap's clean-checkout verification, exact-head green CI, previously verified intentional red on the unchanged workflow, source review and the correction's mock and real-daemon guard results. PO static checks revalidated the correction. This is package acceptance. It confers no merge or release authorisation.
- **Next gate:** Authorise WP-002 design discovery under [COORD-20261214-PO-007](AGENT_COORDINATION.md#coord-20261214-po-007--wp-001-acceptance-and-wp-002-design-assignment). Decide WP-002's PostgreSQL and driver, Caddy/existing proxy and deployment/migration proposals at their owning gates. DEC-028 is open for migration ownership and schema implications. Its API-contract portion remains a WP-003 decision.
- Continue to use PR #2 as the discovery record and PR #3 as the implementation review vehicle. Prepare a main-target integration proposal for the accepted tree without the deliberate failure history. Recheck the target diff and exact-candidate CI before an authorised merge.

### WP-001 preflight correction recheck — 2026-12-14

- Reviewed [PR #3](https://github.com/Patgart/AEGIS/pull/3) at `9e70fc27c87fd21b8236da289d0e0e1cf0c1582c08994bbf2f91c54f0b2580ff`. F-008 is resolved. The runner now refuses failed inventory or prerequisite checks before mutation. The outstanding F-006 requirement is per-run ownership (F-009), including the explicit project-name override. WP-001 remains **Changes Requested**. See [COORD-20261214-PO-006](AGENT_COORDINATION.md#coord-20261214-po-006--wp-001-recheck-and-replay-isolation-correction).
- D-10 exact-revision hosted CI passed. Backend manifest, lock and workflow are unchanged. The earlier deliberate red remains applicable. No architecture decision, licence decision, material-risk acceptance or merge authorisation changes. PR #2 stays open as the discovery record and PR #3 remains the implementation review vehicle.

### WP-001 bootstrap implementation review — 2026-12-14

- Reviewed [PR #3](https://github.com/Patgart/AEGIS/pull/3) at `1b219bb49898935cb4697e1cadaec93c92a5b1b2f8255df05a86487b143b073b`, based on `1b511aea84b45904b4b7f1d21930a384edc9dfe260ee982ecda0f60c809d3700`. Decision: **Changes Requested**. Bootstrap architecture approvals remain in their accepted scope. The next revision must close F-008 and the related F-006 acceptance gate.
- D-10 repository CI evidence is verified for this revision, including a green push run and pull-request runs, and the intentional red test on its own earlier revision. D-12 AGPL-3.0-only metadata is present. Neither result grants package acceptance.
- PR #3 remains a review vehicle and PR #2 stays open as a discovery record. After acceptance, use a separately reviewed candidate targeting `main` that contains the accepted final tree without preserving the intentional failure commit in mainline history. Recheck the exact integration diff and passing CI before a separately authorised merge.
- No new production dependency, security exception, or architectural change is approved. D-03/D-08 (WP-003), D-04/05/07 (WP-002) and D-06 (WP-008/015) remain deferred. See [COORD-20261214-PO-005](AGENT_COORDINATION.md#coord-20261214-po-005--wp-001-implementation-review-and-correction).

### DEC-027 — WP-001 readiness decision

- **Status:** Accepted for bounded WP-001 implementation by PO on 2026-12-14. Reviewed candidate `5f387d5589b8af961aef9ead5bc8810228ed9038757873d89e4b0a42a15c8777`, based on replay input `425af2b24a4870a8858c280cc6bb258dde84900cfab0867f2b2393cabbd42961`. [PR #2](https://github.com/Patgart/AEGIS/pull/2) head `c9bb16e35bbaf95f93c583db9a9f4f4f91114377c78be0cd53ac97080057e589` adds coordination and DEV status only.
- **D-02:** Accept Python 3.14 with Django 6.1 for bootstrap. Both Django 6.1.4 and 5.2.20 passed on the same recorded tuple and the verified package pins differ only at Django. Prefer 6.1 for mainstream support at bootstrap and a one-feature-release upgrade to 6.2 LTS. The alternative 5.2 LTS has security coverage through April 2028 and remains an option if the upgrade plan materially changes. Verify and lock the supported patch at implementation. Track review when Django 6.2 is released and complete the tested upgrade before 6.1 security support ends in December 2027. [Upstream support schedule](https://www.djangoproject.com/download/).
- **D-10:** Accept `actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803` on GitHub-hosted `ubuntu-24.04` as the first CI configuration, with credential persistence disabled and the existing least-privilege policy. The exact upstream source implements SHA-256 initialisation. Verify the actual checkout, commit identity, read-only permissions, required checks and a deliberately failing safe check in GitHub Actions before WP-001 acceptance. DEV could not read Actions settings. If the workflow cannot run, report the exact permission or environment blocker. [Pinned checkout implementation](https://github.com/actions/checkout/blob/d23441a48e516b6c34aea4fa41551a30e30af803/src/git-command-manager.ts).
- **ADR-003:** Accept only the Python and Django lines and the exact, hash-locked dependency method. Retain all other prior dispositions. D-03 and D-08 remain at WP-003, D-04/05/07 at WP-002, and D-06 at WP-008/015. None of the replay's other dependency pins are authorised for production by this decision.
- **Verification boundary:** F-001–F-005 are closed as discovery findings. F-006 is tracked for WP-001 implementation and must be fixed before the replay runner is rerun or offered as a normal development command. WP-001 acceptance requires its own revision-specific implementation and CI evidence. See [COORD-20261214-PO-004](AGENT_COORDINATION.md#coord-20261214-po-004--wp-001-discovery-re-review-and-bootstrap-assignment).

### DEC-027 — WP-001 discovery review

Historical first-round disposition. See the readiness decision above for the current state.

- **Disposition:** Discovery reviewed. Partial decisions below apply to the proposal at `e9df9fdd33f5828c249f3a6944b68b2e29cb1b09a95ed00056a19ebcc2fef9b3` ([PR #2](https://github.com/Patgart/AEGIS/pull/2), base `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1`). DEC-027 stays Proposed pending corrections. WP-001 implementation is gated.
- **Authority:** PO approves architecture and engineering conventions within the existing product baseline. No material production-dependency change, extra mandatory service, public release, or risk exception was authorised. Revisit human authority if a later proposal changes the confirmed baseline.

| Item | PO decision |
|---|---|
| D-01 | Accept Python 3.14 as the bootstrap runtime line. Validate the actual patch and build in the revision-specific lock and CI evidence. |
| D-02 | Request revision. Compare Django 6.1 and 5.2 LTS on the same supported Python and DRF tuple, based on clean or accurately scoped evidence and a concrete support and upgrade plan. Keep the 6.2 upgrade as a proposal until upstream availability. |
| D-03 | Defer generator and API contract adoption to WP-003. If the intended generator is used in bootstrap, document the support gap and provide a supported fallback or narrow its use to the discovery fixture. |
| D-04 | Defer binary versus system libpq packaging to WP-002. Candidate metadata is sufficient for comparison. Document bundled libraries, their patch ownership, and how the distributed artifact satisfies source, notice and replacement obligations. |
| D-05 | Retain PostgreSQL 18 as the leading candidate. WP-002 decides the image, storage/migration design and exact pins. |
| D-06 | Retain Celery/Valkey for design screening. Defer broker, scheduler and transport settings to WP-008/015 under DEC-033. Exclude django-celery-beat from the Django 6.1 candidate tuple. |
| D-07 | Retain Caddy as the leading candidate. Defer the exact image and both proxy paths to WP-002. |
| D-08 | Keep TypeScript 6.0 as the candidate tested for linting. Do not select TypeScript 7 with the observed lint toolchain. Defer Node 26 and exact frontend toolchain adoption to WP-003, with a reproducible build against the intended Node version. |
| D-09 | Approve the lockfile, hashed export and image digest policy. Actual lock/export verification and version selection remain tied to the owning package. |
| D-10 | Approve least-privilege CI and phased audit/SBOM policy. Require SHA-256-capable pinned checkout with credential persistence disabled and an evidenced failure path at WP-001 implementation review. Discovery must identify the checkout candidate and a runner or report a concrete blocker. |
| D-11 | Approve the proposed repository layout and command categories. Verify canonical commands in a clean checkout after implementation is authorised. |
| D-12 | Apply the human-approved AGPL-3.0-only identifier to project notices and applicable package metadata once implementation is authorised. Actual metadata remains a WP-001 acceptance check. |
| D-13 | Approve staged service introduction as architectural sequencing. WP-002 owns proxy/app/db and controlled migrations. WP-008 introduces worker/scheduler/broker with reliability checks. Detailed deployment design remains gated. |
| ADR-001 | Accept the modular monolith, shared engines and one shared app/worker image as the design baseline. Job state remains authoritative in PostgreSQL. Protected files, configuration and key material retain their separate recovery requirements. |
| ADR-003 | Keep Proposed pending the corrected version evidence and explicit bootstrap versus later-package dependency boundaries. |

**Review evidence:** [Probe sources and logs](https://github.com/Patgart/AEGIS/tree/e9df9fdd33f5828c249f3a6944b68b2e29cb1b09a95ed00056a19ebcc2fef9b3/docs/architecture/wp-001-evidence), [Django support table](https://www.djangoproject.com/download/), [Psycopg 3 packaging](https://www.psycopg.org/psycopg3/docs/basic/install.html), [GitHub checkout implementation](https://github.com/actions/checkout/blob/main/src/git-command-manager.ts). Findings and verification are recorded in [the review response](AGENT_COORDINATION.md#coord-20261214-po-003--wp-001-discovery-review-and-correction-assignment).

### DEC-026 — Select AGPL-3.0-only

- **Status:** Accepted on 2026-12-14 by the human project owner in the Product Owner initialisation follow-up. The owner explicitly confirmed AGPL-3.0-only for AEGIS. This resolves the exact variant under DEC-007 and ADR-026.
- **Scope:** AEGIS uses version 3 of the GNU Affero General Public License only. Apply this choice to project-specific notices, SPDX metadata and the DEC-027 dependency licence assessment. Review external dataset and dependency obligations separately.
- **PO reaffirmation (2026-12-15 UTC):** The human owner delegated the application licence choice and asked that AEGIS be open source. Retain `AGPL-3.0-only`, an OSI-approved network copyleft licence suited to self-hosted web software. Preserve upstream terms and attribution for separately licensed components, including the upstream Caddy launcher if used. The application licence choice carries no approval to adopt or distribute the derived images. See [COORD-20261215-PO-002](AGENT_COORDINATION.md#coord-20261215-po-002--dependency-version-and-application-licence-direction) and the [OSI licence record](https://opensource.org/license/agpl-3.0).
- **Evidence:** [COORD-20261214-PO-002](AGENT_COORDINATION.md#coord-20261214-po-002--confirm-the-agpl-spdx-variant). Baseline 67ee825daf79f031cea4153363a5dafc0eb57b6ff3ed7ce330de70482bb2eec4 plus this governance revision.
- **Follow-up:** DEV aligns project-specific metadata within approved WP-001 implementation. PO reviews the metadata before WP-001 acceptance. WP-001 implementation remains gated pending DEV discovery evidence and PO review of DEC-027 and applicable ADRs.

### DEC-052 — Authorise WP-001 architecture discovery

- **Status:** Accepted by PO on 2026-12-14 against repository baseline 67ee825daf79f031cea4153363a5dafc0eb57b6ff3ed7ce330de70482bb2eec4 and the governance working-tree changes documented in COORD-20261214-PO-001.
- **Decision:** Prioritise WP-001 and authorise repository/toolchain inspection, draft technical proposals and disposable compatibility probes in an authorised environment. The parent package remains Proposed pending implementation readiness. DEV submits evidence before the PO reviews consequential choices.
- **Product constraints:** Apply the existing single-organisation, single-host Compose, out-of-path core, minimal mandatory service and read-only integration requirements. Apply NFR-010 and ADR-019 throughout. Future HA readiness means documenting extension points and failure modes while retaining a single-host default.
- **Application and persistence:** Django/DRF and compiled React/TypeScript/Vite are coherent candidates for a modular monolith. Validate supported runtime and framework combinations, clean reproducible builds and the shared app/worker image. Keep the production frontend free of a separate Node.js service. Retain PostgreSQL as the candidate authoritative store and assess migration and backup implications before adding datastore services.
- **Workers and scheduling:** Validate the exact Celery, Kombu, client, Valkey and Beat combination. The proposal must explain acknowledgement/redelivery, restart and durable state ownership. Keep durable job and result records independent of the broker. Full reliability evidence belongs to WP-008/015. [Celery transport documentation](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html).
- **Containers and resources:** Evaluate Caddy and the existing-proxy path, private database/broker networks, least privilege and one migration runner. Compare the candidate topology with a smaller first deployable slice and justify introducing each service in its owning package. Record CPU/RAM observations with test conditions if measured. The 2–4 GB and 1,000-domain targets remain unverified.
- **Updates and recovery:** Describe a host-initiated update with controlled migrations and a rollback/recovery path. Align database, files, configuration and recoverable key material. Choose and test the backup design in WP-009. Establish signing trust at WP-010 or before public distribution, whichever occurs first. [PostgreSQL backup documentation](https://www.postgresql.org/docs/current/backup.html).
- **Open gates:** The human project owner resolved DEC-026 on 2026-12-14. The root LICENSE contains the AGPLv3 text, including an appendix example. Project-specific metadata alignment is a WP-001 implementation deliverable. DEC-027 and technical ADRs remain pending evidence. Screen ADR-004/005/006 now for compatibility implications and review their detailed adoption at WP-003/002/008. DEC-028 through DEC-034 gate their affected contracts and designs in backlog order.
- **Follow-up:** DEV returns the proposal and evidence in a decision request. PO records explicit dispositions and authorises eligible implementation. No residual risk exception or distribution authorisation was granted.

### Governance reconciliation — 2026-12-14

- Aligned the roadmap's DEC-032 egress gate to WP-007 and its DEC-042 DNSSEC gate to the WP-031 DANE prerequisite. Retained broader DNSSEC validation at WP-038.
- Aligned the early signing trust gate with DEC-050 and the WP-010 core outage verification with NFR-005 and RSK-040. Marked the unrestricted Docker socket prohibition as confirmed while retaining WP-002 design review.
- Confirmed the 227 requirement/acceptance IDs and the 186 direct requirement-to-package milestone assignments through static document checks. No change to requirement definitions or milestone allocations was needed.

### DEC-086 — Product Owner handover and multi-developer assignment rule (2026-12-26)

- **Human decision (project owner, Patrick Zander):** the AEGIS Product Owner role moves to the Claude session of the project thread "Run Product Owner reviews and assignments" (project chan_01PkdUahqds8Qtc1xLs64VYX). The previous PO session's paused status stands; this record supersedes only its automation pause.
- **Developers:** up to five developers may work together on one work package. The PO decides per package whether parts are independent enough to run in parallel, and uses fewer when they would collide. Each part needs a clear boundary, a named integrator, and a PO-approved scope. This overrides the one-primary-stream default in AGENTS.md §5 and DELIVERY.md for that purpose only.
- **Not covered:** merging, publishing, releases, risk acceptance, production access and licence or scope changes remain human-reserved (AGENTS.md §6). Acceptance still requires PO verification of the exact revision, CI and evidence.
- **Automation:** hourly PO review, scheduled at minute 0 to 3 past the hour, so decisions land before the developers' :20 runs. Silent when nothing is new.
- **Current application:** WP-004 keeps one DEV stream for PO-004 product integration (DEV-103, PR #9). Parts of that integration share the product shell, identity, bundle and suite, so a split would collide. WP-005 implementation stays gated on WP-004 acceptance. No extra developer threads started.
