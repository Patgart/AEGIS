<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-014 — Versioned REST API v1 contract and same-origin authentication boundary

| Field | Value |
|---|---|
| Status | **Proposed** detailed design. The constraint "versioned REST API" is Confirmed. This contract is not locked until the PO records a disposition (DEC-028 WP-003 portion). Revision 2 (2026-12-17) answers F-023 and F-024 from COORD-20261216-PO-006. |
| Date / proposer | 2026-12-16, DEV |
| Approver | PO. The session and CSRF assumptions interact with DEC-029 (WP-004). |
| Related | CORE-012, DEC-018, DEC-028, DEC-029, ADR-001, ADR-003, ADR-004, ADR-018, NFR-002/007, COORD-20261216-PO-005 |
| Contract | [`backend/contracts/openapi/aegis-api-v1.yaml`](../../backend/contracts/openapi/aegis-api-v1.yaml) (OpenAPI 3.1.1, `x-aegis-contract-status: proposed`) |
| Checks | `backend/tests/test_openapi_contract.py`, rules in `backend/tests/contract_rules.py`; stack probe `docs/architecture/wp-003-evidence/drf-probe/` |
| Lock candidate | `aegis-api-v1.yaml` version `1.0.0-proposal.2`, SHA-256 `5e2d89a3baf37b0b866f9014e3af4704950ee7b85512cbf734e02e8b5d773f51` (also in `aegis-api-v1.yaml.sha256`; a test fails if the file changes without the digest) |

## Context

CORE-012 requires a public, documented, versioned REST API with pagination, filters, consistent errors and asynchronous job references. The PO requires the contract and the same-origin authentication design to be locked before any protected endpoint is exposed or a shared schema changes. ADR-003 deferred the DRF and generator adoption to WP-003 (D-03).

## Proposed conventions

| Topic | Rule |
|---|---|
| Versioning | The major version is in the path: `/api/v1/...`. Additive changes keep v1: new operations, new optional parameters, new response members and new values of open enumerations. See "Compatibility policy" below. A breaking change needs `/api/v2/`. The old version is then announced with `Deprecation` (RFC 9745) and `Sunset` (RFC 8594) headers and kept for at least one minor release. `GET /api/v1/meta` lists supported and deprecated versions. |
| Naming | Lower snake_case for paths, query parameters and JSON fields. Plural resource nouns. Actions as `POST .../{id}/<verb>`. camelCase `operationId`. |
| Media types | Requests and responses use `application/json`. Errors use `application/problem+json`. Unsafe requests whose body has another content type are rejected (415), so plain HTML forms cannot reach the API. |
| Errors | RFC 9457 problem details: `type` (`urn:aegis:problem:<code>`), `title`, `status`, optional `detail` and `instance`, plus a stable `code` and the `request_id`. A 400 adds `errors[]`, each with a JSON `pointer`, a `code` and a `detail`. A 5xx never contains internals. Every response carries `X-Request-ID`. |
| Authorisation outcomes | No valid session: 401 (`unauthenticated`) with `WWW-Authenticate: AEGIS-Session realm="aegis"` (see the boundary section). Authenticated but no permission, or failed CSRF or origin checks: 403 (`permission-denied`, `csrf-failed`). An object outside the caller's scope is 404, not 403, so its existence is not revealed (ADR-018). Each protected operation names its permission in `x-aegis-permission` (`<module>.<action>`). WP-005 maps permissions to roles. |
| Pagination | Opaque cursors. `limit` runs from 1 to 200, default 50. `cursor` is base64url, signed by the server and bound to the filters and sort; reusing it with other filters, another sort or another principal, or altering it, returns 400 `invalid-cursor`; a cursor older than 24 hours returns 400 `cursor-expired`. Both point at `#/query/cursor`, and clients recover by requesting the first page again. Every sort ends with `id` in the same direction as a unique tie-breaker (`x-aegis-sort-tiebreaker: id`), so the order is total and pages never skip or repeat an item. The response is `{data: [...], page: {limit, next_cursor, previous_cursor}}`, with an RFC 8288 `Link` header. No total count by default, because counts are costly on large tables. A later opt-in parameter can add one without breaking v1. |
| Filters and sort | Explicit, documented parameters per collection. Lists are comma-separated (`status=queued,running`). Instants use RFC 3339 with an offset, as `<field>_after` (inclusive) and `<field>_before` (exclusive). `sort` takes an allow-listed field, with `-` for descending. An unknown parameter returns 400 `unknown-parameter`, so typos do not silently widen a result. |
| Asynchronous work | Long-running operations answer `202 Accepted` with a `JobReference` (`id`, `kind`, `status`, `is_terminal`, `href`) and a `Location` header. `GET /api/v1/jobs/{id}` returns the `Job` with `status` (known values `queued`, `running`, `succeeded`, `failed`, `cancelling`, `cancelled`), `is_terminal`, `progress`, `result_href` and `problem`. `is_terminal` lets a client that meets an unknown later state decide whether to keep polling. Job state lives in PostgreSQL (ADR-001); the job runtime arrives in WP-008/015. Cancellation and `Idempotency-Key` semantics: see "Cancellation and retries" below. |
| Caching and concurrency | Authenticated responses are `Cache-Control: no-store`. Single resources carry an `ETag`, so later updates can require `If-Match` (412 on mismatch). |
| Rate limits | 429 with `Retry-After` on every operation. |

