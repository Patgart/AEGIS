# Handover

| Recipient | Start here | Expected first evidence |
| --- | --- | --- |
| Developer 1 | [WP-007 support](DEVELOPER_1.md#wp-007-developer-1-support) and [WP-003 follow-up](https://github.com/Patgart/AEGIS/pull/18) | Backend traceability, DNS and restore evidence, bounded sign-in verification, shared Linux CI |
| Developer 2 | [WP-007](DEVELOPER_2.md#wp-007-core-integration-and-operator-handoff) | Live Chromium and Firefox sign-in evidence, two-tenant operator walkthrough and one candidate evidence matrix |
| Product Owner | [Dependencies](DEPENDENCIES.md), [decisions](DECISION_REQUESTS.md) and [acceptance register](../quality/ACCEPTANCE_REGISTER.md) | Review exact evidence, settle contract handoff and move dependent packages through gates. |

Use a clean synthetic stack and record the exact revision. For the Firefox report, the integrated Chromium browser succeeded and Firefox showed a sign-in authorization error. The original origin is unknown. Use the exact configured loopback URL and a fresh Firefox profile before attributing the result to the browser. Preserve only sanitized diagnostic metadata.

Record the tested revision, run links, open risks and next owner at each handover. The Phase 1 contract is approved and the administration and recovery packages are integrated. Use the same-origin API and the controlled resolver for synthetic tests. [Administration guide](../operations/ADMINISTRATION.md) · [Recovery guide](../operations/BACKUP_RESTORE.md)
