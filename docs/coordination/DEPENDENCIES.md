# Dependencies and handoffs

| Gate | Owner | Handoff and unlock |
| --- | --- | --- |
| ADR-0001 approved baseline | PO | Ready now. Starts WP-001 and WP-002. |
| WP-001 runtime foundation | D1 | Linux smoke, schema migration entry and shared workflow committed. Enables WP-003 after ADR-0002. |
| WP-002 frontend foundation | D2 | Client toolchain and local contract fixtures available. Enables WP-005 after approved OpenAPI freeze. |
| ADR-0002 approval and identity core | PO / D1 | Review membership/security model. WP-003 publishes tested roles and session/tenant contract, then unblocks WP-004 and WP-006. Freeze audit envelope during WP-003 so subsequent work can integrate it. |
| Phase 1 OpenAPI freeze | D1 publishes / D2 reviews | Freeze session, membership and domain schema with mock responses. WP-005 may implement against these fixtures while WP-004 builds. Runtime acceptance requires real WP-003/WP-004 APIs. |
| Audit/recovery slices and UI integration | D1 WP-006 / D2 WP-005 | Merged in `318207d`. WP-007 can proceed. Coordinate `npm run test:live` between D2's harness and D1's shared workflow. |
| Phase 1 integration accepted | D2 and PO | Review the WP-003 availability follow-up, cross-browser sign-in, and AC-01–05 plus synthetic recovery on one candidate. Decide the preview before assigning Phase 2 implementation under ADR-0003. |

D1 alone edits shared workflow, runtime files, schema, OpenAPI and migrations. D2 supplies independently runnable frontend commands and consumes published fixtures. Change contracts via coordinated PR review.