## Same-origin authentication boundary

1. **One origin.** The web interface, the API and the health endpoints share one origin behind Caddy (ADR-033). The contract has one relative server, `/`. No CORS headers are sent, so cross-origin scripts cannot read responses.
2. **Session cookie.** Name `__Host-aegis_session`: Secure, HttpOnly, `SameSite=Lax`, `Path=/`, no `Domain`. Server-side session, rotated at sign-in and privilege change. Issuing, MFA, expiry and revocation belong to WP-004 (DEC-029). This contract only assumes that the cookie exists.
3. **Unauthenticated response (F-023).** A protected operation without a valid session answers **401** with problem code `unauthenticated` and the challenge `WWW-Authenticate: AEGIS-Session realm="aegis"`, as RFC 9110 section 11.6.1 requires for 401. `AEGIS-Session` is a private scheme name that browsers do not act on, so no credential dialog appears. It tells any client that the credential is the web sign-in session (WP-004). The web interface reacts to 401 `unauthenticated` from any call by showing the sign-in page; a 403 never does. In DRF this is the authentication class's `authenticate_header()`. Without it DRF turns "not authenticated" into 403, which the probe confirms.
4. **CSRF (F-023).** Every unsafe method (POST, PUT, PATCH, DELETE) is checked with Django's `CsrfViewMiddleware` semantics; DRF's `SessionAuthentication` applies the same check. `CSRF_TRUSTED_ORIGINS` is the one configured public origin. All of these must hold, otherwise 403 `csrf-failed`:
   - The `X-CSRFToken` header carries the token from `GET /api/v1/session`, matching the CSRF cookie.
   - The `Origin` header equals the trusted origin. A different scheme, host, port or subdomain fails.
   - If the browser sends no `Origin`, the request is HTTPS and `Referer` is on the trusted origin. No `Origin` and no `Referer`, an HTTP `Referer` or a foreign `Referer` fail.
   - Fetch Metadata is an additional check only: `Sec-Fetch-Site` other than `same-origin` is refused, its absence is not a failure, and it never replaces the Origin or Referer check.
   The CSRF check runs before the permission check, so a forged request cannot probe permissions. JSON-only bodies add defence in depth. The contract records the rule as `x-aegis-csrf-policy`, and a contract rule requires it and the `csrf-failed` problem on every unsafe operation.
5. **Unauthenticated surface.** Only `GET /api/v1/meta`, read-only, which returns version numbers and nothing about the installation (no product version, host, configuration or organisation). The health endpoints `/livez` and `/readyz` stay outside `/api/` (WP-002). The contract test pins this allow list.
6. **API tokens and service accounts (DEC-029, WP-005) are not in this proposal.** No bearer scheme is declared, and the contract test rejects any unreviewed security scheme. If tokens are added later, they must be sent only in the `Authorization` header and never read from cookies. Only token-authenticated requests are exempt from CSRF. That needs a contract revision and PO review.
7. **Framing and content.** The application sends `X-Frame-Options: DENY` (already set in WP-002 settings), `X-Content-Type-Options: nosniff` and the CSP from ADR-004.

## Compatibility policy (F-024)

