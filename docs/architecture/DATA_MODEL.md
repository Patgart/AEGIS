# Conceptual data model

| Entity | Scope and invariants |
| --- | --- |
| Account | Instance-scoped stable ID, normalized login identifier and established password hash format. Account metadata has restricted lookup. |
| Tenant / Membership | Tenant has opaque ID. Membership uniquely relates tenant and account with an explicitly mapped role. Prevent removal of the final tenant admin within a serialized transaction. |
| Session | Revocable, expiring account reference with separately validated current membership and non-recoverable stored session token representation. |
| Domain / Domain challenge | Unique normalized name per tenant. Challenge is associated with that tenant and domain, expiring and single use. Store verifier material safely. Reports can only attach to eligible verified domains in the receiving tenant. Cross-tenant duplicate domain claims use an independent challenge for each tenant. |
| Audit event | Append-oriented. Actor, scope, action, target, time, outcome and request identifier. Limit sensitive content and use bounded retention. |
| Report intake / aggregate rows | Phase 2. Carry source provenance, tenant/domain references, reported period, receipt, format and processing state. Tenant-scoped uniqueness and provenance accompany duplicate handling. Stage validation before an atomic normalized write. |

Use tenant-leading composite references on tenant-owned joins to reject mismatched writes. Apply request/job context within a DB transaction. Review any privileged identity lookup/bootstrap path and limit privileges. Store UTC times and avoid hardcoded retention values before policy review. Define deletion, archive and backup interactions in acceptance evidence.

## Report intake (WP-008, migration 0006)

`report_intakes` (tenant, SHA-256 of the bytes as received, unique per tenant; provenance; state), `report_pending_payloads` (bytes until processing ends; excluded from backups), `report_jobs` (leased PostgreSQL job, DR-006) and `report_requeue_events`. All tenant-scoped with forced row-level security. States and transitions: [REPORTS.md](../api/REPORTS.md#states). Applied reports are normalized into `aggregate_reports` (verified domain, reporting organization, report id, date range, published policy; identity unique per tenant) and `aggregate_records` (source IP, message count, policy evaluation, authentication results), both with forced row-level security (migration 0007).
