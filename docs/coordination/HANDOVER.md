# Handover

| Recipient | Start here | Next work |
| --- | --- | --- |
| Developer 1 | [WP-007](DEVELOPER_1.md#wp-007-core-integration-and-operator-handoff) and [backlog](../product/BACKLOG.md) | Maintain backend, frontend, browser and restore checks. WP-009 is accepted for synthetic scope. Maintain the accepted worker health and volume-preservation checks from #37. Maintain the existing-database role guard checks from #39. The project owner finished demo testing. Verify volume ownership before service startup and fixture writes in the [WP-009-04 synthetic operator walkthrough](DEVELOPER_1.md#wp-009-analytics-workflow). [WP-008 tasks](DEVELOPER_1.md#wp-008-bounded-aggregate-ingestion) Calibrate AC-10 after DR-001. |
| Product Owner | [Dependencies](DEPENDENCIES.md), [decisions](DECISION_REQUESTS.md) and [acceptance register](../quality/ACCEPTANCE_REGISTER.md) | Review cross-boundary changes, scope WP-008 and WP-009, and coordinate decisions with the human owner. |

Developer 1 assumed all implementation ownership on 2026-12-11. Use a fresh loopback stack with synthetic data for preview and regression work. The packaged app passed the Firefox sign-in regression at the configured origin. Use the same scheme, host and port in the address bar and preserve only sanitized diagnostic metadata. [Operator walkthrough](../operations/PHASE1_PREVIEW.md) · [Recovery guide](../operations/BACKUP_RESTORE.md)

Record the tested revision, run links, open risks and next owner at each handover.
