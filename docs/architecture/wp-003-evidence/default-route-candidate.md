<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-003 default-route development candidate (COORD-20261219-PO-002)

Status: submitted for PO review as COORD-20261219-DEV-032. Branch-local development candidate on
`claude/project-thread-phgq1p`; nothing merged, signed for release, published or deployed outside
disposable local and CI hosts. Tested revision
`d584e91654bf03f8963d5c87d73cc248a73aea4d003ea9a71d230d19c7ccd189` (code head; later commits
add documentation and logs only). Contract unchanged: `1.0.0-proposal.5`, SHA-256
`9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba`. Baseline: the disposable
preview accepted in COORD-20261219-PO-001 at `a1ba543…` (`packaged-preview.md`).

## What changed: product versus fixture

| Part | Where | Product (default image / routes) | Before (accepted preview) |
|---|---|---|---|
| `GET /api/v1/meta` registered | `backend/src/aegis/urls.py` (`aegis.api.urls`) | yes, for every installation | only through the `apidev` test URL configuration |
| Shell routes (`aegis.web.shell`, strict CSP, fallback last) | `backend/src/aegis/urls.py`, when `AEGIS_FRONTEND_DIR` is set | yes: the image sets `AEGIS_FRONTEND_DIR=/app/frontend` | fixture settings with `AEGIS_PREVIEW_SHELL=1` |
| Option C limiter policy from `AEGIS_PROXY_MODE` | `backend/src/aegis/settings.py` (`meta_limit_policy(os.environ)`) | yes | fixture settings only |
| Installation's proxy mode passed to the app | `deploy/bundle/compose.yaml` `x-app-env`: `AEGIS_PROXY_MODE: ${AEGIS_PROXY_MODE:?…}` | yes (aegisctl writes and validates the value) | the app never saw the mode |
| Frontend build in the app image | `deploy/release/build-image.sh` (requires `AEGIS_FRONTEND_DIST`, stages without `.vite/`, records `frontend.sha256`), `deploy/image/Dockerfile` (`COPY --chown=root:root frontend/ /app/frontend/`) | yes | separate disposable candidate image (`build-preview-candidate.sh`, `candidate.Dockerfile`, both removed) |
| Protected operations (`session`, `jobs…`), schema, boundary and pager modules | unchanged | not registered (404 `not-found` problem) | same |
| Diagnostic `/__preview__/ident` | `deploy/tests/fixtures/api-preview/api_preview_urls.py` | no (section 37 overlay only; now placed first) | same |
| Fixture release routes `/items`, `/whoami` | `deploy/tests/fixtures/app/aegis_fixture/urls.py` | no (synthetic fixture releases); moved ahead of the product routes so the shell fallback cannot answer them | after the product routes |

Unchanged: Caddyfile and forwarding trust, aegisctl, the signed package format (`aegis-release/1`,
app-only), the official runtime pins, database roles, the contract and its digest.

Recorded deviation (ADR-004 DEV note): the frontend is built on the build host with the
hash-verified Node.js 26.15.0 tarball (as CI already did), not in a Node.js stage of the image
build. No Node.js, npm, sources, source maps or Vite manifest reach the image (section 38).

## Gated change list (minimal, for review)

1. `backend/src/aegis/urls.py`, `backend/src/aegis/settings.py`: register meta; shell when the
   bundle is configured; apply the limiter policy.
2. `deploy/image/Dockerfile`, `deploy/release/build-image.sh`: ship the bundle, set the directory.
3. `deploy/bundle/compose.yaml`: pass `AEGIS_PROXY_MODE` to the app (`x-app-env`).
4. Tests and tooling only: backend tests, `apidev/urls.py` (now re-exports `aegis.urls`),
   `apidev/runtime_smoke.py`, suite sections 10/20/25/37/38/65/90, fixtures, workflows
   (`postgres-major-comparison.yml` now builds the frontend; `deploy.yml` step renamed).

## Evidence matrix

Legend: **P** product test of the default image or routes at the tested revision; **F** accepted
fixture evidence still relied on (not re-proved by a product test); **—** not run / not
applicable, with reason.

