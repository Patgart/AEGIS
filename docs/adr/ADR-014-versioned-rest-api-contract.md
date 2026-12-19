<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-014 — Versioned REST API v1 contract and same-origin authentication boundary

| Field | Value |
|---|---|
| Status | **Accepted** by PO on 2026-12-17. Contract revision 5 locked at SHA-256 `9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba` (DEC-028). |
| Date / proposer | 2026-12-16, DEV |
| Approver | PO. The session and CSRF assumptions interact with DEC-029 (WP-004). |
| Related | CORE-012, DEC-018, DEC-028, DEC-029, ADR-001, ADR-003, ADR-004, ADR-018, NFR-002/007, COORD-20261216-PO-005 |
| Contract | [`backend/contracts/openapi/aegis-api-v1.yaml`](../../backend/contracts/openapi/aegis-api-v1.yaml) (OpenAPI 3.1.1, reviewed bytes retain `x-aegis-contract-status: proposed`; the acceptance record is this ADR) |
| Checks | `backend/tests/test_openapi_contract.py`, rules in `backend/tests/contract_rules.py`; reference semantics `backend/tests/test_reference_semantics.py`; PostgreSQL contention `backend/tests/test_pg_contention.py` (CI job `backend-postgres`); isolated foundation `backend/api_foundation/`; stack probe `docs/architecture/wp-003-evidence/drf-probe/` |
| Locked contract | `aegis-api-v1.yaml` version `1.0.0-proposal.5`, SHA-256 `9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba` (revision 5, one contention deadline; also in `aegis-api-v1.yaml.sha256`; a test fails if the file changes without the digest). Revision 4 was `baa6f11a2250…`, revision 3 `5092e51ad71b…`. |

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
- **What is stored:** only a 202 (status, body, `Location`), for 24 hours from `completed_at`. The statement that stores the 202 records `completed_at` immediately before the transaction commits, so the 24 hours start at completion, not at arrival. 401, 403, 404, 409, 422, 429 and 5xx are never stored. A request that ends without a 202 rolls back its reservation, so the key can be used again. The next request with an expired key replaces the record and is a first use.
- **Replay:** an authorised caller repeating the key for the same target gets the stored 202 with `Idempotent-Replayed: true`, even if the job has moved on. So a client that retries after a timeout sees exactly what the first request did.
- **Conflicts:** the same key for another job or operation is 422 `idempotency-key-reused`.
- **Concurrency:** bounded waiting, described in the next section (F-027).
- **Authorisation changes:** while permission is revoked or the job is out of scope, the caller gets the ordinary 403 or 404; the record is neither returned nor changed. If authorisation is restored within the 24 hours, the stored 202 is replayed again.
- **Without a key:** each request is judged against the current state using the table above. The operation is still safe to repeat, except that a job finishing in between turns a later repeat into 409 `job-finished`.

The contract's examples show the first request, a queued job, a repeat without a key and a replay with a key; `test_cancellation_replay_examples_keep_the_job_identity` checks them.

### Contention and rollback (F-027)

