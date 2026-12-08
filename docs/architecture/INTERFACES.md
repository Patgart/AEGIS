# Shared interfaces

Phase 1 contract baseline. Routes and identifiers below are design contracts for implementation, with versioned OpenAPI at the handoff. Developer 1 publishes schema and fixture examples. Developer 2 reviews and consumes them. Changes require coordinated review before dependent work.

| Surface | Phase 1 contract |
| --- | --- |
| Liveness / readiness | GET `/health/live` tests process response; GET `/health/ready` checks database and schema availability. Return 200 or 503 with generic status. Restrict readiness/network diagnostics to operators. |
| Session | POST `/api/v1/session` signs in, DELETE revokes, GET returns viewer identity plus memberships and role capabilities. Same-origin cookie, HttpOnly, SameSite and Secure under TLS. Unsafe methods require CSRF checks. Define dev transport exception as loopback only. Bootstrap is an operator command with concurrency and recovery evidence. |
| Tenant routing | Tenant paths use `/api/v1/tenants/{tenant_id}`. Server resolves membership from trusted session state. Instance administration requires a separately checked permission. Tenant IDs are opaque public identifiers, never authorization. |
| Memberships | `/api/v1/tenants/{tenant_id}/memberships` supports list and authorized role update/remove. Adding an existing local account to a tenant, like provisioning accounts and tenants, is an instance-admin operator command in Phase 1 (decision 2026-12-08, [identity design s.13](IDENTITY_AND_TENANCY.md)), so the API never reveals whether a login exists. Prevent loss of the last tenant administrator. |
| Domains | GET/POST `.../domains`, POST `.../domains/{id}/challenge` and POST `.../domains/{id}/verify`. Return normalized name and status. Challenge response includes record name, token and expiry. Verification distinguishes pending, verified, mismatch, expired and DNS unavailable. Challenge replacement invalidates the previous challenge. |
| Data/error format | JSON under versioned OpenAPI. Times use UTC RFC 3339. Domain listing uses a stable order and bounded cursor pagination. Error object has stable code, safe message and request ID. Use 401 unauthenticated, 403 forbidden action, 404 out-of-tenant object, 409 conflict, 422 invalid input, 429 limited and 503 dependency unavailable. |
| Audit | Internal contract carries tenant or instance scope, actor or system identity, action, resource ID, timestamp, outcome and request correlation. Omit raw session material, tokens and sensitive fields. |
| Phase 2 ingestion | Reserve a tenant-scoped upload and processing status contract. Define authentication, size limits, content types, idempotency, job states and canonical error codes in ADR-0003 before publishing a schema. |

UI uses same-origin requests. Tenant switches immediately clear tenant-scoped state, cancel or disregard old responses and reload permissions. CI will compare OpenAPI, client types and fixtures at the accepted revision. No live external dependencies are required in routine tests.
