# Trust boundaries

| Boundary | Transfer and policy | Verification owner |
| --- | --- | --- |
| Browser → same-origin ingress/API | Authenticated session plus verified origin for mutation, server-side role and scope, generic errors, TLS before network exposure. | D1/D2, WP-003/WP-005 |
| API → PostgreSQL | Separate migration/runtime credentials, scoped transactions and RLS, explicit privileged lookup paths, tenant-aware references. | D1, WP-003 |
| Core → DNS resolver | Narrow verification queries with deadline and allowed resolver, parse results as untrusted input. Never presume response authenticity. | D1, WP-004 |
| Sources → report intake → worker | User/upload/connector identity enters as provenance; content and names are untrusted. Convert to bounded tenant job only after authorization. Commit only validated normalized data. | D1, WP-008 |
| Worker/integration → third party | Explicit egress and allowed data class, credential scoped to adapter and tenant. Provider results remain untrusted. | D2, per connector |
| Operator → host/backup store | Separate administrative identity, protected secrets, encrypted artifacts and restore within a restricted environment. | D1, WP-006 |
| Product → AI or managed DNS | Disabled by default. AI output is advisory and has no action credentials. DNS modifications require a separately controlled execution path and approvals. | D1/D2, Phases 8–9 |
