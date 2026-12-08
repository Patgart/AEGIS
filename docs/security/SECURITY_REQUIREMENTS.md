# Security requirements

These controls refine the parent requirements in the [product register](../product/REQUIREMENTS.md). Each indicated work package must record implementation and verification evidence. Future controls gate the applicable phase.

| Control | Required behavior | Evidence and delivery owner |
| --- | --- | --- |
| SC-01 Identity and isolation | Verify permissions server-side, deny missing context, separate instance and tenant roles, use scoped queries plus DB constraints/RLS, and refresh membership on revocation. Protect passwords, sessions, bootstrap and cross-origin mutations. | AC-02/03, D1 WP-003, D2 WP-007 |
| SC-02 Inputs and resource bounds | Use schema validation, parameterized DB queries and safe output rendering. For reports, disable external XML resources and entity expansion, bound raw/uncompressed size, depth, time, entries and queue/storage growth. Reject unsupported and nested archives. Stage before commit. | AC-07, D1 WP-008. Common web validation in WP-003 and WP-005. |
| SC-03 Provenance | Record receipt and source separately from claimed report identity, associate through authorized tenant route and verified domain, avoid trusting recognizable sender names, and expose conflicts for review. Ingestion cannot authorize domains. | AC-04 and AC-06/07, D1 WP-004/WP-008 |
| SC-04 Network and DNS | Restrict application egress to explicit destinations. Enforce validated resolution, bounded lookup/fetch, TLS verification and destination checks including redirects. Preserve DNSSEC distinctions where applicable. No DNS writes in verification or monitoring. | AC-04 and private ingress smoke, D1 WP-001/WP-004. Repeat boundary tests per adapter. |
| SC-05 Secrets and privacy | Keep secrets out of images, repo, logs and UI. Separate privileged service identities and encryption keys. Encrypt persistent integration credentials and backups. Minimize data, expire it per policy and default failure reports off. | AC-09 and restore/redaction checks, D1 WP-006/WP-008. Connector rotation evidence in Phase 5. |
| SC-06 Deployment and supply chain | Pin versions and CI actions, record SBOM and licenses, least-privilege CI and containers, avoid Docker socket exposure in runtime, review dependency vulnerabilities and expired suppressions. | WP-001/WP-002 CI evidence, D1 and D2 |
| SC-07 Accountability | Capture attributable security actions and failures in scoped audit records without sensitive fields. Require explicit permission, preview, impact assessment, separate approval and rollback for managed DNS. | WP-006 and approved Phase 9 evidence, D1 |
| SC-08 AI boundaries | Default off. Operators authorize provider and data context by class. Treat external/generated content as untrusted. Label outputs, record provenance, validate responses and remove action credentials. | Phase 8 provider-isolation, redaction and no-action tests, D2 |

Any critical finding blocks acceptance. Significant residual risks and security exceptions require human approval recorded with owner, scope, conditions and expiry.
