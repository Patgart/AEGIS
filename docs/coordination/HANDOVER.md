# Handover

| Recipient | Start here | Expected first evidence |
| --- | --- | --- |
| Developer 1 | [WP-001](DEVELOPER_1.md#wp-001-runtime-and-ci-foundation), then propose ADR-0002 implementation details | Linux Compose lifecycle, migration/readiness smoke, dependency/role inventory and owned workflow entry point |
| Developer 2 | [WP-002](DEVELOPER_2.md#wp-002-frontend-and-ci-foundation) | Frontend toolchain commands, accessible shell and transport fixtures. Hand CI invocation to D1. |
| Product Owner | [Dependencies](DEPENDENCIES.md), [decisions](DECISION_REQUESTS.md) and [acceptance register](../quality/ACCEPTANCE_REGISTER.md) | Review exact evidence, settle contract handoff and move dependent packages through gates. |

Keep synthetic validation local and CI fixtures reproducible. Record package revision, changes to shared contracts, evidence, remaining risks and next owner at each handover. The WP-002 implementation revision is 25d702a67f0a. Developer 1 should review the [frontend commands and artifact path](../../frontend/README.md), integrate them into the shared Linux workflow and confirm same-origin static serving. The frontend package adds a local read-only transport and leaves OpenAPI unchanged. For the Phase 1 handoff, Developer 2 requests domain list/create and proof examples alongside session and membership fixtures, and asks Developer 1 to reconcile the CSRF storage descriptions recorded in the [initialization report](../../frontend/INITIALIZATION_REPORT.md).

## WP-005 fixture handoff

The corrected Phase 1 fixtures at d118377 are approved for WP-005 development. The frontend consumes the shared OpenAPI conventions and test fixtures. It uses the same-origin API at runtime with no frontend fallback. WP-004 domain routes are live. The integrated browser suite passed against the packaged API and PostgreSQL on synthetic data, with controlled DNS responses. Developer 2 addressed the access-revocation review. Developer 1 should re-review the updated PR and owns any shared CI addition for npm run test:live. WP-007 can reuse the live browser command after its integration gates clear. [Administration guide](../operations/ADMINISTRATION.md) · [Review evidence](https://github.com/Patgart/AEGIS/pull/12)
