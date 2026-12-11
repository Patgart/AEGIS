# Handover

| Recipient | Start here | Next work |
| --- | --- | --- |
| Developer 1 | [WP-007](DEVELOPER_1.md#wp-007-core-integration-and-operator-handoff) and [backlog](../product/BACKLOG.md) | Maintain backend, frontend, browser and restore checks. WP-009 is accepted for synthetic scope. Fix #37’s preservation harness first and cover existing databases in #39’s role guard. Resolve their worker code and test overlap after the first merge. [WP-008 tasks](DEVELOPER_1.md#wp-008-bounded-aggregate-ingestion) Calibrate AC-10 after DR-001. |
| Product Owner | [Dependencies](DEPENDENCIES.md), [decisions](DECISION_REQUESTS.md) and [acceptance register](../quality/ACCEPTANCE_REGISTER.md) | Review cross-boundary changes, scope WP-008 and WP-009, and coordinate decisions with the human owner. |

Developer 1 assumed all implementation ownership on 2026-12-11. Use a fresh loopback stack with synthetic data for preview and regression work. The packaged app passed the Firefox sign-in regression at the configured origin. Use the same scheme, host and port in the address bar and preserve only sanitized diagnostic metadata. [Operator walkthrough](../operations/PHASE1_PREVIEW.md) · [Recovery guide](../operations/BACKUP_RESTORE.md)

Record the tested revision, run links, open risks and next owner at each handover.
