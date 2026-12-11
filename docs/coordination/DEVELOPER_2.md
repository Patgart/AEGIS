# Developer 2 work packages

## WP-002 Frontend and CI foundation

**Work Package ID** WP-002

**Title** Frontend and CI foundation

**Priority** P0

**Assigned Developer** Developer 2

**Status** Accepted for the synthetic baseline

**Objective** Set up an accessible application shell and stable local frontend checks.

**Business Value** Provide a predictable UI baseline and give integration work a runnable test surface.

**Scope** React/TypeScript/Vite scaffold, same-origin API adapter shape, shell, theme support, fixtures and frontend CI commands.

**Out of Scope** Live authentication, dashboards, chart dependencies and edits to shared workflow/Compose.

**Functional Requirements** AEGIS-TEST-001 and AEGIS-DOC-001. Single documented compile/build/check path and fixture contract setup.

**Non-Functional Requirements** Pin Node/tool versions and lockfiles. Verify keyboard interaction, focus visibility and 360 px/desktop layouts.

**Security Requirements** SC-06. Synthetic fixtures, no secrets in bundled config, least-privilege shared CI integration.

**Dependencies** ADR-0001. Work concurrently with WP-001. D1 owns shared workflow entry point.

**Affected Components** Frontend workspace, fixture files and local CI scripts.

**Interface Contracts** Use versioned prefix and same-origin client. Provide frontend build artifact path and exact CI commands to D1.

**Implementation Deliverables** Buildable shell, dependency inventory, build/typecheck/lint/test commands and shared-check handoff.

**Testing Requirements** Run clean lockfile install and frontend checks. Check skip/focus/theme interactions with browser/keyboard evidence.

**Documentation Requirements** Document prerequisites, commands, synthetic fixtures and handoff.

**Acceptance Criteria** Clean install and production build complete with lockfile, theme switch persists, keyboard reaches primary landmarks and the shell fits 360 px without horizontal scrolling. D1 can call the recorded commands independently.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** UI tooling can expand packages and build maintenance early.

**Open Questions** Choose minimal accessible primitives and justify any extra UI dependencies.

**Required Approvals** ADR-0001 scope. PO reviews significant framework additions. D1 validates workflow integration.

**Implementation evidence** The linked [initialization report](../../frontend/INITIALIZATION_REPORT.md) records the current contract review, Windows clean install, six transport tests and four Chromium checks. The [frontend handoff](../../frontend/README.md) supplies the CI commands and artifact path. Developer 1 integrated Linux checks and static serving in PR #7. The frontend and Compose smoke passed at edf5fb7 in [CI run 15](https://github.com/Patgart/AEGIS/actions/runs/48048197233). The Product Owner accepted the integrated foundation for the synthetic baseline.

## WP-005 Administration interface

**Work Package ID** WP-005

**Title** Administration interface

**Priority** P0

**Assigned Developer** Developer 2

**Status** Accepted for the synthetic baseline

**Objective** Make session, account membership and verified domains usable from the browser.

**Business Value** Let operators complete authorized setup without direct API calls.

**Scope** Sign-in/out, tenant selection, permitted membership actions, domain list/create and proof workflow with accessible states.

**Out of Scope** React implementation of server-side authorization, external IdP, exports, analytics and DNS changes.

**Functional Requirements** AEGIS-UX-001. Render per-role workflows and usable pending, expired, unavailable, verified and unauthorized states.

**Non-Functional Requirements** Keyboard accessible, responsive light/dark layouts and visible error/focus states.

**Security Requirements** SC-01/02. Never persist or display sensitive session material. Clear scoped state on tenant change and discard stale responses.

**Dependencies** WP-002 and agreed Phase 1 OpenAPI/fixtures. Start against fixtures when approved. Real integration requires WP-003 and WP-004.

**Affected Components** Frontend routes/components, API client types and UI tests.

**Interface Contracts** Consume versioned session, membership and domain schema from D1. Report schema issues in shared PR before changing client assumptions.

**Implementation Deliverables** Usable workflows with test evidence and type/fixture integration.

**Testing Requirements** Test role-specific affordances, denial responses, logout, tenant switch with old in-flight responses, DNS errors, keyboard and contrast.

**Documentation Requirements** Update operator guidance for sign-in, switching tenants and TXT proof.

**Acceptance Criteria** AC-05 passes against mocked and integrated interfaces. On tenant switch or logout the old tenant's domain results never render, including delayed responses.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** Stale generated client types or caching can leak data.

**Open Questions** Review terminology and UI treatment of pending DNS proofs with fixture users.

**Required Approvals** D1 reviews API assumptions and PO accepts UX evidence.

