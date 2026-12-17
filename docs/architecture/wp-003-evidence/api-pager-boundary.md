<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Keyset pager and protected-boundary verification (COORD-20261217-PO-009)

Status: pager accepted at `be620f7` (COORD-20261217-PO-010); boundary corrections F-033 and F-034 submitted for PO review (see the last section). Nothing in this slice is registered: the default URL
configuration (`aegis.urls`) still serves only `/livez` and `/readyz`, and the development
configuration (`apidev.urls`) still serves only `getApiMeta`. The locked contract is
unchanged (`1.0.0-proposal.5`, SHA-256 `9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba`)
and the schema parity test is unchanged.

## What is shipped and what is a fixture

| Part | Where | Shipped in the image | Registered |
|---|---|---|---|
| Signed live-keyset pager, cursor codec, `Link` header | `backend/src/aegis/api/pagination.py` | yes | no |
| Boundary components: session authentication step with the 401 challenge, CSRF + Origin/Referer + Fetch Metadata check, `no-store` base view | `backend/src/aegis/api/boundary.py` | yes | no |
| Synthetic sessions, principals, permissions and jobs; `getCurrentSession`, `listJobs`, `getJob`, `cancelJob` shaped views under `/__test__/boundary/` | `backend/tests/api/boundary_fixtures.py`, `backend/tests/api/urls.py` | no (tests only) | test URL configuration only |
| Tests | `backend/tests/api/test_pagination.py`, `backend/tests/api/test_boundary.py` | no | — |

The fixtures are disposable stand-ins. They do **not** show production readiness of:
session issuance, rotation, expiry and revocation (WP-004, DEC-029); the permission model,
roles and scopes behind `x-aegis-permission` and the 404 rule (WP-005); the jobs data model,
runtime, idempotency and contention (WP-008/015, pinned by the reference model and the
PostgreSQL tests). The synthetic session cookie values exist only in the test module.

## Pager design

- Order: sort value, then `id` in the same direction. Supported sort values: aware
  `datetime` (encoded as integer microseconds since the epoch, exact round trip), `int`,
  `str`.
- Cursor: `base64url(MAC ‖ body)`, no padding, `[A-Za-z0-9_-]`, at most 512 characters
  (longer cursors are refused when signing). MAC: HMAC-SHA-256 with Django's
  `salted_hmac` under `SECRET_KEY` and the salt `aegis.api.pagination.cursor.v1`;
  `SECRET_KEY_FALLBACKS` are accepted when opening, so a key rotation does not break paging.
  Body: version, position (sort value, id), direction, issue time, and a 16-byte keyed
  digest of the binding (operation, principal, sort, canonical filters; separate salt). The
  cursor does not contain the principal or the filter values.
- Opening order: integrity and format → binding → age. All of the first two are 400
  `invalid-cursor`; older than 24 hours is 400 `cursor-expired`; an issue time more than
  5 minutes in the future is `invalid-cursor`. Both point at `#/query/cursor` with the
  contract's detail "Request the first page again.". A value outside the parameter's
  pattern or length is still rejected first by the strict query parser as
  `validation-error` (unchanged, `test_query.py`).
- Paging: a page reads `limit + 1` items strictly beyond the position from the current data
  (`KeysetSource.window`), already restricted to the caller's current visibility and
  filters. One probe on the other side decides the opposite cursor, so a page whose
  predecessors were deleted or hidden has no `previous_cursor` (and the mirror case for
  pages read backwards). The first page has no `previous_cursor`.
- `Link`: RFC 8288, relative targets, `rel="next"` and `rel="prev"` only when the page has
  that cursor; other query parameters keep their order and values, `cursor` is replaced.
- `SequenceSource` implements the window over an in-memory list (tests). The database
  source belongs to the jobs data model; the equivalent query is
  `WHERE (sort, id) > (%s, %s) ORDER BY sort, id LIMIT n` (or `<` and descending).

## Boundary components

- `SessionBoundaryAuthentication`: no valid session → DRF `NotAuthenticated` → 401
  `unauthenticated` with `WWW-Authenticate: AEGIS-Session realm="aegis"`. With a session, an
  unsafe method must pass `enforce_unsafe_request` inside the authentication step, so CSRF
  runs before permissions. `resolve_session` is abstract (WP-004).
