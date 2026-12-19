<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# ADR-004 — React, TypeScript and Vite frontend, served same-origin as static files

| Field | Value |
|---|---|
| Status | **Accepted — frontend design and isolated shell scope.** PO, 2026-12-16 UTC, reviewed `d1ebe1b169875aaec5434d3a39772e643d6b149d781308dc24da1c782d48111e`. Product integration and package acceptance remain pending. |
| Date / proposer | 2026-12-16, DEV |
| Approver | PO |
| Related | DEC-018, DEC-027 D-08, DEC-056, DEC-058, ADR-001, ADR-014, ADR-025, ADM-018, NFR-002/007/015/016, COORD-20261216-PO-005 |
| Evidence | [WP-003 design](../architecture/WP-003-shell-and-api-design.md); shell at `frontend/`; [browser smoke check](../architecture/wp-003-evidence/README.md) |

## Context

DEC-018 and ADR-025 require English-first internationalisation, light/dark appearance and consistent navigation. WP-001 screened React/TypeScript/Vite (DEC-027 D-08) and deferred the exact toolchain to WP-003. DEC-027 also requires that production carries no separate Node.js service. DEC-056 asks for the latest stable versions, or a recorded reason.

## Decision

1. **Stack.** React 19.3.1 and TypeScript 6.0.3, built with Vite 8.4.4 on Node.js 26.15.0 LTS (build time only). i18next 27.2.13 with react-i18next 18.0.3 for translation. Tests use Vitest 5.1.2, jsdom 31.3.0 and Testing Library. Linting uses ESLint 10.17.0 with typescript-eslint 8.76.0 (strict type-checked rules).
2. **Delivery.** `vite build` produces static files. In WP-003 integration, the application image copies them in and the same origin serves them; there is no Node.js at runtime. The isolated shell is not in the image or the release package yet, because integration depends on WP-002 (DEC-058).
3. **Minimal runtime dependencies.** The runtime bundle contains react, react-dom, scheduler, i18next and react-i18next. That is five packages, all MIT. There is no CSS framework: themes are CSS custom properties. This departs from the Tailwind CSS 4.3 screened in WP-001, which the shell does not need. There is no routing library: a small History API router serves the fixed top-level sections. A router (for example react-router 8.5.5) is reconsidered when nested or data-loading routes arrive.
4. **Strict CSP compatible.** The output has no inline script or style and no source maps. The theme is applied before the first paint by a separate file, `public/appearance-init.js`. The target policy is `script-src 'self'; style-src 'self'; connect-src 'self'`. The browser smoke test uses an even stricter `connect-src 'none'`. A post-build check (`scripts/check-build.mjs`) enforces this. It also rejects absolute URLs, apart from XML namespace names and React's error-decoder text.
5. **Appearance (ADM-018).** The choices are `system`, `light` and `dark`, stored under `localStorage["aegis.appearance.v1"]`. `system` removes the key. The preference is per browser and is not sent to the server. A server-side per-user preference needs identity (WP-004) and can be added later without changing the storage key. If storage is refused, the choice lasts for the page and the UI says so. System mode follows operating-system changes live. Other tabs follow through the `storage` event.
6. **Internationalisation (ADR-025).** All interface text comes from `src/i18n/locales/en.json`, the only shipped language. Adding a language means adding a resource file and listing it in `SUPPORTED_LANGUAGES`. Components need no change. `<html lang>` and `dir` follow the active language. Data values are marked `translate="no"`. Dates and numbers are formatted with `Intl` in the active language.
7. **Supply chain.** Exact versions in `package.json`, and `package-lock.json` with integrity hashes from registry.npmjs.org. `.npmrc` sets `ignore-scripts=true`; no dependency needs install scripts. CI runs `npm audit signatures` and `npm audit`. The build emits `third-party-inventory.json` and `THIRD-PARTY-NOTICES.txt` for the bundled packages and fails on a missing licence text or a licence outside the allow list. This closes the WP-001 open item "frontend bundle inventory and third-party notices" for the shell.

## Latest-version check (DEC-056, 2026-12-16)

| Component | Latest stable | Selected | Reason if not latest |
|---|---|---|---|
| Node.js | 26.15.0 LTS (27 is alpha) | 26.15.0 | — |
| TypeScript | 7.0.2 | **6.0.3** | typescript-eslint 8.76.0 (latest) declares `typescript >=4.8.4 <6.1.0`. DEC-027 D-08 already observed the refusal. **Review trigger:** a typescript-eslint release that supports TypeScript 7. Owner: DEV, checked at each dependency update. |
| React / react-dom | 19.3.1 | 19.3.1 | — |
| Vite / @vitejs/plugin-react | 8.4.4 / 6.3.1 | same | — |
| i18next / react-i18next | 27.2.13 / 18.0.3 | same | — |
| Vitest / jsdom | 5.1.2 / 31.3.0 | same | — |
| ESLint / typescript-eslint | 10.17.0 / 8.76.0 | same | — |
| Testing Library react / dom / user-event | 16.3.3 / 10.4.2 / 14.6.15 | same | — |
| @types/node | 26.6.12 (for Node 26) | 26.6.12 | Matches the Node major line |

