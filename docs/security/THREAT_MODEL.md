# Initial threat model

Scope covers the Phase 0–1 proposal and known future ingress, workers and integrations. Assets include account and membership state, verified domains, reports and derived telemetry, secrets and audit trail. Consider malicious tenants, unauthenticated callers, report senders, compromised dependencies and misconfigured operators. See [trust boundaries](TRUST_BOUNDARIES.md).

| Threat | Control | Verification |
| --- | --- | --- |
| Cross-tenant leakage, broken access control, privilege escalation and authentication bypass | SC-01. Enforce membership and role in service logic and tenant context in storage. | AC-02/03, membership race/revocation, denied operator and runtime role tests |
| SQL injection, XSS and CSRF | SC-01/02. Parameterize queries, validate types, safely render untrusted strings and validate origin/token on mutations. | Benign delimiter and encoding fixtures, browser auth/error tests and cross-origin request rejection |
| SSRF, DNS rebinding and uncontrolled recursion | SC-04. Explicit approved resolver, destination policy and bounded adapter calls. | Stub private/public destination, external redirect and timeout scenarios and verify denied or bounded behavior |
| DNS poisoning and trust confusion | SC-04. Use a configured trusted resolver, record validation status and distinguish timeouts and DNSSEC failures. | Stub wrong answers and expired challenges in Phase 1, validating-resolver fixtures before DNSSEC claims |
| XXE, expansion, archive bombs, traversal and malicious attachment | SC-02. Harden parsing, restrict types, cap resource consumption and avoid filesystem extraction from user-controlled names. | Synthetic fixtures and instrumentation confirm rejection and zero external I/O or path writes |
| Spoofed reports and telemetry poisoning | SC-03. Record provenance, verify domain association, keep conflicting duplicates separate from trusted aggregates. | AC-06/07, forged provider label and unknown domain cases |
| API abuse and denial of service | SC-02/04. Bound login, body, parser, DNS and per-tenant jobs. Protect readiness and backpressure. | Rate, queue and timeout tests and capacity checks by tier |
| Credential theft and sensitive exposure | SC-05/07. Redact logs, encrypt backups/credentials, separate privileges and keep restrictive retention. | Redaction assertions, configuration review, isolated recovery and rotation |
| Supply-chain compromise and container escape | SC-06. Lock dependencies, scan images, minimize privileges and isolate services. | Build provenance/SBOM, permission and network manifest checks |
| AI prompt injection and misinformation | SC-08. Treat prompts and model outputs as untrusted advisory data, no tool permissions. | Synthetic instruction-in-data and provenance tests before enabling AI |
| Unauthorized DNS changes and availability loss | SC-04/07. No write permission on monitoring. When separately approved, require validated preview, approvals and proven rollback. | Read-only credential inspection, synthetic change/rollback exercise before deployment |