| Side | Rule | Enforced by |
|---|---|---|
| Responses | Open. Response objects never set `additionalProperties: false`, so v1 can add members. Enumerations in responses are open: they are marked `x-aegis-open-enum` and accept `OpenEnumValue` (a lower-case token) besides the known values. Clients ignore unknown members and treat unknown values as "unknown". | `compatibility_violations`; `test_old_clients_decode_later_additive_responses` validates a later job (new member, new state `paused`, new progress member) and session (new principal kind and members) against this revision. |
| Requests | Strict. Unknown query parameters are 400 `unknown-parameter`. Filter values use closed request-side enumerations (`JobStatusFilter`), so an unknown state is 400 `validation-error`. Request bodies, when they arrive, set `additionalProperties: false`. A new filter value is an additive change, because old clients never send it. | `compatibility_violations`; `test_request_filters_reject_unknown_states` |
| Terminal state | Every job representation carries `is_terminal`, so an old client can stop polling on a state it does not know. | `test_unknown_states_still_say_whether_to_poll` |
| Breaking | Removing or renaming a member, narrowing a type, closing an open enumeration, making an optional request parameter required, or changing a status code or problem code. These need v2. | Review; the contract digest test makes every change visible |

## Cancellation and retries (F-024)

`POST /api/v1/jobs/{job_id}/cancel` never creates a job. Every 202 returns the reference of the job in the path, with the same `id` and `href`.

| Job state when the request arrives | Outcome |
|---|---|
| `queued` | 202, `cancelled` (it never started) |
| `running` | 202, `cancelling`; later `cancelled`, or a terminal state if it finishes first |
| `cancelling` | 202, `cancelling`, no further effect |
| `cancelled` | 202, `cancelled` (the desired state is already reached) |
| `succeeded`, `failed` | 409 `job-finished`; the job is unchanged |
| a state added later | 409 `job-not-cancellable` unless a later revision says otherwise |

**Idempotency-Key** (optional) follows the IETF draft `draft-ietf-httpapi-idempotency-key-header`:

- **Scope:** the principal, the operation and the `job_id`.
- **Retention:** the first completed response (status, body, `Location`) is kept for 24 hours.
- **Replay:** the same key in the same scope returns the stored response with `Idempotent-Replayed: true`, even if the job has moved on. So a client that retries after a timeout sees exactly what the first request did.
- **Conflicts:** the same key for another job or operation is 422 `idempotency-key-reused`. A repeat while the first request is still running is 409 `idempotency-key-in-use`.
- **Without a key:** each request is judged against the current state using the table above. The operation is still safe to repeat, except that a job finishing in between turns a later repeat into 409 `job-finished`.

The contract's examples show the first request, a queued job, a repeat without a key and a replay with a key; `test_cancellation_replay_examples_keep_the_job_identity` checks them.

## Reconciliation with DEC-029 (WP-004)

| Concern | This contract fixes | Left to DEC-029 / WP-004 |
|---|---|---|
| Session credential | Cookie name `__Host-aegis_session`, Secure, HttpOnly, SameSite=Lax, Path=/ | Issuance at sign-in, MFA, rotation on sign-in and privilege change, idle and absolute expiry, revocation, recovery |
| Missing or invalid session | 401 `unauthenticated` with the `AEGIS-Session` challenge; the UI shows sign-in | The sign-in page and flows |
| CSRF | Django token in `X-CSRFToken` from `GET /api/v1/session`; strict Origin or HTTPS Referer; Fetch Metadata additional | Token rotation at sign-in, which Django does through `rotate_token` on login |
| `GET /api/v1/session` | Response shape (principal, csrf_token, expires_at) | The values of `expires_at` and any further members (open response) |
| API tokens and service accounts | Not declared; the contract test rejects any other security scheme | Whether to add them, their scheme, scope and revocation; the CSRF exemption for token-only requests |

If WP-004 needs a different cookie name or attributes, or another unauthenticated behaviour, that is a contract revision for PO review, not an implementation detail.

## Stack compatibility check (DEC-056, 2026-12-17)

| Package | Latest stable | Declared support | Probe result |
|---|---|---|---|
| djangorestframework | 3.18.3 | Django 5.2, 6.0 and 6.1; Python 3.10 to 3.15 | PASS |
| drf-spectacular | 0.30.0 | Classifiers up to Django 6.0 and Python 3.14; no Django 6.1 classifier, but `Django>=2.2` with no upper bound | PASS: emits OpenAPI 3.1.0 that openapi-spec-validator accepts |
| uritemplate / inflection | 4.2.0 / 0.6.1 | drf-spectacular dependencies | installed by the probe lock |

