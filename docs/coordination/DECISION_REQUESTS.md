# Decision requests

| ID | Decision and authority | Required by | Options and recommendation |
| --- | --- | --- | --- |
| DR-001 | Reference deployment hardware and operational targets — human owner and PO | Before AC-10 threshold approval; production RPO/RTO before release | Confirm target tenant/domain counts, workload, host resources and recovery expectations. Start measurement from the proposed AC-10 pilot scenario, then calibrate. |
| DR-002 | Report, audit and backup retention and privacy policy — human owner | Before pilot real data or any failure report intake | Specify permitted data classes, retention/deletion, backup expiry, legal basis and external processing. MVP testing uses synthetic data. Keep failure reporting off. |
| DR-003 | Production exposure and operational scope — human owner | Before external ingress or direct SMTP | Choose private deployment or separately reviewed TLS/public ingress and operator plan. Managed/authoritative DNS needs additional resilience approval. |
| DR-004 | Repository enforcement and redistribution support — human owner for repository settings and legal decisions | Before relying on merge enforcement or publishing images | Verify developer access, required checks and protection. Confirm source distribution and AGPL obligations for actual artifacts. License changes require a separate human decision. |
| DR-005 | Tenant isolation implementation — PO with D1 design and contract evidence | WP-003 | Review ADR-0002 and evidence design. Escalate any reduced isolation or material residual risk. |
| DR-006 | Ingestion queue and artifact retention mechanics — PO with D1 measurements and consumer impact evidence | WP-008/WP-009 | Resolved for synthetic development on 2026-12-11. Use a leased PostgreSQL job table with bounded pending payload and logical restore with resubmission under [ADR-0003](../decisions/ADR-0003.md). DR-002 remains open for real data. |

Only approvals required for the current gate should block work.