- `enforce_unsafe_request`: Django 6.1.4 `CsrfViewMiddleware` checks (Origin; without
  Origin, the HTTPS Referer; then the `X-CSRFToken` header against the CSRF cookie), then
  Fetch Metadata: `Sec-Fetch-Site` present and not `same-origin` is refused. Any failure is
  403 `csrf-failed` with the contract detail "Reload the page and try again."; the reason
  is logged with the request ID and never returned.
- `ProtectedAPIView`: `Cache-Control: no-store` on every response, errors included.
- Plain HTTP requests are redirected (301) by `SECURE_SSL_REDIRECT` before any view runs.

Django's test client disables CSRF checks by default; the boundary tests create clients
with `enforce_csrf_checks=True`. Without it, 18 tests (17 CSRF cases and the CSRF-before-
permission test) failed during development, which confirms that the tests exercise Django's checks and not a bypass.

## Test coverage

`tests/api/test_pagination.py` (oracle: `tests/reference_models.py`):

- Walks forward and back in all four sorts, limits 1, 2, 3, 4, 5, 13 and 200, with and
  without a status filter, against the reference pager: same pages, same cursor presence,
  every item exactly once in the total order, and the backward walk equals the forward
  walk reversed.
- Nine changes between requests in all four sorts, with and without a filter, against the
  reference: sort key moved ahead or behind, position deleted, a later item hidden, the
  position item hidden, an item leaving or entering the filter, new items before and after
  the position, the whole first page deleted. Plus: a previous page after everything later
  left, and lost visibility never returned again.
- Cursor: shape and length; no principal, filter or sort text inside; bound to principal,
  sort, filters (as sets) and operation, but not to `limit`; 24 h expiry boundary; binding
  checked before expiry; secret-key rotation with and without the fallback; the default
  codec uses `SECRET_KEY`; 18 malformed, truncated, bit-flipped, foreign-key, wrong-version
  and wrong-field cursors are `invalid-cursor`; datetime positions round-trip to the
  microsecond; naive datetimes and overlong cursors are refused when signing.
- `Link` header text, absence and parameter preservation.

Two mutations of the pager (dropping either opposite-side probe) were each detected by
these tests (12 failures) during development.

`tests/api/test_boundary.py` (fixture views, production settings, CSRF enforced):

- 401 with the challenge, problem body and `no-store` for no cookie, an unknown and an empty
  session cookie, on all four fixture operations, even with a foreign Origin and
  `Sec-Fetch-Site: cross-site`.
- 20 Origin/Referer/Fetch Metadata cases for an otherwise valid unsafe request: same-origin
  Origin passes, Origin wins over a foreign Referer, foreign/http/subdomain/port/`null`
  Origins fail, a good Referer does not rescue a foreign Origin, without Origin only a
  same-origin HTTPS Referer passes (none, http, foreign, subdomain and malformed fail),
  `Sec-Fetch-Site` `same-site`, `cross-site` and `none` fail, `same-origin` never replaces
  the Origin or Referer check. Failures leave the job unchanged.
- Token: missing header, wrong token, missing CSRF cookie and another client's token fail.
- Plain HTTP unsafe request: 301 to HTTPS, job unchanged. Safe methods need no token and
  send no CORS headers.
- Order: CSRF before permission (a forged request by a principal without `jobs.cancel` gets
  `csrf-failed`), permission before visibility (403 for a visible and a missing job), 403
  without a challenge.
- Scope-safe 404: an out-of-scope job and a missing job give identical status, headers and
  body apart from the request ID, for `getJob` and `cancelJob`; the hidden job is unchanged.
- Paging through the fixture `listJobs`: following `Link` across ties in all four sorts with
  a filter, `rel` values matching the cursors, the previous link returning the first page,
  current visibility applied, and the cursor problems (other principal, sort, status, kind;
  expired; altered) with `#/query/cursor`.
- Default settings: `/api/v1/session`, `/api/v1/jobs`, `/api/v1/jobs/{id}`, its `cancel` and
  the fixture paths are 404 under `aegis.urls` and `apidev.urls` with a fixture session
  cookie and CSRF headers. A fresh interpreter with `aegis.settings` or `apidev.settings`
  serves meta (404 or 200) and the protected paths (404) without loading
  `aegis.api.boundary` or `aegis.api.pagination`, and `REST_FRAMEWORK` names neither.

