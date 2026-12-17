<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-014 — Versioned REST API v1 contract and same-origin authentication boundary

| Field | Value |
|---|---|
| Status | **Proposed** detailed design. The constraint "versioned REST API" is Confirmed. This contract is not locked until the PO records a disposition (DEC-028 WP-003 portion). Revision 2 (2026-12-17) answers F-023 and F-024 from COORD-20261216-PO-006. Revision 3 (2026-12-17) answers F-025 and F-026 from COORD-20261217-PO-001. |
| Date / proposer | 2026-12-16, DEV |
| Approver | PO. The session and CSRF assumptions interact with DEC-029 (WP-004). |
| Related | CORE-012, DEC-018, DEC-028, DEC-029, ADR-001, ADR-003, ADR-004, ADR-018, NFR-002/007, COORD-20261216-PO-005 |
| Contract | [`backend/contracts/openapi/aegis-api-v1.yaml`](../../backend/contracts/openapi/aegis-api-v1.yaml) (OpenAPI 3.1.1, `x-aegis-contract-status: proposed`) |
| Checks | `backend/tests/test_openapi_contract.py`, rules in `backend/tests/contract_rules.py`; stack probe `docs/architecture/wp-003-evidence/drf-probe/` |
| Lock candidate | `aegis-api-v1.yaml` version `1.0.0-proposal.3`, SHA-256 `5092e51ad71b6da22960f907aa6d2db21dc4b0246f7ff38ca192b1de25bcf489` (revision 3, answering F-025 and F-026; also in `aegis-api-v1.yaml.sha256`; a test fails if the file changes without the digest) |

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
| Pagination | Opaque cursors. `limit` runs from 1 to 200, default 50. `cursor` is base64url, signed by the server and bound to the filters and sort; reusing it with other filters, another sort or another principal, or altering it, returns 400 `invalid-cursor`; a cursor older than 24 hours returns 400 `cursor-expired`. Both point at `#/query/cursor`, and clients recover by requesting the first page again. Every sort ends with `id` in the same direction as a unique tie-breaker (`x-aegis-sort-tiebreaker: id`), so the order is total. Paging is live keyset (`x-aegis-pagination`): see "Live keyset pagination" below for what happens when data changes between requests. The response is `{data: [...], page: {limit, next_cursor, previous_cursor}}`, with an RFC 8288 `Link` header. No total count by default, because counts are costly on large tables. A later opt-in parameter can add one without breaking v1. |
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

**Evaluation order (F-025).** Each request passes these steps in order (`x-aegis-evaluation-order`), and only the last two can touch an idempotency record:

1. Authentication: otherwise 401 `unauthenticated`.
2. CSRF: otherwise 403 `csrf-failed`.
3. The caller's current `jobs.cancel` permission: otherwise 403 `permission-denied`.
4. The current visibility of the job to the caller: otherwise 404 `not-found`, the same answer as for a job that does not exist.
5. Idempotency lookup and reservation.
6. The state transition in the table above.

A caller stopped at steps 1 to 4 gets the ordinary answer, with no `Idempotent-Replayed` header, no 409 `idempotency-key-in-use`, no 422 `idempotency-key-reused` and no stored body. So a denied caller cannot tell whether a key was ever used.

**Idempotency-Key** (optional) follows the IETF draft `draft-ietf-httpapi-idempotency-key-header`, as recorded in `x-aegis-idempotency`:

- **Namespace and binding:** keys live in a per-principal namespace. The first use binds a key to the operation and the `job_id`. The same key from another principal is a different key: it neither replays nor conflicts.
- **Key bounds:** 8 to 128 printable ASCII characters, compared exactly.
- **What is stored:** only a 202 (status, body, `Location`), for 24 hours. 401, 403, 404, 409, 422, 429 and 5xx are never stored. A request that ends without a 202 releases its reservation, so the key can be used again.
- **Replay:** an authorised caller repeating the key for the same target gets the stored 202 with `Idempotent-Replayed: true`, even if the job has moved on. So a client that retries after a timeout sees exactly what the first request did.
- **Conflicts:** the same key for another job or operation is 422 `idempotency-key-reused`.
- **Concurrency:** the key is reserved atomically, with a unique (principal, key) record in the same transaction that locks the job row and applies the transition. A second request that finds an open reservation gets 409 `idempotency-key-in-use` at once; it does not wait.
- **Authorisation changes:** while permission is revoked or the job is out of scope, the caller gets the ordinary 403 or 404; the record is neither returned nor changed. If authorisation is restored within the 24 hours, the stored 202 is replayed again.
- **Without a key:** each request is judged against the current state using the table above. The operation is still safe to repeat, except that a job finishing in between turns a later repeat into 409 `job-finished`.