**Implementation evidence (2026-12-08)** Developer 2 signed off on the corrected Phase 1 fixture revision d118377 after checking 45 scenarios, fixture actor and target, CSRF, Retry-After, and implemented OpenAPI parity. The WP-005 frontend implements session, tenant selection, permitted membership actions, and domain TXT proof. Windows verification passed all 9 transport and 11 Chromium tests, lint, type checking and production build. [Operator instructions](../operations/ADMINISTRATION.md)

**Integrated AC-05 evidence (2026-12-08)** npm run test:live passed three Chromium cases against a clean same-origin Compose stack using WP-004 on main at 386c68b, PostgreSQL and the controlled DNS resolver. It covered keyboard sign-in, tenant selection and TXT proof, membership changes and last-admin protection, and late responses after tenant switch or sign-out. After Developer 1 review, tenant-scoped denials refresh session membership and capabilities, and a CSRF denial refreshes the token without replaying the action. The follow-up passed nine transport tests, 14 fixture browser cases and five live Chromium cases, including demotion and removal by a second administrator and the Secure HttpOnly session cookie. Developer 1 peer review is recorded. WP-005 is accepted for the synthetic preview. The updated branch `9228c68` passed five live Chromium tests and all four Linux CI jobs before merge. [Review and evidence](https://github.com/Patgart/AEGIS/pull/12) · [CI](https://github.com/Patgart/AEGIS/actions/runs/48725544812)

## WP-007 Core integration and operator handoff

**Work Package ID** WP-007

**Title** Core integration and operator handoff

**Priority** P0

**Assigned Developer** Developer 2

**Status** In Progress

**Objective** Rehearse the full Phase 1 deployment and bring evidence together.

**Business Value** Give the Product Owner an auditable basis for core preview acceptance.

**Scope** End-to-end harness, accessibility and operator workflow validation, acceptance traceability and reference performance measurement.

**Out of Scope** Phase 2 ingestion, production deployment, disruptive remote settings and implementation of D1-owned runtime fixes.

**Functional Requirements** AEGIS-TEST-001 and AEGIS-DOC-001. Run core smoke and cross-tenant fixtures from a fresh environment.

**Non-Functional Requirements** AEGIS-NFR-001. Record dataset and host; measure proposed domain list criterion with D1, pending threshold approval.

**Security Requirements** SC-01 through SC-07 where applicable. Use synthetic data, exercise permission denial and verify log redaction.

**Dependencies** WP-003 through WP-006 are integrated on `main` at `318207d`. Use the latest candidate containing the reviewed changes in PRs #17 and #18 for the final evidence. D1 owns runtime, shared CI and query evidence.

**Affected Components** Browser/integration harness, operator docs and acceptance register evidence.

**Interface Contracts** Use existing published API and Compose interfaces. Share evidence mapped to AC IDs, control IDs and exact revision.

**Implementation Deliverables** Own the acceptance evidence matrix and operator walkthrough. Hand the isolated live browser command and prerequisites to D1 for shared Linux CI. Track each AC result as pass, fail or pending against one revision. Include synthetic tenant provisioning, permitted role changes, read-only DNS verification, and the recovery walkthrough.

**Testing Requirements** Run AC-01–05 on one candidate SHA using two synthetic tenants and controlled DNS. Verify current live Chromium scenarios, plus Firefox sign-in and the first authenticated tenant request at the exact configured loopback origin. Check that the deliberately mismatched origin is rejected. Include migration and restore evidence from D1 and report the proposed AC-10 workload separately.

**Documentation Requirements** Consolidate core install and verification walkthrough, known limits and review evidence.

**Acceptance Criteria** AC-01–05 have reproducible results on one reviewed SHA. The operator walkthrough works from a fresh instance. Document the Firefox result with browser version, configured and observed origin, endpoint and status, using synthetic data and excluding credentials, cookies and tokens. If canonical-origin sign-in fails, coordinate a fix with D1 before preview acceptance. D1's synthetic recovery and sign-in availability evidence is linked. Record AC-10 as provisional until DR-001 is approved.

**Definition of Done** Meet the [Definition of Done](../quality/DEFINITION_OF_DONE.md), receive peer review and record the Product Owner decision against the tested revision.

**Risks** Fixture and real-app differences can hide integration defects.

**Open Questions** Who provides the Linux reference environment and agreed workload profile? Track DR-001.

**Required Approvals** PO accepts core preview after D1 reviews evidence and resolves merge blockers.

**WP-007 browser handoff** The live harness runs Chromium by default. Run npm run test:live -- firefox for Firefox sign-in at the configured loopback origin, the first authenticated tenant request, and the expected rejection at an alternate hostname. The review uses one candidate containing the Developer 1 evidence and availability fixes. [Phase 1 operator walkthrough](../operations/PHASE1_PREVIEW.md)
