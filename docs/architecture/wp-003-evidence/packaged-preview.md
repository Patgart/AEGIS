<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Packaged frontend/API preview (COORD-20261217-PO-011)

Status: preview reviewed in COORD-20261218-PO-001 (Changes Requested on browser CI execution, F-035); the F-035 correction is submitted as COORD-20261218-DEV-030 (last section). Everything here is a disposable
preview. The release image, the release bundle, `aegis.urls`, `aegis.settings`, the production
Compose file, the Caddy configuration and the forwarding trust are unchanged. Nothing was pushed,
signed or published. The locked contract is unchanged (`1.0.0-proposal.5`, SHA-256
`9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba`).

## What is shipped and what is a fixture

| Part | Where | In the release image | Registered / active by default |
|---|---|---|---|
| Same-origin shell delivery: strict CSP, cache rules, navigation fallback | `backend/src/aegis/web/shell.py` | yes (code only, no bundle) | no |
| Metadata limiter policy by proxy mode (ADR-014 option C) | `backend/src/aegis/api/meta_policy.py`; `ApiMetaView.get_throttles` | yes | no: `aegis.settings` does not set `AEGIS_API_META_APP_LIMITER`, so the limiter stays on |
| Disposable candidate image = this run's app image + `frontend/dist` (without the Vite manifest) at `/app/frontend` | `deploy/tests/build-preview-candidate.sh`, `deploy/tests/fixtures/api-preview/candidate.Dockerfile` | no (test only) | — |
| Preview settings and URLs (`AEGIS_PREVIEW_SHELL=1` adds the shell routes last and applies the mode policy) | `deploy/tests/fixtures/api-preview/api_preview_*.py` | no (mounted read-only by the test overlay) | test overlay only |
| HTTP checks, browser checks | `deploy/tests/shell-preview-check.py`, `deploy/tests/browser-preview.mjs`, `deploy/tests/browser/` (test-only Playwright lock) | no | — |
| Deployment suite section 38 | `deploy/tests/run-deployment-tests.sh` | — | runs in `deploy.yml` on amd64 and arm64 |

## Shell delivery design (`aegis.web.shell`)

- **Static only.** The bundle is the output of `npm run build` with the pinned Node.js 26.15.0.
  There is no Node.js, npm, source or source map in the candidate (checked). At start-up every
  file is read into memory; the request path never reaches the filesystem. Start-up refuses a
  missing `index.html`, links, dot entries (for example `.vite/manifest.json`), names outside
  `[A-Za-z0-9._-]`, `.map` files and unknown file types.
- **Headers.** Every shell response has
  `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`,
  `Cross-Origin-Resource-Policy: same-origin` and an `ETag`. `index.html`,
  `appearance-init.js`, the notices and the inventory are `no-cache`; hashed `/assets/*` are
  `public, max-age=31536000, immutable`. The existing middleware adds `nosniff`, `DENY`,
  HSTS, the referrer and opener policies and `X-Request-ID`. No cookie is set.
- **Methods.** GET and HEAD. Every other method is 405 with `Allow: GET, HEAD` (the views are
  CSRF-exempt only because they never accept an unsafe method). Conditional GET answers 304.
- **Fallback.** Only navigation paths get `index.html`: segments of letters, digits, `-` and
  `_`, no dot. Never `/api` and below, `/assets` and below, `/livez/…`, `/readyz/…`, a first
  segment starting with `__`, or any dotted path. Those reach the normal 404 handler, so an
  unknown API path, an unregistered protected endpoint (`/api/v1/session`, `/api/v1/jobs…`) and
  a missing asset stay `404 not-found` problems. The shell's own router shows "Page not found"
  for unknown sections.

## Metadata limiter policy (ADR-014 option C)

| `AEGIS_PROXY_MODE` seen by the app | Result |
|---|---|
| absent | `integrated`: per-worker limiter on (default 60/min) |
| `integrated` | limiter on |
| `relay` | no app-side meta limiter; the operator's proxy owns public limits |
| anything else, including empty, `Relay`, `off` | start-up refused with `ImproperlyConfigured: AEGIS_PROXY_MODE must be 'integrated' or 'relay'`; the value is not logged |

`ApiMetaView` removes its throttle only when the setting is exactly `False`. Any other value,
or no setting, keeps the limiter. The 429 contract (`rate-limited` problem with `Retry-After`)
and the development/CI default are unchanged. `aegis.settings` does not apply the policy; in a
real installation `AEGIS_PROXY_MODE` still reaches only the proxy. Wiring it into production
settings and Compose is the gated registration step.

