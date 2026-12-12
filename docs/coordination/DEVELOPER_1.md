# Developer 1 work packages

## WP-001 Runtime and CI foundation

**Work Package ID** WP-001

**Title** Runtime and CI foundation

**Priority** P0

**Assigned Developer** Developer 1

**Status** Ready for Review

**Objective** Establish the smallest reproducible application runtime.

**Business Value** Provide a stable deployment target and verify the startup path.

**Scope** FastAPI skeleton, PostgreSQL, Alembic entry point, loopback Compose, health and shared CI workflow entry.

**Out of Scope** Tenant schema, auth, broker, distributed runtime, production exposure and frontend implementation.

**Functional Requirements** AEGIS-ARCH-001 and AEGIS-OPS-001. Launch core and run migrations using documented commands.

**Non-Functional Requirements** Select supported pinned versions, record image/lockfile provenance and expose repeatable CI commands.

**Security Requirements** SC-04/06. Separate DB roles, private DB, injected secrets and non-privileged app process. Restrict CI credentials.

**Dependencies** ADR-0001. Coordinate shared workflow integration with WP-002.

**Affected Components** Backend skeleton, deployment manifests, database and shared workflow.

**Interface Contracts** GET health endpoints and same-origin local entry per [interfaces](../architecture/INTERFACES.md). The frontend check runs independently of WP-001.

**Implementation Deliverables** Container build, Compose file, minimal migration and back-end/build smoke CI job.

**Testing Requirements** Fresh Linux Compose, repeat migration, restart readiness and test DB interruption. Inspect bind addresses and identity separation. Validate CI permissions.

**Documentation Requirements** Document install, architecture, expected ports, config placeholders and failure diagnosis.

**Acceptance Criteria** AC-01 foundation subset. With a clean DB, migration exits zero twice and creates one current revision. Liveness stays healthy while readiness returns 503 during DB outage. DB has no host exposure; API host bind is loopback. Backend CI and pinned inventory are recorded.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive independent Product Owner review and record the Product Owner decision against the tested revision.

**Risks** Windows operator convenience may differ from Linux reference behavior.

**Open Questions** Which supported Ubuntu LTS and image versions should be pinned? Record selections and support rationale in the PR.

**Required Approvals** ADR-0001 permits baseline. PO reviews runtime choices before accepting the package. Any extra service requires ADR review.

## WP-003 Identity and tenant boundary

**Work Package ID** WP-003

**Title** Identity and tenant boundary

**Priority** P0

**Assigned Developer** Developer 1

**Status** Accepted for the synthetic baseline

**Objective** Implement local access, tenant membership and storage isolation.

**Business Value** Support standalone installations with accountable tenant roles.

**Scope** Local account and tenant provisioning, one-time bootstrap, sessions, membership admin and protected tenant transaction context.

**Out of Scope** SSO, service accounts, recovery UI, report processing and external connector credentials.

**Functional Requirements** AEGIS-FR-001 and AEGIS-SEC-001. Document instance admin, tenant admin and viewer permissions. Prevent last-admin removal.

**Non-Functional Requirements** Fail closed and support safe concurrent bootstrap and pooled DB reuse.

**Security Requirements** SC-01/05. Maintain secure password hashing, session expiry/revocation, CSRF, bounded login and runtime role isolation.

**Dependencies** WP-001 and approved ADR-0002. The Product Owner reviews client contract and evidence.

**Affected Components** Identity, PostgreSQL migrations, authorization, OpenAPI and operator bootstrap.

**Interface Contracts** Publish versioned session/membership schema, capability matrix and mock responses. Freeze audit envelope with WP-006.

**Implementation Deliverables** Account/tenant/membership schema and routes, bootstrap and provisioning entry points, session middleware and PostgreSQL policy evidence.

**Testing Requirements** Role permission matrix, expired/revoked sessions, concurrent bootstrap and membership transitions, two-tenant real-PostgreSQL and CSRF tests.

**Documentation Requirements** Document roles, lifecycle, required migrations and safe recovery.

**Acceptance Criteria** AC-02/03 pass. A viewer cannot mutate membership, the final admin survives concurrent removal attempts and a pooled request with no tenant sees no tenant-owned rows. Test audit events via the agreed envelope.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive independent Product Owner review and record the Product Owner decision against the tested revision.

