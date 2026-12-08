# Developer 1 work packages

## WP-001 Runtime and CI foundation

**Work Package ID** WP-001

**Title** Runtime and CI foundation

**Priority** P0

**Assigned Developer** Developer 1

**Status** Ready for Development

**Objective** Establish the smallest reproducible application runtime.

**Business Value** Give both developers a stable deployment target and verify the startup path.

**Scope** FastAPI skeleton, PostgreSQL, Alembic entry point, loopback Compose, health and shared CI workflow entry.

**Out of Scope** Tenant schema, auth, broker, distributed runtime, production exposure and frontend implementation.

**Functional Requirements** AEGIS-ARCH-001 and AEGIS-OPS-001. Launch core and run migrations using documented commands.

**Non-Functional Requirements** Select supported pinned versions, record image/lockfile provenance and expose repeatable CI commands.

**Security Requirements** SC-04/06. Separate DB roles, private DB, injected secrets and non-privileged app process. Restrict CI credentials.

**Dependencies** ADR-0001. Coordinate shared workflow integration with WP-002.

**Affected Components** Backend skeleton, deployment manifests, database and shared workflow.

**Interface Contracts** GET health endpoints and same-origin local entry per [interfaces](../architecture/INTERFACES.md). D2 supplies a separate frontend check command. During early integration use an explicit frontend handoff, so WP-001 can run without a circular dependency.

**Implementation Deliverables** Container build, Compose file, minimal migration and back-end/build smoke CI job.

**Testing Requirements** Fresh Linux Compose, repeat migration, restart readiness and test DB interruption. Inspect bind addresses and identity separation. Validate CI permissions.

**Documentation Requirements** Document install, architecture, expected ports, config placeholders and failure diagnosis.

**Acceptance Criteria** AC-01 foundation subset. With a clean DB, migration exits zero twice and creates one current revision. Liveness stays healthy while readiness returns 503 during DB outage. DB has no host exposure; API host bind is loopback. Backend CI and pinned inventory are recorded.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** Windows operator convenience may differ from Linux reference behavior.

**Open Questions** Which supported Ubuntu LTS and image versions should be pinned? Record selections and support rationale in the PR.

**Required Approvals** ADR-0001 permits baseline. PO reviews runtime choices before accepting the package. Any extra service requires ADR review.

## WP-003 Identity and tenant boundary

**Work Package ID** WP-003

**Title** Identity and tenant boundary

**Priority** P0

**Assigned Developer** Developer 1

**Status** Ready for Review (implementation complete, PO acceptance pending)

**Objective** Implement local access, tenant membership and storage isolation.

**Business Value** Support standalone installations with accountable tenant roles.

**Scope** Local account and tenant provisioning, one-time bootstrap, sessions, membership admin and protected tenant transaction context.

**Out of Scope** SSO, service accounts, recovery UI, report processing and external connector credentials.

**Functional Requirements** AEGIS-FR-001 and AEGIS-SEC-001. Document instance admin, tenant admin and viewer permissions. Prevent last-admin removal.

**Non-Functional Requirements** Fail closed and support safe concurrent bootstrap and pooled DB reuse.

**Security Requirements** SC-01/05. Maintain secure password hashing, session expiry/revocation, CSRF, bounded login and runtime role isolation.

**Dependencies** WP-001 and approved ADR-0002. D2 reviews client contract and evidence with D1.

**Affected Components** Identity, PostgreSQL migrations, authorization, OpenAPI and operator bootstrap.

**Interface Contracts** Publish versioned session/membership schema, capability matrix and mock responses. Freeze audit envelope with WP-006.

**Implementation Deliverables** Account/tenant/membership schema and routes, bootstrap and provisioning entry points, session middleware and PostgreSQL policy evidence.

**Testing Requirements** Role permission matrix, expired/revoked sessions, concurrent bootstrap and membership transitions, two-tenant real-PostgreSQL and CSRF tests.

**Documentation Requirements** Document roles, lifecycle, required migrations and safe recovery.

**Acceptance Criteria** AC-02/03 pass. A viewer cannot mutate membership, the final admin survives concurrent removal attempts and a pooled request with no tenant sees no tenant-owned rows. Test audit events via the agreed envelope.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** Custom authorization and pooled connections increase isolation risk.

**Open Questions** Finalize lock/transaction and bootstrap details in ADR-0002.

**Required Approvals** PO acceptance of ADR-0002 before development and D2 review of the OpenAPI handoff.

## WP-004 Domain inventory and verification

**Work Package ID** WP-004

**Title** Domain inventory and verification

**Priority** P0

**Assigned Developer** Developer 1

**Status** Blocked

**Objective** Add a tenant-scoped inventory with DNS TXT proof.

**Business Value** Associate future telemetry with independently verified administrative control.

**Scope** List and create domains, issue and replace a challenge, confirm verification and return safe failure states.

**Out of Scope** Subdomain enumeration, scheduled scanning, automatic DNS changes and reports.

**Functional Requirements** AEGIS-FR-002. Normalize and validate names, implement bounded cursor list and typed results.

**Non-Functional Requirements** Define bounded deadline and retries for DNS. Detect concurrent success/replay, and document initial lookup policies.

**Security Requirements** SC-01/03/04. Tenant and domain bound, expiring, single-use challenge. Allow DNS reads only.

**Dependencies** WP-003 and agreed audit envelope. D2 reviews domain OpenAPI early.

**Affected Components** Domain module, tenant-aware migration, resolver adapter, OpenAPI.

**Interface Contracts** Publish domain, challenge and verify schema with deterministic fixtures. In production resolver and network behavior use approved adapter rules.

**Implementation Deliverables** Domain routes and migration, fake resolver fixture and audit integration for verification state changes.

**Testing Requirements** Test correct, missing, expired, wrong and repeated challenges, resolver failure, concurrent verification, normalization and cross-tenant access.

**Documentation Requirements** Document how to verify ownership, error meanings, resolver configuration and normalization.

**Acceptance Criteria** AC-04 and relevant AC-02 cases pass. Correct TXT moves pending to verified once. Every other case preserves state. Verify no DNS write code path or credentials are present.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** DNS caching and normalization can delay or confuse operator results.

**Open Questions** Choose TTLs, privacy policy for resolver and handling of legitimate multi-tenant domain claims under documented model.

**Required Approvals** PO reviews any resolver service addition and D2 approves contract compatibility before handoff.

## WP-006 Audit and recovery baseline

**Work Package ID** WP-006

**Title** Audit and recovery baseline

**Priority** P0

**Assigned Developer** Developer 1

**Status** Blocked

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

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** Recovery timing and audit retention are unmeasured until rehearsed.

**Open Questions** Production RPO/RTO and retention remain DR-001/DR-002.

**Required Approvals** PO reviews synthetic runbook. Human owner determines real-data policy before pilot.