| Item | Evidence | Kind | Result |
|---|---|---|---|
| CORE-012 public versioned API: only `getApiMeta` served by default | `test_routes.py::test_production_urls_register_health_and_meta_only`, `test_meta_is_served_by_the_production_urls`; `test_openapi_contract.py::test_only_the_public_meta_operation_is_served`; schema parity 5/5 (`schema_tests`, CI); 37 and 38 `statusW 200 /api/v1/meta` | P | pass |
| CORE-012 consistent errors; protected endpoints unavailable | `/api/v1/session`, `/api/v1/jobs`, `/api/v1/jobs/{id}/cancel`, schema, unknown → 404 `application/problem+json` (`test_product_wiring.py`, runtime smoke in the image, `shell-preview-check.py` 37 raw/HTTP cases, sections 37/38) | P | pass |
| CORE-012 pagination, filters, async job references, permission tests | pager and boundary accepted for the isolated scope (PO-009/PO-010); protected operations belong to WP-004/005/008/015 | F | not exposed; unchanged |
| ADM-018 translatable UI, light/dark/system, preference persistence, navigation | frontend unit tests 35/35 (CI); browser checks 43/43 per architecture against the default app through Caddy over HTTPS (section 38: overview, deep links, reload, appearance persistence, pre-paint, compact menu, CSP blocks other origins) | P | pass |
| Same-origin HTTPS, strict CSP, routing separation | `shell-preview-check.py` against the default app on the integrated port and through the relay operator proxy (0 failed both); fallback never answers `/api…`, `/assets…`, health, `__*`, dotted or traversal paths | P | pass |
| Metadata throttle policy (option C) | integrated default app: 150-request burst allows 120 (60/min × 2 workers); fixture rate 5/min allows 10/40 and 429 with `Retry-After`; relay installation, no overlay: app env `AEGIS_PROXY_MODE=relay`, 150/150 and 40/40 allowed (no app limiter), fixture rate does not re-enable it; forced `integrated` behind the relay: one shared bucket 10/40, 0/6; empty, `Relay`, unknown and `off` refuse start-up, value not logged | P | pass |
| Start-up refuses a missing or unsafe bundle | `test_product_wiring.py::test_system_checks_load_the_bundle_before_serving`, `test_missing_frontend_dir_refuses_start`; section 38 `manage.py check` with `/app/missing` fails, default passes | P | pass |
| Backend inventory and notices | `/app/THIRD-PARTY-NOTICES.txt` equals the reviewed file and matches installed licences (10-build); runtime-only smoke in the image (37) | P | pass |
| Frontend inventory and notices | `/app/frontend/third-party-inventory.json` and `THIRD-PARTY-NOTICES.txt` in the image: 5 packages, all MIT, each named with its version in the notices (38); `deploy/INVENTORY.md` row | P | pass |
| Frontend in the SBOM | Syft lists no JavaScript component for `/app/frontend` (section 90, informational: the bundle has no package manifest) | P | open item, see limits |
| Exact image scope | `/app/frontend` = build output without `.vite/` (paths, 0644, root:root, SHA-256); `/app` holds only code, entry point, notices, frontend; app user cannot write it; no Node.js/npm/sources/maps (38) | P | pass |
| Dual-architecture install | sections 15/20 install of the signed product release on amd64 and arm64; `shell_and_meta` after install | P | pass |
| Upgrade | section 25 product → f1 → f2 (fixture releases built on this app image): `shell_and_meta` after the upgrades; 40–60 regressions | P | pass |
| Recovery | section 65 verified restore into a new database and cutover: `shell_and_meta` after recovery; 66 cross-image restore; 68/69 | P | pass |
| Clean host, official runtime pins pulled by Compose | section 95 (all images removed, reinstall) | P | pass |
| Both proxy modes | 37 (identity evidence, overlay pins `integrated`), 38 (default app, both modes), 70-relay-mode | P | pass |
| Health | `livez`/`readyz` through Caddy (37, 38), `test_health_endpoints_are_preserved` | P | pass |
| Manifest/signature verification | section 15 (untrusted signer, edited manifest, altered image/bundle, wrong namespace refused) | P | pass |
| PostgreSQL 19 comparison (00–35) | `postgres-major-comparison` both architectures, frontend built in the job | P | pass |
| Scans: app image | 0 fixable Critical/High, 0 without in-scope disposition, both architectures (90) | P | pass |
| Scans: official PostgreSQL and Caddy pins (F-018) | `image-db.grype`, `image-proxy.grype` gates fail, unchanged; WP-075, gates v1.0 only (DEC-059, PO-003) | P | **red, reported** |
| SEC-009 dispositions for the new app digests | Perl, SQLite CLI and SQLite FTS5 dispositions apply by package version/artifact and the gate passes; PO approval in PO-001 names the `a1ba543` digests only | — | needs PO recheck for the digests below |
| DoD-027 unit/static | pytest 599 passed, 1 skipped (`AEGIS_TEST_PG_DSN` unset locally; CI job runs it: 36 passed); ruff, format, mypy; frontend lint/typecheck/tests/build; shellcheck (no new warnings) | P | pass |
| DoD-018 deployment hardening | `inspect_containers` (37, 38), read-only root, UID 10001, cap_drop ALL, no published app port | P | pass |
| DoD-032 regression | full suite both architectures: every section except the two F-018 gates | P | pass |

## Exact artifacts

| Architecture | App image (local image ID = OCI index digest) | Deploy job |
|---|---|---|
| amd64 | `sha256:baf39a9f17521bf96bd31ff6961f80fd661666a899b52af751928e08d6c8c007` | 155877725446 |
| arm64 | `sha256:7bc5d138d1ae01dfe39c97534b8765eeeddfa21110d7ec0a0946b3a553e42e33` | 155877725115 |