The disposable probe (`docs/architecture/wp-003-evidence/drf-probe/`, with its own `uv.lock`, run in CI) uses Django 6.1.4, DRF 3.18.3 and drf-spectacular 0.30.0 on Python 3.14. It passes 13 of 13 tests (`probe-run.log`):

- Public meta needs no session.
- Unauthenticated gives 401 with the exact challenge and `application/problem+json`.
- Plain DRF session authentication has no challenge, which would give 403.
- Each of these gives 403 `csrf-failed` with Django's reason: a missing token, a cross-site `Origin`, a same-site but different `Origin`, no `Origin` and no `Referer` over HTTPS, a foreign `Referer`, and an HTTP `Referer`.
- Each of these gives 202: the token with a same-origin `Origin`, and the token with an HTTPS same-origin `Referer` and no `Origin`.

Findings that the implementation must handle:

- **Import order.** The authentication class must not import `rest_framework.views`. DRF loads `DEFAULT_AUTHENTICATION_CLASSES` while that module is still being imported, which causes a circular import. Keep the class and the exception handler in separate modules.
- **Fetch Metadata.** Django does not check `Sec-Fetch-Site`. The additional check is a small AEGIS middleware, which needs its own tests at implementation; the probe does not cover it.
- **Schema generation.** drf-spectacular needs an `OpenApiAuthenticationExtension` for the custom authentication class. It also needs serializers or `extend_schema` on each view before the generated document can be compared with the locked contract. Function views without them produce paths with no bodies.

The DRF and drf-spectacular versions are added to the backend lock only when implementation is authorised. They are re-checked against DEC-056 at that point.

## Implementation plan (after the PO locks the contract)

- Adopt DRF and drf-spectacular at the versions the probe verified, or later stable releases re-verified under DEC-056.
- Implement shared components (the problem renderer, the cursor paginator, the strict query parser, the CSRF and origin checks) before any resource.
- Add a CI test that generates the OpenAPI document from the code and compares it with the locked contract file. Any drift fails.
- Add runtime permission tests per operation: anonymous gets 401; authenticated without the permission gets 403; an out-of-scope object gets 404; a missing CSRF token gets 403 `csrf-failed`; a cross-origin `Origin` gets 403.

## Compatibility notes

- No API is served today. A test asserts that `/api/v1/meta`, `/api/v1/session` and `/api/v1/jobs` do not resolve, so this proposal changes no running behaviour, shared schema or authentication assumption.
- The job resource shape fixes field names that WP-008/015 must keep. New job states are additive values of the open `JobStatus` and need `is_terminal` set correctly.
- Revision 2 changes from revision 1: the 401 challenge, the CSRF policy, open response objects and enumerations with a separate closed filter enumeration, `is_terminal`, cursor expiry and the tie-breaker, the cancellation table with idempotency scope and the 422 response. Nothing was served in either revision, so no client is affected.
- `/livez` and `/readyz` keep their WP-002 paths and are not versioned API endpoints.
- If the PO prefers page-number pagination for small administrative lists, a separate `page`/`page_size` convention can coexist. This proposal keeps one convention for consistency.

## PO disposition — 2026-12-17 UTC

At `727f2586c9919d5ca9452ff90badab173881af546234bf3ba0e3e8975355d4e4`, approve the private `AEGIS-Session` 401 challenge and strict Django CSRF boundary at design level (F-023). The fixed cookie boundary remains subject to DEC-029 implementation review. Approve open response objects and enums, strict requests, explicit terminal-state signalling and the proposed cancellation transitions as design choices.

The contract stays Proposed while F-025 and F-026 are corrected. Cancellation replay and key conflicts must respect current permission and object visibility. A unique tie-breaker orders an unchanged result set. Describe the effects of changing data between pagination requests. See [COORD-20261217-PO-001](../../project/AGENT_COORDINATION.md#coord-20261217-po-001--wp-003-api-contract-lock-corrections). PO will consider the next contract digest before locking ADR-014 or approving protected endpoints, shared schema or runtime dependency adoption.
