# Risk register

Ratings reflect impact and likelihood before validated controls. All entries begin open. A residual rating requires evidence.

| Risk | Rating | Owner | Treatment and gate |
| --- | --- | --- | --- |
| R-01 Cross-tenant exposure in pooled DB, UI cache or future jobs | Critical | D1 | ADR-0002, tenant-aware constraints and negative fixtures at WP-003/WP-005/WP-007 and Phase 2 |
| R-02 Untrusted input or resource exhaustion in reports | High | D1 | ADR-0003, bounded parser/storage and AC-07 before Phase 2 intake |
| R-03 Unauthorized domain association or misleading telemetry | High | D1 | TXT proof, report provenance and scoped dedup with AC-04/06 |
| R-04 Single-host failure and unmeasured recovery | High | D1 | Timed restore and upgrade exercises, agreed recovery targets before production. Mandatory human decision before hosting authoritative DNS. |
| R-05 Personal data leaks through reports, logs, backups or integrations | High | PO | Approve retention and transfers, sensitive defaults, AC-09 and explicit connector gates |
| R-06 Dependency/image license or supply-chain issue | High | D1 | Package review, SBOM, notices, reproducible builds and controlled CI, before release |
| R-07 Bad DNS changes or unapproved public exposure | High | PO | Private preview, explicit exposure decision and Phase 9 approval/rollback gate |
| R-08 Unexpected workload from tenants or profile expansion | Medium | D1 | AC-10 baseline and measured decision on broker/cache/services |
| R-09 AI recommendations mislead or cause disclosure | High | D2 | Explicit class-based egress authorization, labelled outputs and no action privileges before Phase 8 |
| R-10 DMARC standard and legacy behavior diverge | Medium | D1 | RFC 9990 and legacy fixture suite, version-specific policy evidence and explicit status before Phase 2/3 |
