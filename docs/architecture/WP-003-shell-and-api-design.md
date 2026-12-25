<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-003 — Isolated application shell and API v1 contract proposal

| Field | Value |
|---|---|
| Work package | WP-003 (CORE-012, ADM-018), isolated development under DEC-058 / COORD-20261216-PO-005 |
| Status | **Accepted independently by the PO at the tested revision `8b031cd1fe37…`** ([COORD-20261224-PO-005](../../project/AGENT_COORDINATION.md#coord-20261224-po-005--foundation-acceptance-and-job-review), DEC-067). Since this design was first submitted ("nothing is integrated"), the shell and public metadata were integrated into the app image and the deployment bundle as a development candidate (packaged preview, COORD-20261217-PO-011 and COORD-20261219-PO-002; deployment sections 37 and 38). Identity stays WP-004, job operations WP-008/015, contract revision 6 is a draft. Nothing is released, merged to the default branch or published. |
| Implementation revision | Shell: `1f08becb083c10512637a8c7cb9cdd669b7a4905bb4904a0bcd539dc8a1ab2b7` (DEV-018). Contract revision 2: see DEV-019. |
| ADRs | [ADR-004](../adr/ADR-004-frontend-react-typescript-vite.md) (frontend, Accepted by the PO for design and isolated shell scope), [ADR-014](../adr/ADR-014-versioned-rest-api-contract.md) (API contract and same-origin boundary, Proposed) |

## 1. What exists

| Part | Location | State |
|---|---|---|
| Application shell | `frontend/` | React/TypeScript/Vite static build. Navigation, English translation resources, light/dark/system appearance stored in the browser, synthetic fixture. No network requests. |
| API v1 contract | `backend/contracts/openapi/aegis-api-v1.yaml` | OpenAPI 3.1.1 proposal: meta, session, jobs (list, get, cancel), shared problem, pagination and job-reference components. **Not served.** |
| Contract checks | `backend/tests/test_openapi_contract.py`, `backend/tests/contract_rules.py` | Validates the document, the conventions, the security allow list and the examples. Mutation tests show that each rule catches its defect. |
| CI | `.github/workflows/ci.yml` job `frontend checks`; backend job runs the contract tests | Green at the implementation revision. |

## 2. Boundaries kept

- No API endpoint, URL, setting, migration, shared schema or authentication behaviour changed. A test asserts that the proposed `/api/v1/...` paths do not resolve.
- The frontend is not in the application image or the release package. The WP-002 artifacts (app-only signed package, official Compose pins, scan gate) are untouched. Integration waits for WP-002 acceptance.
- Synthetic data only: the fixture uses RFC 2606 example names. Every page carries a "Development build. All data shown is synthetic." note.
- The sections Domains, Findings and DMARC reports are visible in the navigation with a "Planned" badge. Their pages state that the area is not available in this build. They do not pretend to work. Each section records the backlog package that delivers it (`src/navigation/routes.ts`).

## 3. Test cases

### 3.1 Shell unit tests (Vitest, `npm test`): 35 cases

| Area | Cases |
|---|---|
| Navigation | One link per section, in order, with `aria-current`. In-place navigation updates the address, `<h1>`, document title and focus. Browser back works. Ctrl- or Cmd-click is left to the browser. Planned sections say so. Unknown paths show not found. A trailing slash is the same page. The compact menu toggles `aria-expanded`. There is a skip link. The synthetic-data note is shown. |
| Appearance | Defaults to system. Unknown stored values are ignored. `system` clears the key. Refused storage is reported. The theme resolves for all combinations. The choice persists across remounts. System mode follows the OS; explicit modes ignore it. A change in another tab is picked up. A storage failure shows a warning. |
| Pre-paint script | Same key and values as the app (parity test). Five stored/OS combinations give the right `data-theme` and `color-scheme`. |
| Translation | No empty strings. Every key used in code exists, including template and plural keys. Every appearance option has a label. A **pseudo-locale render of every route plus the not-found page leaves no untranslated text**: everything visible comes from the resources except values marked `translate="no"`. `<html lang/dir>` follows the language. |

### 3.2 Build checks (`npm run build`)

- No inline script or style.
- No source maps.
- No absolute URLs, apart from XML namespace names and React's error-decoder text.
- Every bundled package has a licence text and an allow-listed licence.

The build also emits `third-party-inventory.json` and `THIRD-PARTY-NOTICES.txt`. At the implementation revision, five MIT packages are bundled: i18next, react, react-dom, react-i18next and scheduler.

### 3.3 Real-browser smoke check (local evidence, Chromium via Playwright 1.63.0)

`docs/architecture/wp-003-evidence/browser-smoke.mjs` serves `dist/` with a strict CSP (`default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'none'; ...`). It ran 13 of 13 PASS. The checks:

- The page renders.
- The OS theme is followed, also live when the OS changes.
- In-place navigation and the document title work.
- The dark choice applies and survives a deep link plus reload.
- With the app bundle blocked, the pre-paint script alone applies the stored theme.
- Back navigation works.
- The compact layout hides the navigation until the menu is opened.
- No CSP violations or script errors.
- No request to another origin.

Screenshots: `shell-light.png`, `settings-dark.png`, `compact-menu-dark.png`.

### 3.4 Contract tests (pytest, backend job): 18 contract cases, 57 backend tests in total

| Test | What it proves |
|---|---|
| `test_contract_is_valid_openapi_3_1` | openapi-spec-validator 0.9.0 reports no errors |
| `test_contract_is_marked_as_proposal` | `x-aegis-contract-status: proposed` and the AGPL licence identifier |
| `test_contract_follows_all_conventions` | Structure, security, responses, pagination and example rules all hold (below) |
| `test_only_the_meta_operation_is_public` | Unauthenticated allow list = `getApiMeta` |
| `test_no_api_endpoint_is_served_before_the_contract_is_locked` | `/api/v1/meta`, `/session` and `/jobs` do not resolve in Django |
| `test_rules_catch_contract_defects` (12 mutations) | Each of these is detected: an extra public operation, a missing 401, a missing CSRF header, an error not in problem format, a collection without a cursor, an unversioned path, an absolute server, an unreviewed auth scheme, a 202 without a job reference, an invalid example, a cacheable protected response, and a protected operation without a permission |

Rules (`contract_rules.py`):

- Paths are `/api/v1/` in snake_case.
- `operationId`s are unique camelCase; every operation has tags and a summary.
- There is a single relative server `/`, and the only security scheme is the `__Host-aegis_session` cookie.
- Unauthenticated operations are safe methods only.
- Protected operations document 401 and 403 and name `x-aegis-permission`.
- Unsafe methods require `X-CSRFToken`.
- A protected 200 sends `Cache-Control: no-store`.
- Every operation has a `default` and a 429 response, plus 400 when it takes query parameters.
- Every response has `X-Request-ID`.
- All errors are `application/problem+json` with the Problem schema.
- A 202 returns `JobAccepted`.
- Collections have `limit`, `cursor`, the `{data, page}` envelope and a `Link` header.
- Every example validates against its schema (with format checks). A problem example's `type` ends in its `code`, and its `status` equals the HTTP status.

**Not yet testable:** runtime permission tests (401/403/404/CSRF/origin per operation). They require served endpoints, which wait for the locked contract. See the ADR-014 implementation plan.

## 4. New dependencies (DEC-056)

- **Frontend:** see the ADR-004 version table. Everything is on the latest stable release, except TypeScript 6.0.3 instead of 7.0.2. The reason is the typescript-eslint peer range; the review trigger is recorded.
- **Backend dev group only:**

  | Package | Version | Licence |
  |---|---|---|
  | openapi-spec-validator | 0.9.0 | Apache-2.0 |
  | openapi-schema-validator | 0.9.0 | BSD-3-Clause |
  | pyyaml | 6.0.5 | MIT |
  | types-pyyaml | 6.0.12.20261216 | Apache-2.0 |

  All are the latest. They add these dev transitives: jsonschema-path, pathable, lazy-object-proxy, pydantic, pydantic-core, pydantic-settings, python-dotenv, annotated-types and typing-inspection (MIT, BSD or Apache-2.0). Nothing changes in the runtime lock or the application image.
- **Audits:** `pip-audit` over all groups found no known vulnerabilities. `npm audit` found 0. `npm audit signatures` reports 219 packages with verified registry signatures and 98 with attestations (CI).

## 5. Reproduce

```sh
# Frontend (Node 26.15.0, npm 11.21.3; official tarball, SHA-256 from SHASUMS256.txt)
cd frontend
npm ci
npm audit signatures && npm audit
npm run check          # lint, typecheck, unit tests, build + post-build checks
# Optional real-browser evidence (needs a local Playwright with Chromium):
node ../docs/architecture/wp-003-evidence/browser-smoke.mjs dist /tmp/shots

# Contract (uv 0.13.15, Python 3.14)
cd backend
uv sync --locked
uv run pytest tests/test_openapi_contract.py
```

## 6. Open items for the PO

1. ADR-004: accept the stack, the minimal dependency set (no router, no CSS framework) and per-browser appearance storage.
2. ADR-014: lock or amend the contract conventions and the same-origin boundary. Four specific questions are listed in the ADR.
3. Whether a real-browser test job (Playwright) should join CI. It would add a further dev dependency.
4. Integration into the application image and same-origin serving, after WP-002 acceptance.

## 7. Contract revision 2 (COORD-20261216-PO-006)

F-023 and F-024 are answered in [ADR-014](../adr/ADR-014-versioned-rest-api-contract.md) and in the contract. Their sections are "Same-origin authentication boundary", "Compatibility policy", "Cancellation and retries", "Reconciliation with DEC-029" and "Stack compatibility check".

New contract checks:

- 11 more mutation tests, 23 in total. They cover:
  - a 401 without a challenge;
  - Fetch Metadata instead of Origin;
  - a missing CSRF policy;
  - a missing `csrf-failed` problem;
  - a closed response object;
  - a closed response enumeration;
  - an open request filter;
  - a missing tie-breaker;
  - undocumented cursor expiry;
  - an idempotency key without 422;
  - an idempotency key without the replay header.
- An old-client decoding test.
- A test that unknown states stay pollable.
- A test that request filters are strict.
- A cancellation replay identity test.
- A test of the challenge and the CSRF policy.
- The contract digest test.

The disposable DRF probe (`wp-003-evidence/drf-probe/`) runs in the CI backend job.

Reproduce:

```sh
cd backend && uv run pytest tests/test_openapi_contract.py
cd docs/architecture/wp-003-evidence/drf-probe && uv sync --locked && uv run --locked pytest -v
```

## 8. Contract revision 3 (COORD-20261217-PO-001)

F-025 and F-026 are answered in the contract and in [ADR-014](../adr/ADR-014-versioned-rest-api-contract.md), in the sections "Cancellation and retries", "Live keyset pagination" and "Implementation plan: proposed follow-on slice". The new lock candidate is `1.0.0-proposal.3`, SHA-256 `5092e51ad71b6da22960f907aa6d2db21dc4b0246f7ff38ca192b1de25bcf489`.

New checks:

- **Contract rules.** The evaluation order puts authorisation before any idempotency lookup. Keys have a per-principal namespace and are bound to the operation and the target. Only a 202 is stored. Denied responses never carry `Idempotent-Replayed`. The ten required replay scenarios are present, consistent and use documented codes. Collections declare live keyset paging and its four statements. Nine new mutation tests (32 in total) show each rule catches its defect.
- **Executable reference models** (`backend/tests/reference_models.py`, test-only) and 29 fixtures (`backend/tests/test_reference_semantics.py`).
  - Every contract replay scenario is run against the cancel model.
  - Further cancel tests: no key leak to denied callers, release of non-202 outcomes, replay after the job moves on, and expiry.
  - Paging tests: ties in all four sorts, `previous_cursor`, a moved sort key (only that item is repeated or skipped), filter membership, new items, lost visibility, a deleted position item, and cursor binding, expiry and alteration.

Reproduce: `cd backend && uv run pytest tests/test_openapi_contract.py tests/test_reference_semantics.py`.

## 9. Contract revision 4 and isolated API foundation (COORD-20261217-PO-002)

**F-027.** Revision 3 promised an immediate 409 for a second request with an open key, which PostgreSQL cannot provide: an uncommitted unique entry makes a conflicting insert wait. Revision 4 specifies bounded waiting (2 s in total, `lock_timeout`), the answer after the open request ends (replay or 422 after commit, first use after rollback), retryable 409 `idempotency-key-in-use` or `job-busy` with `Retry-After: 1` past the bound, the first committed use binding the key, rollback on any interruption, and retention from `completed_at`. Details and the case table are in [ADR-014, "Contention and rollback (F-027)"](../adr/ADR-014-versioned-rest-api-contract.md#contention-and-rollback-f-027). The lock candidate is `1.0.0-proposal.4`, SHA-256 `baa6f11a22504ad96811be65895417ed26d0e478c5e3089010416635ea65ed5c`.

New checks:

- **Contract rules:** no non-waiting claim; `contention-bound`, `ordering`, `interruption`, `atomicity` and the retention start are stated; 409 carries `Retry-After` and offers `job-busy`; each concurrent scenario states how the first request ends and retryable scenarios state `Retry-After`. Eight new mutation tests (40 in total).
- **Reference model:** open requests are invisible until they commit; a waiting request is resolved by the scenario's `first-request`. Six new fixtures (rollback, one transition per key, rebinding after rollback, denied callers never wait).
- **PostgreSQL:** `backend/tests/pg_reference.py` (the transaction in SQL) and `backend/tests/test_pg_contention.py` (29 tests, every contract scenario plus rollback, retry, isolation, retention and denial equivalence). CI job `backend-postgres` on the official PostgreSQL 18.7 baseline image: [evidence](wp-003-evidence/pg-contention-ci.md).

**Isolated API foundation.** `backend/api_foundation/` (own uv project and lock, test URL configuration only): problem responses, request IDs, strict query parsing, version-only `getApiMeta`, and a parity test of the generated schema against the contract. The product lock, settings and URLs are unchanged. Adoption proposal: [api-foundation-adoption.md](wp-003-evidence/api-foundation-adoption.md).

Reproduce:

```sh
cd backend && uv run pytest tests/test_openapi_contract.py tests/test_reference_semantics.py
AEGIS_TEST_PG_DSN="host=127.0.0.1 port=5432 user=postgres dbname=postgres" uv run pytest tests/test_pg_contention.py
```

The foundation was moved into the backend in section 10 and its directory removed.

## 10. Contract lock and public metadata slice (COORD-20261217-PO-004)

The PO locked contract revision 5 (`9040bd78f1bb…`). The foundation code moved into `backend/src/aegis/api/` on the production settings and middleware; DRF 3.18.3 is in the backend runtime lock and drf-spectacular 0.30.0 in its development group. `getApiMeta` is served only by the development/CI URL configuration `apidev.urls`; `aegis.urls` is unchanged. Details in [ADR-014, "Public metadata slice"](../adr/ADR-014-versioned-rest-api-contract.md#public-metadata-slice-coord-20261217-po-004); evidence in [api-meta-slice.md](wp-003-evidence/api-meta-slice.md).

F-029 (advisory key lock identity) gates the jobs implementation, not this slice. The PostgreSQL reference keeps its 32-bit `hashtext` mapping as a reference only.