`npm audit`: 0 vulnerabilities (219 packages, 2026-12-16).

## PO verification

The pinned frontend stack and TypeScript exception are approved. Preserve the same-origin integration, CSP, routing fallback and release inventory checks for final acceptance. See [COORD-20261216-PO-006](../../project/AGENT_COORDINATION.md#coord-20261216-po-006--wp-003-shell-review-and-contract-corrections).

## Consequences

- **Upgrades.** Use Dependabot npm groups, with CI as the gate. Moving to TypeScript 7 waits for lint support.
- **Integration (later, after WP-002).**
  - Build the frontend in a separate stage of the application image build, and copy `dist/` into the image.
  - Serve `index.html` for unknown non-API paths, and send the CSP and cache headers from the application.
  - Add the bundle inventory to the release SBOM.
- **Packaged preview (COORD-20261217-PO-011, DEV, proposed for review).** `aegis.web.shell` serves the bundle from the application with the CSP `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, `no-cache` for the HTML and unhashed files, immutable hashed assets, and a navigation fallback that never covers `/api`, `/assets`, the health paths, fixture prefixes or dotted paths. It is shipped but not registered. A disposable candidate image (app image plus `dist/` without the Vite manifest) is tested in deployment suite section 38, including browser checks through Caddy over HTTPS in CI with a test-only Playwright lock (`deploy/tests/browser/`). Since F-035 the browser is Chrome Headless Shell pinned by SHA-256 (`deploy/tests/browser/chromium.lock`), run under an unprivileged account without Docker access and with Chromium's sandbox on. Evidence: [packaged-preview.md](../architecture/wp-003-evidence/packaged-preview.md). Registration, the image build stage and the release SBOM entry remain gated on WP-002.
- **Default app image, development candidate (COORD-20261219-PO-002, DEV, proposed for review).** The disposable candidate image is gone: `deploy/release/build-image.sh` requires `AEGIS_FRONTEND_DIST` (the `npm run build` output), stages it without `.vite/` and the Dockerfile copies it root-owned to `/app/frontend` and sets `AEGIS_FRONTEND_DIR`, so `aegis.urls` serves the shell last. The frontend is built on the build host with the hash-verified Node.js 26.15.0 tarball and `npm ci` from `frontend/package-lock.json` (as in CI), not in a Node.js stage of the image build: no Node.js base image to pin and scan, and no Node.js in the image either way.
- **PO decision recorded by DEV (COORD-20261219-PO-004, DECISION_LOG 2026-12-19, reviewed at `d584e91654bf`).** The pinned host-side frontend build is approved for candidate work, using the hash-verified toolchain, the locked install and a bundle traceable to the same revision. Traceability as implemented for F-037: `deploy/release/frontend-sbom.py` writes a CycloneDX 1.6 fragment of exactly the bundled npm packages (from the build's `third-party-inventory.json`, reconciled with the lock's exact version, registry tarball and SHA-512 integrity, refusing development-only lock entries, and with the bundle's notices). It carries the SHA-256 of `package-lock.json` and of the shipped bundle's file manifest. The image ships it as `/app/frontend.cdx.json` (outside the served directory); the deployment suite verifies it against the image's own bundle, validates it against the CycloneDX 1.6 schema, merges it into the app SBOM and runs the vulnerability gate on the merged SBOM. Syft alone lists no component for the bundle (no package manifest in it). Evidence: `docs/architecture/wp-003-evidence/default-route-candidate.md`.
- **Open item (superseded for the packaged preview by the entry above).** CI does not run a real browser. The Playwright smoke check is local evidence only, because adding Playwright would be a further consequential dev dependency. The PO can request it as a CI job.

At `ff555e2ef8495c30f1d270c8fd986f6ba623b730d903dc30fed40c2ee9c4eabe`, PO approved pinned Playwright as a CI-only browser harness. F-035 requires non-root and isolated browser execution before accepting the packaged preview CI. See [COORD-20261218-PO-001](../../project/AGENT_COORDINATION.md#coord-20261218-po-001--wp-003-preview-review-and-browser-ci-isolation).

At `20aaa6071e1d44cbe72ae6c11a2c9a3b0ef6f8e6894333608c904e69d2dbf707`, PO accepted the pinned non-root sandboxed browser execution and closed F-035 for the disposable CI setup. F-036 remains open on how the privileged suite collects browser artifacts. Preview CI acceptance awaits that correction. See [COORD-20261218-PO-002](../../project/AGENT_COORDINATION.md#coord-20261218-po-002--wp-003-browser-execution-approval-and-artifact-isolation).

At `a1ba543129cf33215323969f35d876b1c1f25417d84dcb2ba47b3519af8f2978`, PO accepted the disposable preview and closed F-036. A dedicated browser UID supersedes prior evidence of separation from PostgreSQL, and browser-owned artifacts are read under the unprivileged account. Default registration and packaged product acceptance remain gated. See [COORD-20261219-PO-001](../../project/AGENT_COORDINATION.md#coord-20261219-po-001--wp-003-preview-acceptance-and-integration-readiness).
