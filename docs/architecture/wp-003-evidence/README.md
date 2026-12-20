<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-003 evidence

| File | What it is |
|---|---|
| `browser-smoke.mjs` | Local real-browser check of `frontend/dist` under a strict CSP (Chromium via Playwright, not a project dependency). |
| `shell-light.png` | Overview, system appearance with a light OS, 1200×760 at 2× |
| `settings-dark.png` | Settings after choosing Dark |
| `compact-menu-dark.png` | 390 px wide layout with the menu opened, dark |
| `drf-probe/` | Disposable DRF/drf-spectacular compatibility probe (own lock, run in CI) |
| `pg-contention-ci.md` | F-027 PostgreSQL contention evidence (CI job `backend-postgres`) |
| `api-preregistration.md`, `logs/run-5da001a-*/` | PO-006 pre-registration evidence: `getApiMeta` behind Caddy in both proxy modes, two workers, packaged runtime (suite section 37) |
| `api-pager-boundary.md`, `logs/run-be620f7-*/`, `logs/run-547f6b3-*/` | PO-009 evidence: signed live-keyset pager and `Link` header, protected-boundary verification with disposable fixtures (nothing registered) |
| `packaged-preview.md`, `logs/local-ff555e2/`, `logs/run-ff555e2-*/` | PO-011 evidence: disposable packaged frontend/API candidate, same-origin shell with strict CSP and fallback, option C mode policy, browser checks through Caddy (suite section 38) |
| `default-route-candidate.md`, `logs/local-5c8adc6/`, `logs/run-d584e91-*/` | COORD-20261219-PO-002 development candidate: meta and shell in the default routes and app image, option C from the installation's proxy mode, CORE-012/ADM-018/DoD evidence matrix (suite sections 20, 25, 37, 38, 65, 90) |
| `supply-chain-corrections.md`, `logs/local-bccdce8/`, `logs/run-bccdce8-*/` | COORD-20261219-PO-004 corrections: frontend CycloneDX fragment merged into the app SBOM and scanned (F-037), exact digests and per-finding Perl/SQLite mapping (F-038) |
| `sbom-component-identity.md`, `logs/run-5a99007-*/` | COORD-20261220-PO-001 correction: merged-SBOM frontend components verified by identity, not count, at any bundle size (F-039) |
| `throttle-contrast.md`, `logs/run-a1ff461-*/`, `logs/run-7ff5ac1-*/` | COORD-20261220-PO-005/006 corrections: deterministic one-worker metadata throttle identity proofs with live negative controls and two-worker aggregate checks (F-042 section 38, F-043 section 37) |
| `sec009-exact-image-record.md`, `sec009-record.py`, `logs/run-*/sec009-record.txt` | COORD-20261220-PO-006 SEC-009 record per platform for the requested app image IDs (`a1ff461`) and the later `7ff5ac1` builds, extracted from the CI job logs |
| `preview-overview-light.png`, `preview-settings-dark.png`, `preview-compact-menu-dark.png` | Browser screenshots of the packaged preview over HTTPS (local run) |
| `api-foundation-adoption.md` | DRF/drf-spectacular adoption proposal for the isolated API foundation (DEC-056) |

The run was made on 2026-12-16 at implementation revision `1f08bec`, with Node 26.15.0 and Playwright 1.63.0, against a `dist/` built by `npm run build`. Result: 13 passed, 0 failed:

```
PASS overview renders
PASS system appearance follows light OS
PASS system appearance follows OS change at runtime
PASS in-place navigation updates address
PASS document title
PASS dark choice applied
PASS deep link and reload keep the choice
PASS pre-paint script applies stored theme before the app loads
PASS browser back returns to the previous page
PASS compact layout hides navigation behind the menu
PASS menu button reveals navigation
PASS no CSP violations or script errors
PASS no requests to other origins
13 passed, 0 failed
```

CI evidence (GitHub-hosted, `ci` workflow) is listed in the DEV handoff entry.