The runtime-only smoke check (`apidev.runtime_smoke`, also run inside the built image by
deployment-suite section 37) adds: the two modules are not loaded by the settings or URLs
and import with the runtime closure alone.

## Commands

From `backend/` with uv 0.13.15:

```
uv run ruff check && uv run ruff format --check && uv run mypy
uv run pytest -v
uv run pytest -v schema_tests --ds=apidev.schema_settings
UV_PROJECT_ENVIRONMENT=/tmp/rt uv sync --locked --no-dev
UV_PROJECT_ENVIRONMENT=/tmp/rt uv run --locked --no-dev --no-sync python -m apidev.runtime_smoke
sha256sum contracts/openapi/aegis-api-v1.yaml
```

Local results and the CI runs for the tested revision are in the DEV-027 handoff entry in
`project/AGENT_COORDINATION.md`.

## Corrections F-033 and F-034 (COORD-20261217-PO-010)

**F-033, token source.** Django's `CsrfViewMiddleware` takes a `csrfmiddlewaretoken` POST
form field before the header. `enforce_unsafe_request` now refuses a request without a
non-empty `X-CSRFToken` header, and runs Django's checks on a shallow copy of the request
whose form data is empty, so the header is the only token Django can compare. The original
request and its body are not read (asserted: `_post` never set on it, the JSON body still
parses afterwards).

**F-033, body media type.** DRF picks a parser only when `request.data` is read, so a
parser whitelist does not reject bodies of handlers that ignore them. `enforce_json_body`
runs in the authentication step after CSRF and before permissions: an unsafe request whose
body is not empty (`Content-Length` other than 0, or any `Transfer-Encoding`) and whose
media type is not exactly `application/json` (parameters such as `charset` allowed, case
ignored) is 415 `unsupported-media-type`. Empty bodies pass whatever their declared type.
The contract covers 415 through each operation's `default` problem response; the contract
file is unchanged.

Order for unsafe protected requests: authentication (401), CSRF (403 `csrf-failed`), body
media type (415), permission (403 `permission-denied`), visibility (404).

**F-034, log content.** A rejection logs exactly
`csrf-failed reason=<code> request_id=<id>` on `aegis.api.boundary`, with `<code>` from a
fixed set (`origin-mismatch`, `referer-missing`, `referer-malformed`, `referer-insecure`,
`referer-mismatch`, `cookie-missing`, `cookie-invalid`, `token-missing`, `token-invalid`,
`token-header-missing`, `fetch-site-not-same-origin`, `other`). Django's reason text and
header values are never logged; Django's own CSRF log line is not emitted because the
boundary's subclass returns the reason instead of rejecting. The 403 body is unchanged.

**Regression tests** (`backend/tests/api/test_boundary.py`, 29 new; all CSRF-enforced):

- A valid `csrfmiddlewaretoken` in a urlencoded and in a multipart body with no header, a
  wrong header or a malformed header: 403 `csrf-failed`, job unchanged.
- Eight non-empty bodies (urlencoded, multipart, `text/plain` twice, `application/xml`,
  `application/jsonx`, `application/merge-patch+json`, no content type) and an announced
  chunked body, on the cancel fixture whose handler never reads the body: 415, `no-store`,
  job unchanged.
- Accepted with a valid header: JSON bodies (also with `charset` and upper case) and empty
  bodies with JSON, `text/plain`, urlencoded or no content type.
- Order: no session with a form body is 401; a forged Origin with a form body is
  `csrf-failed`; a principal without `jobs.cancel` gets 415 for a form body and
  `permission-denied` for a JSON body.
- Seven rejections carrying the synthetic marker `synthetic-marker-7f3c9e` in Origin,
  Referer, `Sec-Fetch-Site` or the token: the marker is in neither the log nor the
  response, and the single log record is exactly the code and the response's
  `X-Request-ID`.
- Every Django 6.1.4 CSRF reason constant maps to its code; unknown text maps to `other`.

Against the boundary module of `be620f7`, 22 of these tests fail (all F-033 and F-034
cases); with the correction all 98 boundary tests pass. The test helper now sends unsafe
requests with an exact body (empty by default), because Django's `Client.post` sends an
empty multipart form, which the corrected boundary rightly refuses.