The contract's examples show the first request, a queued job, a repeat without a key and a replay with a key; `test_cancellation_replay_examples_keep_the_job_identity` checks them.

The contract lists ten scenarios in `x-aegis-idempotency.scenarios`: allowed replay, revoked permission, changed scope, unauthenticated, CSRF failure, separate principal, separate principal denied, key reused elsewhere, concurrent repeat and restored authorisation. `test_contract_replay_scenarios_hold_in_the_reference_model` runs each one against an executable reference model (`backend/tests/reference_models.py`, test-only). Further tests check four things:
- A denied caller gets the same answer whether or not a record exists.
- Only a 202 is stored, and other outcomes release the key.
- A replay returns the stored reference after the job has moved on.
- Records expire after 24 hours.

### Runtime test plan for the jobs implementation

When `cancelJob` is implemented, the same scenarios become HTTP tests against the PostgreSQL-backed service, using the reference model as the oracle:
- Every scenario runs against the real endpoint, with real sessions, CSRF tokens and permission and scope data (WP-005 provides roles; until then a test-only policy).
- **Concurrency:** two transactions race with the same key. Exactly one gets 202; the other gets 409 `idempotency-key-in-use` or, after the first commits, the replay. No duplicate transition is recorded.
- **Isolation:** two principals use the same key on the same job, and their records stay independent.
- **Expiry and release:** a record expires after 24 hours; a 409 `job-finished` leaves no record.
- **No leaks:** for every denied scenario, the response headers and body are byte-identical whether or not a record exists.

## Live keyset pagination (F-026)

The contract chooses live keyset pagination and records it as `x-aegis-pagination` on each collection. The default `-created_at` and the `id` tie-breaker are kept.

- **Position.** A cursor holds the (sort value, `id`) of the last item of its page (`next_cursor`) or the first item (`previous_cursor`). The next page is the first `limit` items of the current data, under the current filters and the caller's current visibility, that sort strictly after (or before) that position. The position item need not still exist.
- **Unchanged data.** If no matching item is created, deleted, changed in its sort key or changed in filter membership, following `next_cursor` visits every item exactly once, in order, also across ties in the sort value.
- **Concurrent changes.**
  - An item that did not change between requests is never skipped or repeated.
  - An item whose sort key moved across the position can be repeated (moved ahead) or skipped (moved behind). Only `updated_at` sorts are exposed to this, because `created_at` never changes.
  - An item that left the filter or the caller's visibility is not returned again; one that entered is returned only if it sorts after the position.
  - New jobs appear on a fresh first page under the default sort.
  - Pages are not snapshots and have no totals.
- **Cursor errors.** 400 `invalid-cursor` for a malformed or altered cursor, or one used with another sort, other filters or another principal. 400 `cursor-expired` after 24 hours.

A snapshot or "as of" cursor was considered. It would need either long-lived database snapshots or a versioned history of every row. Neither fits a single-instance PostgreSQL deployment (DEC-021), and clients would still see stale data. Removing the `updated_at` sorts would avoid moved keys but not changes in membership, so they are kept and the behaviour is documented.

Evidence: the executable reference pager in `backend/tests/reference_models.py`, with fixtures in `backend/tests/test_reference_semantics.py`:
- Tied sort values in all four sorts, ascending and descending.
- `previous_cursor`.
- A moved sort key affects only the moved item: one item repeated, one skipped, every unchanged item exact.
- Filter membership changes, new items, lost visibility and a deleted position item.
- A cursor rejected for another sort, filter or principal, after expiry, or when altered.

Contract rules require the mode, the tie-breaker and the four statements.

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

