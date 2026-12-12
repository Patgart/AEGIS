# Blockers

| ID | Applies to | Owner and next action |
| --- | --- | --- |
| B-01 | WP-003 | Resolved 2026-12-08: design published, ADR-0002 approved by the human owner. |
| B-02 | WP-004, WP-005, WP-006 | Resolved for integration. The Phase 1 contract is signed off, the domain routes are merged, and WP-005 and WP-006 have synthetic acceptance evidence. |
| B-03 | Phase 1 preview acceptance | Resolved in WP-007. The integrated revision passed the bounded sign-in, Firefox, browser, DNS and restore checks. |
| B-04 | Real data, network exposure and production release | Human owner handles DR-001–DR-004 when those gates approach. The loopback synthetic foundation can proceed. |
| B-05 | WP-008, WP-009 | Resolved for synthetic WP-009 development. The Product Owner accepted the consumer contract and fixtures in PO-030. DR-002 governs real-data handling and retention. |
| B-06 | WP-008-02 | Resolved in #26. Full aggregate validation precedes durable intake. |
| B-07 | WP-008-03, WP-008-07 | Resolved in #29 and #30 for the synthetic Compose scope. The consumer contract and fixtures were accepted in PO-030. [Tasks](DEVELOPER_1.md#wp-008-bounded-aggregate-ingestion) |
| B-08 | WP-009-01, WP-009-02, WP-009-03 | Resolved in #34 and #35 for synthetic scope. The live manual upload and analytics evidence passed. |
| B-09 | WP-008-11 | Resolved in #37. The preservation harness uses owned fixtures and stops on inspection errors. [PO-034](../quality/ACCEPTANCE_REGISTER.md#po-034--worker-volume-isolation-and-existing-database-re-review) |
| B-10 | WP-008-10 | Resolved in #39. Migration `0009`, preflight and worker startup refuse missing runtime identities, direct API ownership and incomplete catalog state. [PO-035](../quality/ACCEPTANCE_REGISTER.md#po-035--existing-database-role-guard-acceptance) |
| B-11 | WP-009-04 | Resolved in #44. CI verified ownership before mount, loopback binding, and preservation of unrelated volumes through normal, recovered, and failed-start cleanup. [PO-039](../quality/ACCEPTANCE_REGISTER.md#po-039--synthetic-operator-walkthrough-acceptance) |

Environment assumptions and remote branch controls are tracked in [decision requests](DECISION_REQUESTS.md).
