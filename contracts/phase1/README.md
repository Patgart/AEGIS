# Phase 1 API contract (frozen for WP-005)

- [`openapi.json`](openapi.json): the implemented API (session, memberships, health) plus the WP-004 domain operations, which are contract-only until WP-004 lands. Generated from code: `cd backend && uv run python -m app.openapi_export --phase1 > ../contracts/phase1/openapi.json`. CI fails when it drifts, and when an implemented operation in it differs from `backend/openapi.json`.
- [`fixtures/`](fixtures/): synthetic request/response scenarios per operation (`session.json`, `memberships.json`, `domains.json`). Every body is validated in CI against the response models, and every status must be documented for its operation. All names, ids, tokens and times are synthetic (RFC 2606 example domains).
- **Actor.** Every tenant scenario is performed by the signed-in account of `session.json` (`current_api_v1_session_get` / `success`): carol, viewer in Synthetic A and the only tenant admin of Synthetic B. Successful mutations target another account (dave in Synthetic B); `forbidden` scenarios use Synthetic A. CI checks this journey against the session's capabilities, and checks request and response headers (`X-CSRF-Token`, `Retry-After`) against the OpenAPI declarations.
- Domain semantics, normalization and verification outcomes: [docs/api/DOMAINS.md](../../docs/api/DOMAINS.md).

Fixture shape:

```json
{"synthetic": true, "actors": {"carol": {...}}, "operations": [{"operation": "<operationId>", "method": "POST", "path": "/api/v1/...",
  "scenarios": [{"name": "...", "description": "...", "actor": "carol",
                 "request": {"path_params": {}, "query": {}, "headers": {}, "body": {}},
                 "response": {"status": 200, "headers": {}, "body": {}}}]}]}
```

Changes after the freeze go through a PR reviewed by Developer 2 (docs/coordination/DEPENDENCIES.md).