## Implementation plan: proposed follow-on slice (after the PO locks the contract)

**Slice A: API foundation, WP-003.** Only `meta` and `session` are served.

1. Adopt DRF and drf-spectacular in the backend lock: the probe versions or later stable releases. This needs a fresh DEC-056 check, a licence review (BSD-3-Clause; uritemplate is BSD-3-Clause or Apache-2.0; inflection is MIT) and pip-audit.
2. Shared components, each with unit tests:
   - The RFC 9457 problem renderer and exception handler, in a module that does not import `rest_framework.views`.
   - A strict query parser: unknown parameters give `unknown-parameter`, closed filter enumerations give `validation-error`.
   - The keyset paginator: signed cursors, sort binding, expiry and `Link` headers. The reference model is its oracle.
   - The `AEGIS-Session` authentication class and the Fetch Metadata middleware.
3. `GET /api/v1/meta`, public and read-only.
4. `GET /api/v1/session`, returning the principal and CSRF token, against a test-only session fixture. No sign-in is exposed, because that is WP-004.
5. A CI check that generates the schema with drf-spectacular and compares it with the reviewed contract file for the served operations. Any difference fails.
6. Runtime tests for both operations: 401 with the challenge, the problem format, `no-store`, `X-Request-ID`, and the absence of instance details in `meta`.

**Not in slice A:**
- WP-004: the session lifecycle (sign-in, MFA, rotation, expiry, revocation, recovery) and any API tokens, under DEC-029.
- WP-005: the resource policy and roles behind `x-aegis-permission`, and the scope checks behind the 404 rule.
- WP-008/015: the jobs runtime and data model, which are the shared schema. `listJobs`, `getJob` and `cancelJob` are implemented there with the runtime tests above, including the replay and concurrency tests.
- WP-002: integration of the frontend and API into the product image.

## Compatibility notes

- No API is served today. A test asserts that `/api/v1/meta`, `/api/v1/session` and `/api/v1/jobs` do not resolve, so this proposal changes no running behaviour, shared schema or authentication assumption.
- The job resource shape fixes field names that WP-008/015 must keep. New job states are additive values of the open `JobStatus` and need `is_terminal` set correctly.
- Revision 3 changes from revision 2: the evaluation order and `x-aegis-idempotency` (per-principal namespace, binding, storage of 202 only, atomic reservation, authorisation changes, ten scenarios), and `x-aegis-pagination` (live keyset semantics). No schema or status code of revision 2 changed.
- Revision 2 changes from revision 1: the 401 challenge, the CSRF policy, open response objects and enumerations with a separate closed filter enumeration, `is_terminal`, cursor expiry and the tie-breaker, the cancellation table with idempotency scope and the 422 response. Nothing was served in either revision, so no client is affected.
- `/livez` and `/readyz` keep their WP-002 paths and are not versioned API endpoints.
- If the PO prefers page-number pagination for small administrative lists, a separate `page`/`page_size` convention can coexist. This proposal keeps one convention for consistency.

## PO disposition — 2026-12-17 UTC

At `727f2586c9919d5ca9452ff90badab173881af546234bf3ba0e3e8975355d4e4`, approve the private `AEGIS-Session` 401 challenge and strict Django CSRF boundary at design level (F-023). The fixed cookie boundary remains subject to DEC-029 implementation review. Approve open response objects and enums, strict requests, explicit terminal-state signalling and the proposed cancellation transitions as design choices.

At `0a6be6ab19f1d7e770c4c136c55fe5458fbe5032c97976a5c98fc5ffc6e4e190`, approve the current authorization-before-replay and live keyset design (F-025 and F-026). Keep the contract Proposed pending F-027. A PostgreSQL uniqueness conflict can wait on an uncommitted transaction; the reference model alone cannot substantiate the nonwaiting guarantee. Define achievable observable contention and rollback behavior, verify it in PostgreSQL, and resubmit the exact contract digest. The isolated API foundation may proceed under [COORD-20261217-PO-002](../../project/AGENT_COORDINATION.md#coord-20261217-po-002--wp-003-retry-contract-and-isolated-api-foundation). Protected routes, runtime dependency adoption and shared schema remain gated.
