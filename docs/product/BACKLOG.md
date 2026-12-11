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
| [WP-007 Core integration and operator handoff](../coordination/DEVELOPER_2.md#wp-007-core-integration-and-operator-handoff) | 1 | P0 | D2 | In Progress | AEGIS-TEST-001, AEGIS-DOC-001, AEGIS-NFR-001 |
| WP-008 Bounded aggregate ingestion | 2 | P0 | D1 | Proposed | AEGIS-DATA-001, AEGIS-FR-003 |
| WP-009 Analytics workflow | 2 | P0 | D2 | Proposed | AEGIS-FR-003, AEGIS-DOC-001 |
| EP-010 Enterprise and collection adapters | 2, 5, 10 | P1 | D2 | Proposed | AEGIS-INT-001 |
| EP-011 Authentication, transport and evidence | 3–7 | P2 | D2 | Proposed | AEGIS-FR-004 |
| EP-012 Advisory AI and managed DNS | 8–9 | P3 | D2 | Deferred | AEGIS-SEC-002 |
| EP-013 Production readiness | 10 | P1 | D1 | Proposed | AEGIS-OPS-001, AEGIS-NFR-001 |

WP-002, WP-003, WP-005 and WP-006 are accepted within the synthetic scope in the [acceptance register](../quality/ACCEPTANCE_REGISTER.md). The [WP-003 availability follow-up](https://github.com/Patgart/AEGIS/pull/18) remains in review and gates preview acceptance. [PR #17](https://github.com/Patgart/AEGIS/pull/17) is D1's evidence contribution to WP-007.

WP-008 and WP-009 reserve identifiers for planning only. Issue measurable Phase 2 packages after Phase 1 evidence and ingestion ADR review.