## Test commands

Backend (local, `backend/`, uv 0.13.15):

```
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
uv run --locked pytest -p no:cacheprovider          # 590 passed, 1 skipped (PostgreSQL module without AEGIS_TEST_PG_DSN)
UV_PROJECT_ENVIRONMENT=/tmp/rt uv sync --locked --no-dev
UV_PROJECT_ENVIRONMENT=/tmp/rt uv run --locked --no-dev --no-sync python -m apidev.runtime_smoke   # passed
```

New tests: `tests/web/test_shell.py` (81 cases: fallback, assets, API and health paths, methods,
HEAD, 304, default routing, start-up refusals) and `tests/api/test_meta_policy.py` (31 cases).

Frontend build (`frontend/`): `npm ci && npm run build` with Node.js 26.15.0. Post-build checks
passed: 5 bundled packages (i18next 27.2.13, react 19.3.1, react-dom 19.3.1, react-i18next
18.0.3, scheduler 0.28.0, all MIT).

Deployment suite section 38 (local, disposable container host, `binary` psycopg variant):

```
AEGIS_TEST_DISPOSABLE=1 AEGIS_TEST_PSYCOPG=binary AEGIS_TEST_IPV6=0 AEGIS_TEST_SCAN=0 AEGIS_TEST_STOP_AFTER=38 \
AEGIS_TEST_FRONTEND_DIST=$PWD/frontend/dist AEGIS_TEST_BROWSER=node AEGIS_TEST_BROWSER_ENV="NODE_PATH=<playwright install>" \
  bash deploy/tests/run-deployment-tests.sh <new-work-dir> <new-log-dir>
```

CI runs the same section with the `system` variant on both architectures (see below).

## Section 38 steps

1. Build the candidate from this run's app image and the bundle (`docker build --network none`).
2. **Exact image scope:** a listing of `/app`, `/opt/venv`, `/usr/local/bin`, `/usr/bin` and
   `/etc` (path, mode, owner, SHA-256) of the candidate equals the app image's plus exactly the
   staged bundle files (root-owned, 0644). No `node`, `npm`, `npx`, `corepack` or `vite`; no
   `.map`, `package.json`, `.tsx` or `node_modules` under `/app`. UID 10001 cannot write the bundle.
3. **Notices and inventory:** `/app/THIRD-PARTY-NOTICES.txt` (backend runtime closure, F-031)
   and `/app/frontend/THIRD-PARTY-NOTICES.txt` plus `third-party-inventory.json`; every
   inventory package is on the licence allow list and named with its version in the notices.
   Both frontend files are also served byte-identical over HTTPS.
4. A third disposable installation (integrated proxy, synthetic CA). Default app: `/`,
   `/settings`, `/assets/x.js` and `/api/v1/meta` are 404.
5. **(A) absent mode**, candidate app, fixture rate 5/min: `shell-preview-check.py` through
   Caddy with full TLS validation (every bundle file, headers, fallback lists, methods, HEAD,
   304); browser checks; bursts show 200s then 429 `rate-limited` problems with `Retry-After`,
   spoofed forwarding headers do not create a bucket, a second client has its own bucket.
6. **(B) `integrated`**: limited the same way.
7. **(C) invalid** `""`, `Relay`, `relay-synthetic-7f3c9e`, `off`: the app does not become
   healthy, logs the `ImproperlyConfigured` message without the value, and no meta is served.
8. **(D) relay** with the nginx operator-proxy fixture (mTLS client certificate): app mode
   absent is still limited (one shared bucket); app mode `relay` serves 40 of 40 and 150 of 150
   requests at the 5/min and default rates, for different public clients; the shell checks pass
   through the relay too; direct clients without the operator certificate are refused.
9. **(E)** back to integrated and the default app: shell and API routes are 404 again.

## Browser checks (`browser-preview.mjs`)

Chromium via Playwright, through Caddy over HTTPS at `https://aegis.test:8446`. TLS: the
browser maps the site name to the loopback address and accepts exactly the synthetic server key
by its SPKI hash (`--ignore-certificate-errors-spki-list`). The first check proves validation
stays on: without the pin the browser refuses the certificate (`ERR_CERT_…`). The browser
context is German (`de-DE`) to exercise the translation fallback.

