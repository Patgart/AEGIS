# Handover

| Recipient | Start here | Expected first evidence |
| --- | --- | --- |
| Developer 1 | [WP-001](DEVELOPER_1.md#wp-001-runtime-and-ci-foundation), then propose ADR-0002 implementation details | Linux Compose lifecycle, migration/readiness smoke, dependency/role inventory and owned workflow entry point |
| Developer 2 | [WP-002](DEVELOPER_2.md#wp-002-frontend-and-ci-foundation) | Frontend toolchain commands, accessible shell and transport fixtures. Hand CI invocation to D1. |
| Product Owner | [Dependencies](DEPENDENCIES.md), [decisions](DECISION_REQUESTS.md) and [acceptance register](../quality/ACCEPTANCE_REGISTER.md) | Review exact evidence, settle contract handoff and move dependent packages through gates. |

Keep synthetic validation local and CI fixtures reproducible. Record package revision, changes to shared contracts, evidence, remaining risks and next owner at each handover. This initial written handover establishes assignments in the repository. Developer receipt and execution are pending.
