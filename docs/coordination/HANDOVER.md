# Handover

| Recipient | Start here | Expected first evidence |
| --- | --- | --- |
| Developer 1 | [WP-001](DEVELOPER_1.md#wp-001-runtime-and-ci-foundation), then propose ADR-0002 implementation details | Linux Compose lifecycle, migration/readiness smoke, dependency/role inventory and owned workflow entry point |
| Developer 2 | [WP-002](DEVELOPER_2.md#wp-002-frontend-and-ci-foundation) | Frontend toolchain commands, accessible shell and transport fixtures. Hand CI invocation to D1. |
| Product Owner | [Dependencies](DEPENDENCIES.md), [decisions](DECISION_REQUESTS.md) and [acceptance register](../quality/ACCEPTANCE_REGISTER.md) | Review exact evidence, settle contract handoff and move dependent packages through gates. |

Keep synthetic validation local and CI fixtures reproducible. Record package revision, changes to shared contracts, evidence, remaining risks and next owner at each handover. The WP-002 implementation revision is 25d702a67f0a. Developer 1 should review the [frontend commands and artifact path](../../frontend/README.md), integrate them into the shared Linux workflow and confirm same-origin static serving. The frontend package adds a local read-only transport and leaves OpenAPI unchanged. For the Phase 1 handoff, Developer 2 requests domain list/create and proof examples alongside session and membership fixtures, and asks Developer 1 to reconcile the CSRF storage descriptions recorded in the [initialization report](../../frontend/INITIALIZATION_REPORT.md).

## Phase 1 consumer review

Developer 2 verified the domain scenario flow, pagination, session shapes and the 429 retry example in the Phase 1 freeze at `1ba690b585d6`. Developer 1 owns connecting the membership mutation successes to a session that has `memberships:manage` for the target tenant, and declaring the documented domain headers in OpenAPI. Developer 2 will rerun the workflow fixture check after that update. WP-005 remains blocked under B-02. Live AC-05 evidence depends on mounted WP-004 domain operations. [Review evidence](../quality/ACCEPTANCE_REGISTER.md)