Checks: pinned HTTPS load and the CSP header on the document; overview renders; English with
`<html lang="en" dir="ltr">` in a German browser; system appearance follows the OS, also live;
first Tab focuses the skip link and Enter moves focus to `main`; Enter on a navigation link
navigates in place and focus moves to the new `h1`; document title; for `/`, `/domains`,
`/findings`, `/reports`, `/settings` and an unknown section, a direct deep-link load returns the
shell with one `h1`, one `main`, a labelled navigation, no unnamed control and `lang=en`; the
unknown section shows "Page not found"; dark, light and system choices persist across deep-link
reloads and `system` removes the stored key; the pre-paint script alone applies the stored theme
with the bundle blocked; back navigation; compact menu; a same-origin API call from the page;
no CSP violation, script error or request to another origin; `/api/v1/session`,
`/api/v1/jobs`, `/api/v1/unknown` and a missing asset opened as documents are 404 problems;
the CSP refuses a request to another origin.

Local result (Chromium 158.0.8127.88, Playwright 1.63.0, 2026-12-18): **36 passed, 0 failed**.
Screenshots: `preview-overview-light.png`, `preview-settings-dark.png`,
`preview-compact-menu-dark.png` (1200×760 and 390×760 at 1×).

## Local run (working tree identical to `ff555e2`)

`logs/local-ff555e2/` holds the section 38 log and the summary. Section 38: **72 ok, 0
mismatches**; 37: 64 ok; 15 to 35 all ok. Candidate `sha256:aa8a54d4b048…` (local, binary
variant, not release evidence). Scope: app image 4,486 entries, candidate 4,492 = app image + 6
bundle files.

One local mismatch is not related to this change: in `10-build`, the `image.tar` of the
product release contained two index manifests. It appeared only on the second and later
local runs on the same Docker host, with app images of earlier runs still present, and not on
the first local run. CI hosts are fresh. The CI result below is authoritative for this check.

## CI evidence (tested revision `ff555e2ef8495c30f1d270c8fd986f6ba623b730d903dc30fed40c2ee9c4eabe`)

- **ci** [50230633754](https://github.com/Patgart/AEGIS/actions/runs/50230633754) (push; the two
  pull_request runs 50230640133 and 50230641140 are also green): ruff, format, mypy; pytest
  **590 passed, 1 skipped** (PostgreSQL module without a DSN); DRF probe 13; schema parity 5;
  runtime-only smoke passed (now also asserting that `aegis.web` and `aegis.web.shell` are not
  loaded by settings or URLs and import with the runtime closure only); deployment tooling lint
  now includes `shell-preview-check.py`; ShellCheck; frontend checks; PostgreSQL contention;
  secret scan.