Runs at `d584e91…`: ci [50518309658](https://github.com/Patgart/AEGIS/actions/runs/50518309658)
(green), postgres-major-comparison [50518309612](https://github.com/Patgart/AEGIS/actions/runs/50518309612)
(green), deploy [50518309624](https://github.com/Patgart/AEGIS/actions/runs/50518309624)
(failed only on the F-018 gates). Extracted logs: `logs/run-d584e91-amd64/`, `logs/run-d584e91-arm64/`.

| Section | amd64 | arm64 |
|---|---|---|
| 00-environment | 12 ok / 0 | 12 ok / 0 |
| 10-build | 15 ok / 0 | 15 ok / 0 |
| 15-release-verification | 94 ok / 0 | 94 ok / 0 |
| 20-install | 18 ok / 0 | 18 ok / 0 |
| 25-upgrade | 20 ok / 0 | 20 ok / 0 |
| 30-database-principals | 16 ok / 0 | 16 ok / 0 |
| 35-containers-and-network | 17 ok / 0 | 17 ok / 0 |
| 37-api-preview | 67 ok / 0 | 67 ok / 0 |
| 38-packaged-preview | 100 ok / 0 | 100 ok / 0 |
| 40-serialization-and-interruption | 33 ok / 0 | 33 ok / 0 |
| 45-capture-refusal | 7 ok / 0 | 7 ok / 0 |
| 50-atomic-failure | 23 ok / 0 | 23 ok / 0 |
| 55-partial-and-resume | 24 ok / 0 | 24 ok / 0 |
| 60-evidence-binding | 11 ok / 0 | 11 ok / 0 |
| 65-non-atomic-failure-and-recovery | 56 ok / 0 | 56 ok / 0 |
| 66-cross-image-restore | 18 ok / 0 | 18 ok / 0 |
| 68-database-pin-finalization | 22 ok / 0 | 22 ok / 0 |
| 69-resolve-preflight | 27 ok / 0 | 27 ok / 0 |
| 70-relay-mode | 18 ok / 0 | 18 ok / 0 |
| 75-internal-ca | 5 ok / 0 | 5 ok / 0 |
| 80-acme-local-ca | 18 ok / 0 | 18 ok / 0 |
| 85-ipv6 | 16 ok / 0 | 16 ok / 0 |
| 90-sbom-and-scan | 45 ok / 2 | 45 ok / 2 |
| 95-clean-host-official-images | 40 ok / 0 | 40 ok / 0 |
| 99-teardown | 3 ok / 0 | 3 ok / 0 |
| total | 725 ok / 2 (F-018 gates) | 725 ok / 2 (F-018 gates) |

## Commands

```sh
# backend (uv 0.13.15)
cd backend && uv run pytest -q && uv run ruff check && uv run ruff format --check && uv run mypy
UV_PROJECT_ENVIRONMENT=/tmp/rt uv sync --locked --no-dev && \
  uv run --locked --no-dev --no-sync python -m apidev.runtime_smoke
# frontend (Node.js 26.15.0)
cd frontend && npm ci && npm run build
# deployment suite on a disposable Docker host (root)
AEGIS_TEST_DISPOSABLE=1 AEGIS_TEST_FRONTEND_DIST=$PWD/frontend/dist \
  AEGIS_TEST_BROWSER_ROOT=/opt/aegis-test-browser AEGIS_TEST_BROWSER_USER=aegis-browser \
  bash deploy/tests/run-deployment-tests.sh <new-work-dir> <new-log-dir>
```

Local run (working tree = `5c8adc6`, binary psycopg variant, sections 00–38, `logs/local-5c8adc6/`):
38 100/0, 37 67/0, 25 20/0; 20-install 16/2, both from one TLS handshake reset (curl 35) right
after Caddy started, a known local race; CI shows 20-install 18/0 on both architectures. The
binary variant cannot run the in-image runtime smoke (closure differs), which is how the 37
mismatch at `5c8adc6` reached CI; fixed in `d584e91`.

## Limits and open items

- **F-018 (WP-075):** the official PostgreSQL and Caddy pins still fail their scan gates; no
  bypass, repin or disposition was added. Recheck 23 December 05:17 UTC.
- **SEC-009:** the app image digests changed (frontend added). The existing dispositions match by
  package and version and the gate passes, but the PO approvals are digest-scoped.
- **Frontend in the SBOM:** the image SBOM does not list the five bundled npm packages; they are in
  the shipped inventory and notices. Options for PO direction: accept the shipped inventory as the
  record, or add a CycloneDX fragment generated from `frontend/package-lock.json` to the release
  SBOM.
- **ADR-004 deviation:** host-side frontend build instead of a Node.js build stage (above).
- Protected APIs, identity, roles and jobs remain with their owning work packages.
