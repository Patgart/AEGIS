# MVP acceptance criteria

Each result must cite the exact revision, test name or run, fixture and observed result in the [acceptance register](../quality/ACCEPTANCE_REGISTER.md).

| ID | Gate | Observable result |
| --- | --- | --- |
| AC-01 | Phases 0–1 | On a clean Linux Engine/Compose host with synthetic configuration, the documented command starts the core profile, migration completes once and readiness is healthy. Stop PostgreSQL and verify readiness fails while process liveness stays healthy. External port inventory contains only the planned local ingress. |
| AC-02 | Phase 1 | With two tenants and a shared account limited by membership, exercise list/read/create/change for each tenant-owned resource and denied tenant selection. Check SQL row isolation under the actual runtime role, connection reuse and fail-closed missing context. Errors do not expose object existence across tenants. |
| AC-03 | Phase 1 | Bootstrap twice and verify a single eligible instance admin is created. Sign in, rotate the session, sign out, test expiration and membership removal. Verify role denial, paired cross-origin mutation rejection and bounded repeated failures. |
| AC-04 | Phase 1 | Exercise valid TXT challenge, missing value, expired/reused token, wrong tenant/domain, normalization duplicates and resolver failure. Only the exact valid challenge can verify the pending domain, and all outbound operations are DNS reads. |
| AC-05 | Phase 1 | Keyboard-only workflow completes sign-in, tenant selection and verification. Tenant switching removes prior tenant results, including late responses. Test accessible names, focus/error announcements, both themes, and 360 px and desktop layouts. |
| AC-06 | MVP | Submit current RFC 9990 and legacy RFC 7489 fixture reports by documented manual and API routes. Persist provenance and expected counts exactly. Unknown/unverified domains and failure reports cannot become analytics or authorize a domain. |
| AC-07 | MVP | Oversize input, unsafe XML features, malformed archives, conflicting identity and interrupted processing are rejected or isolated as specified. Concurrent duplicate submissions produce one aggregate result per tenant. A recoverable failure can be retried without double-counting. |
| AC-08 | MVP | A viewer filters by verified domain and time range, drills into normalized evidence and sees upload state with accessible loading, empty and error states. Displayed totals match fixed fixtures, including an alternate tenant with no visibility into the first tenant's analytics. |
| AC-09 | MVP | A synthetic retention run deletes expired data according to policy with audit evidence. Restore a backup in an isolated environment and reapply retention before serving traffic. Document whether raw artifacts exist and who may read them. |
| AC-10 | MVP | Record p95 and error rate on the approved reference host using the Phase 1 workload and an agreed aggregate analytics workload. Compare with signed-off thresholds and capture reproducible commands. |
