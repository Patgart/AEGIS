# Roadmap

| Phase | Delivery | Exit gate |
| --- | --- | --- |
| 0 Foundation | Governance, ADRs, stack smoke test, Docker and CI foundations | WP-001 and WP-002 reviewed, image/license inventory and reproducible Linux run |
| 1 Core Platform | Accounts, roles, tenants, verified domain inventory, administration, audit and health | WP-003 through WP-007 reviewed, AC-01–05 evidence |
| 2 DMARC Analytics | First manual/API aggregate ingestion with standards compatibility, dedup and dashboard. Add scheduled/mail collectors after the manual/API slice. | MVP gates AC-06–10 plus previous gates, collector work separately reviewed |
| 3 Authentication and DNS | SPF, DKIM, DMARC policy, DNS monitoring and remediation | Deterministic fixtures, bounded resolution and findings traceability |
| 4 Sender Intelligence | Sender discovery, infrastructure and authorization | Evidence, confidence and tenant-scoped history |
| 5 Security Operations | Findings workflow, alerting, exports, audit expansion and integrations | Lifecycle permissions, notification controls and traceable exports |
| 6 Transport Security | TLS-RPT, MTA-STS, SMTP DANE and certificates | Transport fixtures and network policy tests |
| 7 Threat and Reputation | Blocklists, reputation, lookalikes, CT and optional feeds | Passive evidence with provider controls |
| 8 AI Assistance | Optional providers, filtered context, validated recommendations and audit | Data authorization and no external action permissions |
| 9 Managed Authentication | Approved DNS changes, hosted authentication and BIMI | Human approval, rollback rehearsal and approved resilience model |
| 10 Enterprise Readiness | Capacity, disaster recovery, upgrades and production documentation | Release checklist, security review and signed operational targets |

Security, test evidence and documentation apply throughout. These are dependency gates without release-date commitments.