- **deploy** [50230633669](https://github.com/Patgart/AEGIS/actions/runs/50230633669), jobs
  154919552240 (ubuntu-24.04, image 20261129.29.1) and 154919552464 (ubuntu-24.04-arm, image
  20261213.212.1): each **690 ok, 2 mismatches**. The mismatches are only the F-018
  official-image gates (`image-db.grype`, `image-proxy.grype`). Section 38: **72 ok, 0
  mismatches** on both; section 37: 64/0; section 10: 15/0; section 90: 45/2.
- Node.js 26.15.0 tarballs verified by SHA-256 (x64 `8cca2e7a…3fc6`, arm64 `9e5b85bc…30af`);
  `npm ci && npm run build` with the post-build checks; Playwright 1.66.1 from the test-only
  lock (`npm audit signatures`: 2 packages with verified registry signatures and attestations);
  Chrome for Testing 161.0.8219.4 (Playwright chromium v1260) installed by Playwright.
- **Browser checks: 36 passed, 0 failed on both architectures** (Chromium 161.0.8219.4).
- **HTTP checks: 0 failed** through Caddy and through the relay, on both architectures.

| | amd64 | arm64 |
|---|---|---|
| App image (this run, `system` variant) | `sha256:b72c391e5b91871f824db96c5a32ec67fabb1908e3f9156b5ca28635e437545e` | `sha256:b2d9aea242237c0309e786dba0215b3783b6f5d1309ef081dbd01e341a11309e` |
| Disposable candidate (app image + bundle) | `sha256:fa53de0b3d56a17fa0c40593cb71d7b02b854688806516f4fbfbde57850310f9` | `sha256:c73c39f0e7a60d9e50e1f890ec3be584ab9079dd68be46543bfdc8cff72e0480` |
| Scope (app image entries / candidate entries / bundle files) | 4,457 / 4,463 / 6 | 4,455 / 4,461 / 6 |
| App SBOM / scan SHA-256 | `0c83243b…68a4` / `e2166049…50c8` | `58eb6228…9516` / `1fdd410c…02aa` |

App image applicability recheck (section 90, Grype 0.122.1, database built
2026-12-17T06:19:49Z): on both new digests `perl-base 5.40.1-6+deb13u1` is reported for
CVE-2026-151128/151129 with `disposition=not-applicable`, no package ships `Module/Load.pm` and
no `Module/Load` exists on the module search path ("PASS Module::Load is not installed in this
app image"); `libsqlite3-0 3.46.1-7+deb13u2` is present without a sqlite3 shell ("PASS:
libsqlite3 only"); gate: fixable Critical/High 0, without in-scope disposition 0, stale 0. No
disposition rows changed. The app image digests differ from the PO-011 digests because the
shipped source changed (`aegis/web/`, `aegis/api/meta_policy.py`, `views.py`).

Extracted logs: `logs/run-ff555e2-amd64/` and `logs/run-ff555e2-arm64/` (10-build,
37-api-preview, 38-packaged-preview, summary, app-image part of 90).

## Limits and remaining risks

- The preview is a disposable fixture. Production registration of the shell routes, the mode
  setting in `aegis.settings`/Compose, the image build stage for the frontend and the release
  SBOM entry for the bundle stay gated on WP-002 and PO review.
- The browser checks use Playwright 1.66.1 in CI (test-only lock in `deploy/tests/browser/`,
  Apache-2.0, not in any image; approved as a test-only dependency in COORD-20261218-PO-001).
  Since F-035 the browser is a pinned Chrome Headless Shell archive, not Playwright's installer.
- Accessibility is a smoke check (structure, names, focus, keyboard), not an audit against a
  conformance level.
- English is the only shipped language, so the translation fallback is shown at the language
  level (German browser → English). Missing-key fallback is covered by the frontend unit tests.

## F-035 correction: unprivileged, sandboxed browser (COORD-20261218-PO-001)

Finding: the suite runs as root (`sudo`), and section 38 started the browser inside that process
with Playwright's default `chromiumSandbox: false`. Correction (test tooling only; product code,
contract and preview behaviour unchanged):

- **Pinned browser.** `deploy/tests/browser/chromium.lock` pins Chrome Headless Shell
  161.0.8219.4 (the version Playwright 1.66.1 expects, revision 1260) from Google's Chrome for
  Testing bucket by SHA-256: x86_64 `5a72bbd73f9031eaca95a604d8e0c2a88286bf35109f2036928ca28c0152a430`,
  aarch64 `92677b97e77ff53aea4b4711b03521179adb880d199b90ba0b838e17273ec5e9` (both downloaded and
  hashed by DEV on 2026-12-18 from `storage.googleapis.com/chrome-for-testing-public`). The
  workflow also downloads Playwright's CDN copy of the same archive and requires the same hash.
- **Staging.** `deploy/tests/browser/stage-browser.sh` (root, before the suite) refuses the
  archive unless it matches the pin, stages it with Node.js 26.15.0 and the locked
  `playwright-core` in `/opt/aegis-test-browser`, root-owned and not group/world-writable, and
  writes `manifest.txt` (source URL, archive and executable SHA-256, versions, account). Where
  Ubuntu restricts unprivileged user namespaces (`kernel.apparmor_restrict_unprivileged_userns=1`,
  as on the GitHub runners), it loads an AppArmor profile that allows them for that one binary
  path, the mechanism Ubuntu uses for browsers, so Chromium's own sandbox can start.
- **Separate, unprivileged account.** The workflow creates the system account `aegis-browser`
  (own group, no `docker` group, no shell, no home). Section 38 starts the runner with `setpriv`:
  that UID and GID, no supplementary groups, empty inheritable and bounding capability sets,
  `no_new_privs`, a reset environment, and a private 0700 run directory holding only the script
  and its screenshots. The suite's work and log directories are now 0700 root, so the account
  cannot read keys, secrets or release material (checked); the workflow hands the logs back to
  the runner account only after the suite has finished.
- **Checks recorded in each run (section 38):** manifest and executable hash unchanged since
  staging; account not root and not in `docker`; staged files root-owned and not writable; as
  the account: `ls` of the work and log directories refused, writing the staged browser
  refused, `docker version` refused (permission denied on the socket). In
  `browser-preview.mjs`, before any browser starts: UID/GID not 0, CapEff/CapPrm/CapBnd all
  zero, `NoNewPrivs: 1`, connecting to `/var/run/docker.sock` refused. After the first page:
  every process of the pinned executable runs as the account, none carries `--no-sandbox`, and
  every renderer has the seccomp-BPF filter (`Seccomp: 2`) and its own user namespace. The
  certificate negative (no pin, `ERR_CERT_…`), the CSP header, the CSP refusal of another
  origin and all earlier navigation, preference and route checks still run: 43 checks.

Local run (working tree identical to `9c2b57a`, binary variant): section 38 **80 ok, 0
mismatches**; browser **43 passed, 0 failed** (Chrome Headless Shell 161.0.8219.4, account UID
996, renderer `seccomp=2 own_user_ns=true`). Log: `logs/local-9c2b57a/`. The local `10-build`
rerun mismatch described above recurred and is unrelated.

CI results for the tested revision are in COORD-20261218-DEV-030 and below.

### CI evidence for the F-035 correction (tested `20aaa6071e1d…`)

Tested revision `20aaa6071e1d44cbe72ae6c11a2c9a3b0ef6f8e6894333608c904e69d2dbf707` (`9c2b57a` plus
the log hand-back step in `deploy.yml`).

| Item | amd64 (job 154958340146) | arm64 (job 154958339632) |
| --- | --- | --- |
| Runner image | ubuntu-24.04 20261129.29.1 | ubuntu-24.04-arm 20261213.212.1 |
| Suite total | 698 ok, 2 mismatches | 698 ok, 2 mismatches |
| Mismatches | `image-db.grype`, `image-proxy.grype` (F-018) | same |
| Section 10 / 37 / 38 / 90 | 15/0, 64/0, 80/0, 45/2 | same |
| App image | `sha256:0ab54bf39f8a7f9fa87cfa56f4a074a88e152c633f4d1aa3dd1b410364f154ac` | `sha256:ced22139975dfcab072a95881ebd7d4115853f93ce5e9d75144aaddac0e36f9e` |
| Preview candidate | `sha256:323465a1d8fac3af84ddd4aed777835d3f5b0ca38b510c0cba76e9f7f5dcf05e` | `sha256:44cd48f5e477cedeaeea51c5a9ca2ae3706eee737b33e214a3112bd8070e4a11` |
| Browser archive | matches pin; Playwright CDN copy matches pin | same |
| Browser executable SHA-256 | `f97d08df3502f909fdcaec1d608ae12b3e0e9b461aa9414e6335a43aa1c764ad` | `bbef7a14b8e220df7948bbb6679dce49d0471b578047e12dde729b6fdb2c5300` |
| AppArmor userns profile | loaded (`restrict_unprivileged_userns=1`) | loaded (same) |
| Account | `aegis-browser` uid 999 gid 986, own group only | same |
| Capabilities / no_new_privs | CapEff=CapPrm=CapBnd=0, NoNewPrivs 1 | same |
| Negative access | work/log `ls`, staged-browser write, Docker socket: all refused | same |
| Sandbox | all processes uid 999, no `--no-sandbox`, renderers `Seccomp: 2` + own user namespace | same |
| Browser checks | 43 passed, 0 failed | 43 passed, 0 failed |

CI workflow run 50242505911 (push) and the pull-request runs 50242514145 / 50242513255 passed
(lint, types, pytest, schema, PG contention, DRF probe). Deploy run 50242505805 fails only on
the two known official-image gates (F-018, unchanged). The section-90 app excerpt on both
architectures again shows `PASS Module::Load is not installed in this app image`,
`PASS: libsqlite3 only` and 0 fixable Critical/High without in-scope disposition; the app
digests are new, so the SEC-009 Perl/SQLite carry-forward needs PO confirmation for them.
Two `PermissionError: '/etc/.pwd.lock'` lines in the section-38 log come from the scope check's
in-container tree listing, were already present at `ff555e2`, and do not affect its result.
Extracted logs: `logs/run-20aaa60-amd64/`, `logs/run-20aaa60-arm64/`. These results are
preview/test-tooling evidence, not product evidence: no route, Compose service or default is
registered.