**Risks** Custom authorization and pooled connections increase isolation risk.

**Open Questions** Finalize lock/transaction and bootstrap details in ADR-0002.

**Required Approvals** PO acceptance of ADR-0002 before development and Product Owner review of OpenAPI compatibility.

### WP-003 availability follow-up

**Status** Accepted for the synthetic preview. The process-wide Argon2 bound was verified in the single API-process deployment at startup and under concurrent sign-in. [PR #18](https://github.com/Patgart/AEGIS/pull/18) · [Acceptance register](../quality/ACCEPTANCE_REGISTER.md)

## WP-004 Domain inventory and verification

**Work Package ID** WP-004

**Title** Domain inventory and verification

**Priority** P0

**Assigned Developer** Developer 1

**Status** Ready for Review

**Objective** Add a tenant-scoped inventory with DNS TXT proof.

**Business Value** Associate future telemetry with independently verified administrative control.

**Scope** List and create domains, issue and replace a challenge, confirm verification and return safe failure states.

**Out of Scope** Subdomain enumeration, scheduled scanning, automatic DNS changes and reports.

**Functional Requirements** AEGIS-FR-002. Normalize and validate names, implement bounded cursor list and typed results.

**Non-Functional Requirements** Define bounded deadline and retries for DNS. Detect concurrent success/replay, and document initial lookup policies.

**Security Requirements** SC-01/03/04. Tenant and domain bound, expiring, single-use challenge. Allow DNS reads only.

**Dependencies** WP-003 and agreed audit envelope. The Product Owner reviews changes to the domain OpenAPI.

**Affected Components** Domain module, tenant-aware migration, resolver adapter, OpenAPI.

**Interface Contracts** Publish domain, challenge and verify schema with deterministic fixtures. In production resolver and network behavior use approved adapter rules.

**Implementation Deliverables** Domain routes and migration, fake resolver fixture and audit integration for verification state changes.

**Testing Requirements** Test correct, missing, expired, wrong and repeated challenges, resolver failure, concurrent verification, normalization and cross-tenant access.

**Documentation Requirements** Document how to verify ownership, error meanings, resolver configuration and normalization.

**Acceptance Criteria** AC-04 and relevant AC-02 cases pass. Correct TXT moves pending to verified once. Every other case preserves state. Verify no DNS write code path or credentials are present.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive independent Product Owner review and record the Product Owner decision against the tested revision.

**Risks** DNS caching and normalization can delay or confuse operator results.

**Open Questions** Choose TTLs, privacy policy for resolver and handling of legitimate multi-tenant domain claims under documented model.

**Required Approvals** PO reviews any resolver service addition and reviews contract compatibility before handoff.

**Implementation evidence** The domain API and operator-configured resolver are merged. D2 signed off on the contract. D1 supplies the runtime AC-04 and resolver boundary evidence in WP-007 for PO acceptance. [Domain API](https://github.com/Patgart/AEGIS/pull/13) · [Resolver](https://github.com/Patgart/AEGIS/pull/14)

## WP-006 Audit and recovery baseline

**Work Package ID** WP-006

**Title** Audit and recovery baseline

**Priority** P0

**Assigned Developer** Developer 1

**Status** Accepted for the synthetic baseline

**Objective** Record administrative actions and prove recoverability with synthetic data.

**Business Value** Support operator diagnosis and recovery from core data loss.

**Scope** Scoped audit persistence, startup/dependency diagnostics, backup and isolated restore rehearsal.

**Out of Scope** Enterprise-grade high availability, export UI, real-data backup policy and offsite provider onboarding.

**Functional Requirements** AEGIS-OPS-001 and AEGIS-SEC-001. Deliver scoped audit events and a reproducible recovery sequence.

**Non-Functional Requirements** Record elapsed restore, outage behavior and log correlation with declared environment.

**Security Requirements** SC-05/07. Redact secrets, scope audit access, encrypt backups and store keys separately.

**Dependencies** WP-001, WP-003 and stable audit contract. WP-004 uses it for domain actions.

**Affected Components** Audit module, database roles, operational scripts and runbook.

**Interface Contracts** Use canonical audit envelope in [interfaces](../architecture/INTERFACES.md). Integrate domain events using the same schema.

**Implementation Deliverables** Audit persistence and service wiring, sample deployment config and backup/restore runbook.

**Testing Requirements** Assert audit fields and absence of secrets. Restore into an isolated synthetic environment and verify representative counts, role boundaries and application health.

**Documentation Requirements** Document operator access, events, secrets, restore prerequisites and known downtime.

**Acceptance Criteria** For the agreed baseline actions (bootstrap, membership changes and domain verification), success is attributable and permission failures have safe audit evidence. A restored instance passes readiness and preserves tenant separation. Publish timed evidence.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive independent Product Owner review and record the Product Owner decision against the tested revision.

**Risks** Recovery timing and audit retention are unmeasured until rehearsed.

**Open Questions** Production RPO/RTO and retention remain DR-001/DR-002.

**Required Approvals** PO reviewed the synthetic recovery baseline. The human owner determines real-data policy before pilot.

**Acceptance evidence** WP-006 merged as `976a118`. The 50-check Linux rehearsal verified tenant and domain isolation, concurrent backup publication, and loopback recovery under conflicting Compose settings. [PR #15](https://github.com/Patgart/AEGIS/pull/15) · [Restore CI](https://github.com/Patgart/AEGIS/actions/runs/48724886173/job/149779898275)

## WP-007 Core integration and operator handoff

**Status** Accepted for the synthetic Phase 1 preview. Developer 1 owns the package, its operations guides and the frontend and backend checks following the handoff on 2026-12-11.

**Requirements** AEGIS-TEST-001, AEGIS-DOC-001 and AEGIS-NFR-001. ADR-0001 and ADR-0002 govern the preview.

**Acceptance** Rehearse a fresh loopback stack with two synthetic tenants and controlled TXT responses. Verify deployment and migrations, tenant isolation, session handling, DNS verification, keyboard access and isolated restore. In Firefox, verify sign-in and the first authenticated tenant read at the configured origin, plus the denial at an alternate hostname. Use sanitized evidence tied to the tested revision. [Operator walkthrough](../operations/PHASE1_PREVIEW.md) · [Acceptance register](../quality/ACCEPTANCE_REGISTER.md)

**Developer 1 follow-ups**

- Calibrate the domain-list benchmark after DR-001 confirms the reference host and workload. Record dataset size, concurrency, error rate, latency percentiles and query plans.
- Maintain both live browser suites and the restore rehearsal. Track whether sign-in saturation merits a separate request-backpressure package using representative load evidence.
- Continue Phase 2 preparation in the assignments below.

## Phase 2 preparation for WP-008 and WP-009

**Owner** Developer 1

**Status** Accepted for synthetic architecture preparation in [PO-025](../quality/ACCEPTANCE_REGISTER.md#po-025--phase-2-preparation-accepted).

| Task | Disposition |
| --- | --- |
| P2-01 · Benchmark isolation and cleanup | Accepted. The scoped runner and cleanup regression cover completion, interruption and reported cleanup failure. |
| P2-02 · Durable intake | Accepted for the design baseline. The prototype commits a pending payload before acknowledgment. |
| P2-03 · Queue evidence | Accepted for sandbox comparison. Reference capacity depends on DR-001. |
| P2-04 · WP-009 consumer contract | Draft accepted for planning. Publish the final WP-008 states and fixture contract before implementing WP-009. |
| P2-05 · Restore and resubmit | Accepted in the synthetic prototype. Repeat against the WP-008 implementation before acceptance. |

## WP-008 Bounded aggregate ingestion

**Owner** Developer 1

**Status** Accepted for synthetic ingestion under [PO-030](../quality/ACCEPTANCE_REGISTER.md#po-030--wp-008-acceptance-and-wp-009-release). Includes the AC-06 API slice, AC-07, tenant isolation and the AC-09 pending-payload and logical recovery slice. DR-002 remains open for real data and normalized-data retention.

| Task | Status | Completion evidence |
| --- | --- | --- |
| WP-008-01 · Intake and shared contract | Accepted for synthetic scope | Merged in #25. Intake defaults off and production opt-in is refused until DR-002 is resolved. Preserve the tenant-scoped atomic intake, requeue and Phase 1 contract checks. |
| WP-008-02 · Bounded parsing and admission | Accepted for synthetic scope | #26 validates the complete aggregate before storage and preserves date-scoped identity, numeric bounds and tenant-scoped verified-domain admission. |
| WP-008-03 · Worker and recovery | Accepted for synthetic scope | #30 passed claim, reclaim, retry, expiry and logical restore with one effect after resubmission. Run the role preflight on an existing volume before applying revision 0008. |
| WP-008-04 · Acceptance evidence | Accepted | Strict traceability, operator steps, and the approved consumer contract and fixtures shipped in #33. |
| WP-008-05 · Isolate upload capacity from database capacity | Accepted | Streaming and waiting do not hold a database connection. The persistence transaction rechecks access. CI passed the stalled-upload and membership-revocation scenarios. |
| WP-008-06 · Enforce report identity and admission at the contract boundary | Accepted | #26 covers unsupported content across raw, gzip and zip, with no intake, payload or job stored. |
| WP-008-07 · Persist denial audit after upload recheck | Accepted | #29 merged after the one-connection denial audit and admission regressions passed together. |
| WP-008-08 · Separate worker database privileges | Accepted for synthetic Compose scope | Dedicated worker identity and secret, API execution denied, and worker cross-tenant claims verified. |
| WP-008-09 · Preserve pending expiry progress | Accepted for synthetic scope | The independent sweep progresses past locked rows and across batches, continues during long processing and reports overdue payloads. |
| WP-008-10 · Validate manually provisioned role separation | Accepted | [#39](https://github.com/Patgart/AEGIS/pull/39) verifies rejection and recovery on `0008` without privilege or revision changes on refusal. Maintain the migration, worker startup and deployment preflight regressions. |
| WP-008-11 · Correct reports worker health reporting | Accepted | [#37](https://github.com/Patgart/AEGIS/pull/37) passed live worker health and fixture preservation. Maintain the Compose checks with the worker tests. |

The synthetic ingestion baseline, reviewed fixtures and worker safeguards are on `main`. [PO-035](../quality/ACCEPTANCE_REGISTER.md#po-035--existing-database-role-guard-acceptance)

## WP-009 Analytics workflow

**Owner** Developer 1

**Status** Accepted for synthetic AC-06 manual upload and AC-08 under [PO-032](../quality/ACCEPTANCE_REGISTER.md#po-032--analytics-and-live-upload-acceptance). Use the approved [consumer contract](../api/WP009_CONSUMER_CONTRACT.md) and [fixture catalog](../../backend/tests/fixtures/reports/README.md). Scope covers AC-08 and the manual upload portion of AC-06.

| Task | Status | Completion evidence |
| --- | --- | --- |
| WP-009-01 · Analytics API | Accepted | #34 verified exact fixture and large counts, maximum supported UTC date and bounded record cursors. |
| WP-009-02 · Report upload and analytics UI | Accepted | #35 fixed delayed paging and corrected expired and restored upload guidance. The retargeted branch passed against merged #34. |
| WP-009-03 · Integrated acceptance evidence | Accepted | The checked-in suite covers both approved fixtures, exact summary and source totals, evidence drill-down, duplicate handling, unverified-domain exclusion and tenant separation. [Evidence](../quality/WP009_EVIDENCE.md) |
| WP-009-04 · Synthetic operator walkthrough | Changes Required | In [#44](https://github.com/Patgart/AEGIS/pull/44), verify per-run volume ownership before failed-start cleanup. Leave unverified volumes in place on lookup failure or label mismatch. Add disposable CI cases for both refusal and successful cleanup of owned resources. Reservation, loopback binding, and normal and recovered cleanup passed. [PO-037](../quality/ACCEPTANCE_REGISTER.md#po-037--walkthrough-isolation-re-review) |

[PO-031 review](../quality/ACCEPTANCE_REGISTER.md#po-031--wp-009-analytics-and-manual-upload-review)

**Handoff** The project owner finished testing the local demo. Dev 1 owns the WP-009-04 failed-start rollback fix and its regression evidence.

**External decisions** DR-002 governs real-data intake, pending payload lifetime and supported backups. DR-001 governs reference performance and recovery targets.
