<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-014 — Versioned REST API v1 contract and same-origin authentication boundary

| Field | Value |
|---|---|
| Status | **Proposed** detailed design. The constraint "versioned REST API" is Confirmed. This contract is not locked until the PO records a disposition (DEC-028 WP-003 portion). |
| Date / proposer | 2026-12-16, DEV |
| Approver | PO. The session and CSRF assumptions interact with DEC-029 (WP-004). |
| Related | CORE-012, DEC-018, DEC-028, DEC-029, ADR-001, ADR-003, ADR-004, ADR-018, NFR-002/007, COORD-20261216-PO-005 |
| Contract | [`backend/contracts/openapi/aegis-api-v1.yaml`](../../backend/contracts/openapi/aegis-api-v1.yaml) (OpenAPI 3.1.1, `x-aegis-contract-status: proposed`) |
| Checks | `backend/tests/test_openapi_contract.py`, rules in `backend/tests/contract_rules.py` |

## Context

CORE-012 requires a public, documented, versioned REST API with pagination, filters, consistent errors and asynchronous job references. The PO requires the contract and the same-origin authentication design to be locked before any protected endpoint is exposed or a shared schema changes. ADR-003 deferred the DRF and generator adoption to WP-003 (D-03).

## Proposed conventions

| Topic | Rule |
|---|---|
| Versioning | The major version is in the path: `/api/v1/...`. Additive changes keep v1: new operations, new optional parameters, new response fields and new enum values. Clients must ignore unknown fields and treat unknown enum values as "other". A breaking change needs `/api/v2/`. The old version is then announced with `Deprecation` (RFC 9745) and `Sunset` (RFC 8594) headers and kept for at least one minor release. `GET /api/v1/meta` lists supported and deprecated versions. |
| Naming | Lower snake_case for paths, query parameters and JSON fields. Plural resource nouns. Actions as `POST .../{id}/<verb>`. camelCase `operationId`. |
| Media types | Requests and responses use `application/json`. Errors use `application/problem+json`. Unsafe requests whose body has another content type are rejected (415), so plain HTML forms cannot reach the API. |
| Errors | RFC 9457 problem details: `type` (`urn:aegis:problem:<code>`), `title`, `status`, optional `detail` and `instance`, plus a stable `code` and the `request_id`. A 400 adds `errors[]`, each with a JSON `pointer`, a `code` and a `detail`. A 5xx never contains internals. Every response carries `X-Request-ID`. |
| Authorisation outcomes | No valid session: 401 (`unauthenticated`). Authenticated but no permission, or failed CSRF or origin checks: 403 (`permission-denied`, `csrf-failed`). An object outside the caller's scope is 404, not 403, so its existence is not revealed (ADR-018). Each protected operation names its permission in `x-aegis-permission` (`<module>.<action>`). WP-005 maps permissions to roles. |
| Pagination | Opaque cursors. `limit` runs from 1 to 200, default 50. `cursor` is base64url, signed by the server and bound to the filters and sort; reusing it with other filters returns 400 `invalid-cursor`. The response is `{data: [...], page: {limit, next_cursor, previous_cursor}}`, with an RFC 8288 `Link` header. No total count by default, because counts are costly on large tables. A later opt-in parameter can add one without breaking v1. |
| Filters and sort | Explicit, documented parameters per collection. Lists are comma-separated (`status=queued,running`). Instants use RFC 3339 with an offset, as `<field>_after` (inclusive) and `<field>_before` (exclusive). `sort` takes an allow-listed field, with `-` for descending. An unknown parameter returns 400 `unknown-parameter`, so typos do not silently widen a result. |
| Asynchronous work | Long-running operations answer `202 Accepted` with a `JobReference` (`id`, `kind`, `status`, `href`) and a `Location` header. `GET /api/v1/jobs/{id}` returns the `Job` with `status` (`queued`, `running`, `succeeded`, `failed`, `cancelling`, `cancelled`), `progress`, `result_href` and `problem`. Job state lives in PostgreSQL (ADR-001); the job runtime arrives in WP-008/015. An optional `Idempotency-Key` header makes retries safe. |
| Caching and concurrency | Authenticated responses are `Cache-Control: no-store`. Single resources carry an `ETag`, so later updates can require `If-Match` (412 on mismatch). |
| Rate limits | 429 with `Retry-After` on every operation. |

