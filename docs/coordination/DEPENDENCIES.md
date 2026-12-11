# Dependencies and handoffs

| Gate | Owner | Handoff and unlock |
| --- | --- | --- |
| ADR-0001 approved baseline | PO | Ready now. Starts WP-001 and WP-002. |
| WP-001 runtime foundation | D1 | Linux smoke, schema migration entry and shared workflow committed. Enables WP-003 after ADR-0002. |
| WP-002 frontend foundation | D2 | Client toolchain and local contract fixtures available. Enables WP-005 after approved OpenAPI freeze. |
| ADR-0002 approval and identity core | PO / D1 | Review membership/security model. WP-003 publishes tested roles and session/tenant contract, then unblocks WP-004 and WP-006. Freeze audit envelope during WP-003 so subsequent work can integrate it. |
| Phase 1 OpenAPI freeze | D1 publishes / D2 reviews | Freeze session, membership and domain schema with mock responses. WP-005 may implement against these fixtures while WP-004 builds. Runtime acceptance requires real WP-003/WP-004 APIs. |
| Audit/recovery slices and UI integration | D1 | Merged in `318207d`. Developer 1 maintains the live harness and shared workflow. |
| Phase 1 integration accepted | D1 and PO | `d19f46b` passed AC-01–05 and the synthetic AC-09 recovery subset, including the Firefox and WP-003 follow-ups. |
| Phase 2 ingestion | D1 and PO | ADR-0003 and DR-006 allow synthetic WP-008 work. Publish the intake states, provenance and normalized data contracts and test fixtures before WP-009 implementation. DR-002 governs real-data intake. |

D2 entries above record historical delivery and review. Developer 1 maintains all interfaces and fixtures. The Product Owner reviews cross-boundary changes.
