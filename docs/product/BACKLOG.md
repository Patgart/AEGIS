# Product backlog

Allowed lifecycle states are Proposed, Under Review, Approved, Ready for Development, In Progress, Blocked, Ready for Review, Changes Required, Accepted, Deferred and Rejected. P0 is critical/MVP, P1 production readiness, P2 extended capability, P3 optional and P4 experimental.

| Package or epic | Phase | Priority | Owner | Status | Requirements |
| --- | --- | --- | --- | --- | --- |
| [WP-001 Runtime and CI foundation](../coordination/DEVELOPER_1.md#wp-001-runtime-and-ci-foundation) | 0 | P0 | D1 | Ready for Review | AEGIS-ARCH-001, AEGIS-OPS-001 |
| [WP-002 Frontend and CI foundation](../coordination/DEVELOPER_2.md#wp-002-frontend-and-ci-foundation) | 0 | P0 | D2 | Accepted | AEGIS-TEST-001, AEGIS-DOC-001 |
| [WP-003 Identity and tenant boundary](../coordination/DEVELOPER_1.md#wp-003-identity-and-tenant-boundary) | 1 | P0 | D1 | Accepted | AEGIS-SEC-001, AEGIS-FR-001 |
| [WP-004 Domain inventory and verification](../coordination/DEVELOPER_1.md#wp-004-domain-inventory-and-verification) | 1 | P0 | D1 | Ready for Review | AEGIS-FR-002 |
| [WP-005 Administration interface](../coordination/DEVELOPER_2.md#wp-005-administration-interface) | 1 | P0 | D2 | Accepted | AEGIS-UX-001 |
| [WP-006 Audit and recovery baseline](../coordination/DEVELOPER_1.md#wp-006-audit-and-recovery-baseline) | 1 | P0 | D1 | Accepted | AEGIS-OPS-001, AEGIS-SEC-001 |
| [WP-007 Core integration and operator handoff](../coordination/DEVELOPER_1.md#wp-007-core-integration-and-operator-handoff) | 1 | P0 | D1 | Accepted | AEGIS-TEST-001, AEGIS-DOC-001, AEGIS-NFR-001 |
| WP-008 Bounded aggregate ingestion | 2 | P0 | D1 | Proposed | AEGIS-DATA-001, AEGIS-FR-003 |
| WP-009 Analytics workflow | 2 | P0 | D1 | Proposed | AEGIS-FR-003, AEGIS-DOC-001 |
| EP-010 Enterprise and collection adapters | 2, 5, 10 | P1 | D1 | Proposed | AEGIS-INT-001 |
| EP-011 Authentication, transport and evidence | 3–7 | P2 | D1 | Proposed | AEGIS-FR-004 |
| EP-012 Advisory AI and managed DNS | 8–9 | P3 | D1 | Deferred | AEGIS-SEC-002 |
| EP-013 Production readiness | 10 | P1 | D1 | Proposed | AEGIS-OPS-001, AEGIS-NFR-001 |

The owner column records the original delivery role for completed packages. Developer 1 maintains all implementation and owns all open work. WP-002, WP-003, WP-005, WP-006 and WP-007 have synthetic acceptance evidence. [Acceptance register](../quality/ACCEPTANCE_REGISTER.md)

WP-008 and WP-009 remain Proposed. Developer 1 has submitted revised estimates and the WP-009 consumer contract draft. The queue evidence remains under re-review. The [Phase 2 preparation tasks](../coordination/DEVELOPER_1.md#phase-2-preparation-for-wp-008-and-wp-009) track the changes required before ADR-0003 and DR-006 review. The Product Owner scopes and approves the packages before development. DR-002 governs real-data intake. [Decision requests](../coordination/DECISION_REQUESTS.md)