## Same-origin authentication boundary

1. **One origin.** The web interface, the API and the health endpoints share one origin behind Caddy (ADR-033). The contract has one relative server, `/`. No CORS headers are sent, so cross-origin scripts cannot read responses.
2. **Session cookie.** Name `__Host-aegis_session`: Secure, HttpOnly, `SameSite=Lax`, `Path=/`, no `Domain`. Server-side session, rotated at sign-in and privilege change. Issuing, MFA, expiry and revocation belong to WP-004 (DEC-029). This contract only assumes that the cookie exists.
3. **CSRF.** Every unsafe method (POST, PUT, PATCH, DELETE) needs the `X-CSRFToken` header, using Django's CSRF token. The browser gets the token from `GET /api/v1/session`. The server also checks `Origin` (or `Sec-Fetch-Site: same-origin`) against the configured host. JSON-only bodies add defence in depth.
4. **Unauthenticated surface.** Only `GET /api/v1/meta`, which returns version numbers and nothing about the installation. The health endpoints `/livez` and `/readyz` stay outside `/api/` (WP-002). The contract test pins this allow list.
5. **API tokens and service accounts (DEC-029, WP-005) are not in this proposal.** No bearer scheme is declared, and the contract test rejects any unreviewed security scheme. If tokens are added later, they must be sent only in the `Authorization` header and never read from cookies. Only token-authenticated requests are exempt from CSRF. That needs a contract revision and PO review.
6. **Framing and content.** The application sends `X-Frame-Options: DENY` (already set in WP-002 settings), `X-Content-Type-Options: nosniff` and the CSP from ADR-004.

## Implementation plan (after the PO locks the contract)

- Adopt DRF 3.18.3 and drf-spectacular 0.30.0, the WP-001 screened tuple, re-checked for the latest stable versions at that point under DEC-056. drf-spectacular's classifiers stop at Django 6.0 (WP-001 discovery). Its Django 6.1 compatibility was shown in the WP-001 replay and must be re-verified.
- Implement shared components (the problem renderer, the cursor paginator, the strict query parser, the CSRF and origin checks) before any resource.
- Add a CI test that generates the OpenAPI document from the code and compares it with the locked contract file. Any drift fails.
- Add runtime permission tests per operation: anonymous gets 401; authenticated without the permission gets 403; an out-of-scope object gets 404; a missing CSRF token gets 403 `csrf-failed`; a cross-origin `Origin` gets 403.

## Compatibility notes

- No API is served today. A test asserts that `/api/v1/meta`, `/api/v1/session` and `/api/v1/jobs` do not resolve, so this proposal changes no running behaviour, shared schema or authentication assumption.
- The job resource shape fixes field names that WP-008/015 must keep. New job states would be additive enum values, which clients must tolerate.
- `/livez` and `/readyz` keep their WP-002 paths and are not versioned API endpoints.
- If the PO prefers page-number pagination for small administrative lists, a separate `page`/`page_size` convention can coexist. This proposal keeps one convention for consistency.

## PO disposition

Keep the contract Proposed pending F-023 and F-024. Cursor pagination without default totals, version-only public metadata, strict query parameter validation and SameSite=Lax are approved directions. Revise response semantics, Django CSRF origin validation, additive response compatibility and cancellation retry behaviour. See [COORD-20261216-PO-006](../../project/AGENT_COORDINATION.md#coord-20261216-po-006--wp-003-shell-review-and-contract-corrections).

## Questions for the PO

1. Cursor pagination with no default total count: accept?
2. `SameSite=Lax` (normal navigation keeps the session) or `Strict`? Strict breaks links into AEGIS from mail notifications (DEC-024).
3. The single public operation `GET /api/v1/meta`: keep it, or require authentication for everything under `/api/`?
4. Strict rejection of unknown query parameters: accept?