Revision 3 promised that a second request with an open key gets 409 at once. PostgreSQL cannot see an uncommitted row, and a unique-index insert that conflicts with one waits for the other transaction to end ([PostgreSQL 18, 62.5 Index Uniqueness Checks](https://www.postgresql.org/docs/18/index-unique-checks.html)). Revision 4 therefore specified bounded waiting instead of an immediate 409. A committed "in progress" reservation in its own transaction was rejected: it needs a second commit per request, cleanup of rows orphaned by crashes and its own expiry rules.

Revision 4 enforced the bound with `lock_timeout` set to the remaining budget before each statement. The PO found (F-027, PO-003) that `lock_timeout` applies to each lock acquisition separately: one statement can wait several times (successive holders of a key, or a tuple lock followed by a transaction lock), and a phase that started with no budget left still got 1 ms. Revision 5 therefore never lets the database queue the request. Both contention points use non-blocking attempts, repeated until one deadline. Transaction-scoped advisory locks are used for the key; they are released automatically at commit or rollback, so they add no commit and need no cleanup.

One request is one READ COMMITTED transaction (reference: `backend/tests/pg_reference.py`):

1. Authorisation reads (permission, visibility). Plain reads never wait for row locks, so a denied caller never waits for anyone.
2. Take the key lock: `pg_try_advisory_xact_lock(class, hashtext(principal, key))`, which returns at once. Every request with a key takes it before touching the key record, so holding it means no other open request has the key. A hash collision only makes two unrelated keys wait for each other, within the same bound.
3. Reserve the key: `INSERT … ON CONFLICT (principal, key) DO UPDATE … WHERE completed_at < now − 24 h`. With no conflicting row the record is reserved. A committed, unexpired row is not changed; it is the replay source (same target) or the 422 (other target). Because the key lock is held, this statement never waits.
4. Lock the job row with `SELECT … FOR UPDATE SKIP LOCKED`, which returns no row instead of waiting, and apply the transition. Requests for the same job with other keys, or without a key, contend here.
5. Store the 202 and `completed_at` in the record, then commit. The transition and the stored 202 commit together or not at all.

The **contention bound** (`x-aegis-idempotency.contention-bound`) is one deadline, 2 seconds after the request starts. Steps 2 and 4 repeat their non-blocking attempt, sleeping 10 ms and doubling to at most 50 ms in between, until the deadline. Each step makes at least one attempt even when the deadline has passed, so a request that waited the whole bound for the key still proceeds if the job is free. Only an attempt that fails at the deadline is contention (409 with `Retry-After`). As a safety net the transaction sets `lock_timeout` to 5 seconds: a correct transaction never waits for a lock, so reaching it is a defect and fails as an internal error, never as a 409. Any other SQL error is also an internal error. The lock order is always key, then job row, so two requests cannot deadlock. Observable behaviour:

| While the first request (key K, job J) is open, the second request… | …and the first request | Answer to the second request |
|---|---|---|
| repeats K for J | commits within the bound | the stored 202 with `Idempotent-Replayed: true`, after the first commits |
| repeats K for J | rolls back (409, error, lost connection, server stop) | evaluated as a first use: 202 without `Idempotent-Replayed` |
| repeats K for J | stays open past the bound | 409 `idempotency-key-in-use`, `Retry-After: 1`; nothing stored |
| sends K for another job J2 | commits | 422 `idempotency-key-reused` |
| sends K for J2 | rolls back | the second request takes K for J2 (the first committed use binds the key) |
| is another principal, K for J2 | any | never waits for the first request's key |
| is another principal, K for J | commits | waits for the job row, then 202 for the current state, with its own record |
| uses another key, or none, for J | stays open past the bound | 409 `job-busy`, `Retry-After: 1`; nothing stored |
| is denied (401, 403, 404) | any | the ordinary denial at once; no waiting, no key information |
| sends K for J while another of its requests holds K (for J2) and a third holds J | the key holder rolls back after 1.5 s, the job holder stays open | 409 `job-busy` at the deadline (2 s in total, not 1.5 s + 2 s) |

**Interruption.** A request that ends without committing leaves no transition, no record and no stored response: PostgreSQL rolls back the transaction of a lost connection or stopped server. A client that lost the response repeats the request with the same key and gets either the stored 202 or a fresh evaluation, never a stale result. Retryable 409s carry `Retry-After`; the open request is not affected by them.

**Evidence.** `backend/tests/test_pg_contention.py` runs every contract scenario, and the cases above, on a real PostgreSQL server with one connection and one thread per request. Synchronisation uses a hook that the reference calls when a request starts to wait (its first attempt failed) and an event that holds the first request open before it stores its result. Revision 5 adds tests for accumulated waits on the key and then the job, successive holders of the key and of the job (a second plain SQL transaction queued on the lock takes it from the first holder), a free lock taken after the deadline, an unrelated SQL error and an unexpected lock wait, which must not become 409s. Each test checks the exact numbers of committed transitions and records, the response order (the waiting request ends after the first request ends) and wall-clock bounds: a bound case takes at least 2 s and at most 2 s plus the declared tolerance of 1 s; a request that must not wait takes at most 0.5 s. CI job `backend-postgres` runs it against the official `docker.io/library/postgres:18-trixie@sha256:768da55b…` image (the deployment baseline, server 18.7). The run is recorded in [`pg-contention-ci.md`](../architecture/wp-003-evidence/pg-contention-ci.md).

### Scenarios and reference model

The contract lists sixteen scenarios in `x-aegis-idempotency.scenarios`: allowed replay, revoked permission, changed scope, unauthenticated, CSRF failure, separate principal, separate principal denied, key reused elsewhere, restored authorisation, expired record, and six concurrent ones (repeat committed, repeat rolled back, repeat past the bound, other target, other principal, job lock past the bound). Each concurrent scenario states how the first request ends (`first-request`). `test_contract_replay_scenarios_hold_in_the_reference_model` runs each one against an executable reference model (`backend/tests/reference_models.py`, test-only), in which an open request's writes stay invisible until it commits, and `test_contract_scenarios_hold_on_postgresql` runs each one on PostgreSQL. Further tests check four things:
- A denied caller gets the same answer whether or not a record exists.
- Only a 202 is stored, and other outcomes release the key.
- A replay returns the stored reference after the job has moved on.
- Records expire after 24 hours.

### Runtime test plan for the jobs implementation

When `cancelJob` is implemented, the same scenarios become HTTP tests against the PostgreSQL-backed service, using the reference model as the oracle:
- Every scenario runs against the real endpoint, with real sessions, CSRF tokens and permission and scope data (WP-005 provides roles; until then a test-only policy).
- **Concurrency:** the cases of `test_pg_contention.py`, repeated through the HTTP endpoint with the production transaction code. One key yields at most one committed transition; waits stay within the contention bound.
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

DRF 3.18.3 entered the backend lock in the public metadata slice (PO-004); drf-spectacular 0.30.0 is in its development group (PO-003). Both were re-checked against DEC-056 then.

## Public metadata slice (COORD-20261217-PO-004)

The isolated foundation of PO-002/PO-003 (`backend/api_foundation/`, own lock) was moved into the backend and removed. Its evidence is in [`api-foundation-adoption.md`](../architecture/wp-003-evidence/api-foundation-adoption.md) (historical).

**Runtime code** (`backend/src/aegis/api/`, shipped in the image, Django and DRF only):

- `problems.py`: the DRF exception handler and Django 404/500 handlers. Every error is `application/problem+json` with `type`, `title`, `status`, `code` and `request_id`. 401 carries the `AEGIS-Session` challenge, 405 carries `Allow`, 429 carries `Retry-After`, and 500 carries no exception text.
- `request_id.py`: a server-generated `X-Request-ID` on every response, first in `MIDDLEWARE`, so health responses and redirects carry it too. A client-supplied value is ignored.
- `query.py`: strict query parsing from a declaration per operation. Undeclared names give 400 `unknown-parameter` (reported before value errors); repeated parameters, empty values, values out of range, malformed integers, unknown enum values, duplicate list values and date-times without an offset give 400 `validation-error`, each with `#/query/<name>`. DRF's `?format=` override is off.
- `views.py`: `getApiMeta`, version-only, public, with a per-client rate limit.
- `urls.py`: exactly `getApiMeta`.

**Settings** (`aegis.settings`, the production settings): `REST_FRAMEWORK` with no authentication class, `IsAuthenticated` as the default permission (meta overrides it with `AllowAny`), JSON only, the problem handler, `URL_FORMAT_OVERRIDE = None`, no user object for anonymous requests (DRF runs without `django.contrib.auth`; `INSTALLED_APPS` is still only `aegis.ops`, so no migration is added). Rate limit: scope `api-meta`, `AEGIS_API_META_RATE`, default `60/min`, keyed on the client address that the AEGIS Caddy proxy reports (`NUM_PROXIES = 1`).

**Registration.** `aegis.urls` (production) is unchanged: `/livez` and `/readyz` only. `apidev.urls` (development and CI, not in the image) adds exactly `getApiMeta` and makes every unknown URL a 404 problem. `apidev.settings` is `aegis.settings` with that URL configuration and nothing else. Default production registration waits for packaged integration (WP-002).

**Schema tooling (F-028).** drf-spectacular is in the `dev` group, so `uv export --no-dev`, which the image build installs, never contains it. The OpenAPI description of the view is an `OpenApiViewExtension` in `apidev/schema/`, loaded only by `apidev.schema_settings`. `schema_tests/test_parity.py` generates the served operations from `apidev.urls` and compares them with the locked contract (operationId, tags, effective security, statuses, media types, headers and resolved response schemas), with a drift self-test.

**Runtime-only check.** `apidev/runtime_smoke.py` runs in an environment synced with `--no-dev`: the installed distributions must be exactly the runtime closure, no generator-only or test package may be installed or imported, Django's checks pass, and gunicorn serves meta, problems, the rate limit, the gated URLs (404) and the health endpoints as before. Evidence: [`api-meta-slice.md`](../architecture/wp-003-evidence/api-meta-slice.md).

**Rate limit disposition (PO-005).** The 60/minute default is approved as a best-effort development/CI setting for this read-only endpoint. Its counters are worker-local and not atomic: DRF keeps a request-time history per client in Django's default per-process memory cache and reads and writes it without a lock, so each gunicorn worker counts separately (effective limit up to workers × rate) and concurrent requests in one worker can both pass the last free slot. In relay mode the address Caddy sees is the operator proxy's, so all relayed clients can share one bucket. A shared counter is not part of this slice. The 429 `rate-limited` problem with `Retry-After` stays as the contract says.

**Checks before default route registration** (each needs evidence and a PO disposition; none is done in this slice):

1. Trusted client address: with disposable proxy fixtures, show which address the throttle keys on in integrated mode (Caddy facing clients) and in relay mode (operator proxy in front of Caddy), including client-supplied `X-Forwarded-For`.
2. Multi-worker behaviour: measure the effective limit with the production worker count (`AEGIS_WEB_WORKERS`, default 2) and record it; the PO decides the production policy (per-worker best effort, or a shared counter).
3. Packaged runtime: the app image ships `THIRD-PARTY-NOTICES.txt` for the runtime closure, and the runtime-only startup check runs against the built image, not only a `--no-dev` environment.
4. Same-origin routing: Caddy forwards `/api/v1/` to the app in both proxy modes and the health endpoints keep their behaviour (deployment suite).

**Pre-registration evidence (COORD-20261217-PO-006).** Deployment-suite section `37-api-preview` measured `getApiMeta` behind Caddy with a test-only Compose overlay (no change to the image, default routes, bundle or trust boundaries); details and logs in [`api-preregistration.md`](../architecture/wp-003-evidence/api-preregistration.md). Status of the checks above, deploy run 50030229073 at `5da001a`, amd64 and arm64:

1. Trusted client address: measured. The throttle keys on Caddy's TCP peer in both modes; client-supplied `X-Forwarded-For`, `Forwarded` and `X-Real-IP` never change it. Integrated: clients reaching Caddy directly get their own bucket; loopback clients of the published port share the ingress gateway's. Relay: every public client shares the operator proxy's bucket.
2. Multi-worker behaviour: measured. With 2 workers the effective limit was 2 × rate (10 of 40 at 5/min, 120 of 150 at the 60/min default). Production policy: PO decision requested (options A–D and the DEV recommendation in the evidence file).
3. Packaged runtime: the runtime-only smoke check passes inside the built image; the image ships no `THIRD-PARTY-NOTICES.txt` (prerequisite P1). gunicorn's control socket fails on the read-only root filesystem at every start (P3).
4. Same-origin routing: Caddy forwards `/api/v1/` in both modes with valid TLS and unchanged health behaviour; the default URL configuration does not register the route or the problem handlers (P2).

**Query error pointers (F-030).** `#/query/<name>` carries the decoded parameter name as one RFC 6901 reference token (`~` as `~0`, `/` as `~1`), in URI fragment form (UTF-8, percent-encoded where needed, so `%` becomes `%25`). Simple names are unchanged.

**Keyset pager and protected boundary (COORD-20261217-PO-009).** Two shipped, unregistered runtime modules, exercised through disposable test-only fixtures; evidence in [`api-pager-boundary.md`](../architecture/wp-003-evidence/api-pager-boundary.md).

- `pagination.py`: the live keyset pager of "Live keyset pagination" above, with the reference pager as test oracle. Cursors are HMAC-SHA-256 signed under `SECRET_KEY` (fallbacks accepted when opening), carry a keyed digest of the binding (operation, principal, sort, filters) instead of the values, and are at most 512 base64url characters. Integrity and binding failures are `invalid-cursor`, age over 24 hours `cursor-expired`. The `Link` header carries `next` and `prev`. Data access is a `KeysetSource`; the database source comes with the jobs data model.
- `boundary.py`: the session authentication step (401 with the `AEGIS-Session` challenge; WP-004 supplies the session lookup), the unsafe-request check (Django `CsrfViewMiddleware` semantics with the `X-CSRFToken` header as the only token source, then Fetch Metadata as an additional check; 403 `csrf-failed`, logged only as a bounded reason code with the request ID) and the body check (a non-empty body that is not `application/json` is 415 `unsupported-media-type`, decided from the headers whether or not the handler reads the body), both inside authentication so they run before permissions, and a base view that sets `Cache-Control: no-store`. Order for unsafe requests: authentication, CSRF, body media type, permission, visibility (F-033, F-034).
- Test fixtures (`tests/api/boundary_fixtures.py`) supply synthetic sessions, permissions and jobs. They show the boundary rules, not production readiness of sessions (WP-004), permissions and scopes (WP-005) or jobs (WP-008/015).

### Option C mode policy in the packaged preview (COORD-20261217-PO-011, DEV)

`aegis.api.meta_policy` maps `AEGIS_PROXY_MODE` to the app-side `getApiMeta` limiter: absent or `integrated` keeps it, `relay` omits it, and any other value (including empty) refuses start-up without logging the value. `ApiMetaView` drops its throttle only when `AEGIS_API_META_APP_LIMITER` is exactly `False`; `aegis.settings` does not set it, so the default and development/CI behaviour are unchanged. Only the disposable preview settings apply the policy. Deployment suite section 38 shows: absent and `integrated` limited with 429 `rate-limited` and `Retry-After`; invalid values refuse to start; behind the relay, app mode absent is still limited and `relay` is unlimited at the app. Forwarding trust is unchanged. Evidence: [packaged-preview.md](../architecture/wp-003-evidence/packaged-preview.md). Production wiring stays gated on WP-002 and PO review.

### Default route configuration, development candidate (COORD-20261219-PO-002, DEV, proposed for review)

`aegis.urls` registers `GET /api/v1/meta` (`getApiMeta`) next to `livez` and `readyz`; every other contract operation, the schema and all fixture routes stay unregistered and answer the 404 `not-found` problem. `aegis.settings` now applies the option C policy from the environment (`AEGIS_API_META_APP_LIMITER = meta_limit_policy(os.environ).app_limiter`), and `deploy/bundle/compose.yaml` passes the installation's `AEGIS_PROXY_MODE` (validated by `aegisctl` as `integrated` or `relay`) to the app, so relay installations run without the app-side limiter and integrated ones keep it. An empty or unknown value refuses start-up. Tests: `backend/tests/web/test_product_wiring.py` (fresh interpreter with the production settings), `tests/api/test_routes.py`, `tests/test_openapi_contract.py`; deployment suite sections 37 and 38. Evidence: `docs/architecture/wp-003-evidence/default-route-candidate.md`. Branch-local only; no merge, release or production deployment.

PO review recorded by DEV: at `d584e91654bf03f8963d5c87d73cc248a73aea4d003ea9a71d230d19c7ccd189` the PO found the branch-local route and option C wiring consistent with the accepted public metadata and proxy policy (COORD-20261219-PO-004, DECISION_LOG 2026-12-19); the candidate as a whole is Changes Requested for the supply-chain findings F-037/F-038. Contract, proxy model and runtime service set unchanged.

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

- The production URL configuration serves no API: tests assert that `/api/v1/meta`, `/api/v1/session` and `/api/v1/jobs` do not resolve in `aegis.urls`. Only the development/CI configuration `apidev.urls` serves `getApiMeta` (PO-004). The visible production change is the `X-Request-ID` header on every response.
- The job resource shape fixes field names that WP-008/015 must keep. New job states are additive values of the open `JobStatus` and need `is_terminal` set correctly.
- Revision 5 changes from revision 4: `contention-bound.applies-to` (one deadline for all waits, non-blocking attempts, other failures not contention), the operation description, and the scenario `concurrent-accumulated-bound` with the field `other-request`. No schema, status code or problem code changed.
- Revision 4 changes from revision 3: the concurrency text of `x-aegis-idempotency` (bounded waiting instead of an immediate 409), the new members `contention-bound`, `ordering`, `interruption` and `atomicity`, the retention start (`completed_at`), the 409 problem `job-busy`, `Retry-After` on 409, and six new scenarios replacing `concurrent-repeat`. No schema changed; `cancelJob` gained one problem code.
- Revision 3 changes from revision 2: the evaluation order and `x-aegis-idempotency` (per-principal namespace, binding, storage of 202 only, atomic reservation, authorisation changes, ten scenarios), and `x-aegis-pagination` (live keyset semantics). No schema or status code of revision 2 changed.
- Revision 2 changes from revision 1: the 401 challenge, the CSRF policy, open response objects and enumerations with a separate closed filter enumeration, `is_terminal`, cursor expiry and the tie-breaker, the cancellation table with idempotency scope and the 422 response. Nothing was served in either revision, so no client is affected.
- `/livez` and `/readyz` keep their WP-002 paths and are not versioned API endpoints.
- If the PO prefers page-number pagination for small administrative lists, a separate `page`/`page_size` convention can coexist. This proposal keeps one convention for consistency.

## PO disposition — 2026-12-17 UTC

At `727f2586c9919d5ca9452ff90badab173881af546234bf3ba0e3e8975355d4e4`, approve the private `AEGIS-Session` 401 challenge and strict Django CSRF boundary at design level (F-023). The fixed cookie boundary remains subject to DEC-029 implementation review. Approve open response objects and enums, strict requests, explicit terminal-state signalling and the proposed cancellation transitions as design choices.

At `0d1f1cb9301e39426828c94e23e2bf513c861fa0d502c694d58e9544aafe65d1`, retain the prior authorization-before-replay and live keyset approvals. Approve bounded contention as the design direction on the strength of the real PostgreSQL reference tests. Keep the contract Proposed while F-027 establishes whether one aggregate deadline holds across multiple lock acquisitions. The current `lock_timeout` implementation is per acquisition.

Approve DRF 3.18.3 for the bounded backend candidate with Django 6.1.4 and CPython 3.14. Use drf-spectacular 0.30.0 for CI/development only. F-028 requires a runtime-only startup and meta check plus development-group parity and drift evidence. Product URL registration and shared schema remain gated. See [COORD-20261217-PO-003](../../project/AGENT_COORDINATION.md#coord-20261217-po-003--wp-003-retry-budget-and-api-dependency-separation).

At `8362ed67fb2c116d0c157005019faddd049938e2e60c7c8c4f4d4dfe36b8974c`, the PO accepts ADR-014 and locks the exact revision 5 digest above. F-027 is resolved at contract and PostgreSQL reference scope. F-028 is resolved at isolated foundation scope. The advisory key derivation in the reference needs a separate jobs implementation review under F-029. Under [COORD-20261217-PO-004](../../project/AGENT_COORDINATION.md#coord-20261217-po-004--wp-003-contract-lock-and-public-metadata-implementation), DEV may implement public version metadata in the backend candidate with a development or CI URL configuration. Product deployment, protected endpoints and shared jobs schema remain gated.

At `621d5cf64dea8b4702d2ae677668ff5fbce53f4a71baa76c8b91122020913ac8`, the backend candidate verifies runtime-only startup and metadata/schema parity under its development/CI route. The PO approves a best-effort 60/minute per-worker throttle there. Verify the supported proxy modes and multi-worker behavior before the product route is registered. Correct query error pointer escaping under F-030. The revision 5 contract and previous jobs and identity gates continue to apply. See [COORD-20261217-PO-005](../../project/AGENT_COORDINATION.md#coord-20261217-po-005--wp-003-metadata-error-pointer-correction-and-throttle-disposition).

At `60713ca93fece3f54d6d2e612e611b676d463071dc599827303f0e620f9177bd`, the PO accepts the bounded development/CI metadata slice and closes F-030. The revision 5 contract remains locked. [COORD-20261217-PO-006](../../project/AGENT_COORDINATION.md#coord-20261217-po-006--wp-003-metadata-slice-acceptance-and-pre-registration-verification) authorises disposable verification for the later route decision. Default registration and production packaging still depend on WP-002 and a reviewed throttle and proxy disposition.

At `dd294b205ea36f9718dd6c72b12b9652be5dc19d97169ac8381cb08cb602824b`, the PO reviews the disposable evidence and selects option C for the eventual public version-only metadata route. Integrated mode retains best-effort 60/minute per worker. In authenticated relay mode any public metadata limits are owned by the operator proxy. This decision does not change forwarding trust or cover protected API throttling. Default registration stays gated on WP-002 and its own review. [COORD-20261217-PO-007](../../project/AGENT_COORDINATION.md#coord-20261217-po-007--app-image-corrections-and-metadata-throttle-decision) assigns candidate image prerequisites. The revision 5 lock is unchanged.

At `be620f74ac424ab00254876f8cd7146561ccbec9cc00ddc1b37250ad6177f741`, the PO accepts the unregistered, reference-backed live-keyset pager and `Link` behavior. Protected-boundary acceptance awaits explicit header and media-type enforcement and sanitized diagnostics (F-033 and F-034). The locked contract, WP-004 identity and WP-005 policy boundaries, and later production jobs database verification remain in force. See [COORD-20261217-PO-010](../../project/AGENT_COORDINATION.md#coord-20261217-po-010--wp-003-pager-approval-and-protected-boundary-corrections).

At `547f6b38c1705a60d7eb42d375f2d899d45ab42e0dd428f0a9f3eff87842cf72`, the PO accepts the unregistered protected-boundary corrections F-033/F-034 for the isolated scope. The OpenAPI lock is unchanged. Verify request framing end to end through Caddy and Gunicorn before protected runtime registration. Default route, identity, policy and jobs gates remain in force. See [COORD-20261217-PO-011](../../project/AGENT_COORDINATION.md#coord-20261217-po-011--wp-003-boundary-acceptance-and-packaged-preview-assignment).

At `ff555e2ef8495c30f1d270c8fd986f6ba623b730d903dc30fed40c2ee9c4eabe`, PO approved absent-mode integrated throttling and explicit refusal of invalid mode for the preview and eventual option C registration. The contract lock and the WP-002 default route gate remain in force. See [COORD-20261218-PO-001](../../project/AGENT_COORDINATION.md#coord-20261218-po-001--wp-003-preview-review-and-browser-ci-isolation).
