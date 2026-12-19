<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Packaged frontend/API preview (COORD-20261217-PO-011)

Status: preview reviewed in COORD-20261218-PO-001 (F-035) and COORD-20261218-PO-002 (F-035 closed; Changes Requested on the screenshot handoff, F-036); the F-036 correction is submitted as COORD-20261219-DEV-031 (last section). Everything here is a disposable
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

## F-036 correction: screenshot handoff without privileged reads (COORD-20261218-PO-002)

PO-002 found that, after the unprivileged browser run, the root suite enumerated and copied
`*.png` paths straight from the browser-owned run directory, so a privileged read could follow a
browser-controlled link. Correction (test tooling only; product code, contract, pinned browser
and sandbox unchanged):

- **Two halves, one stream.** `deploy/tests/browser/shots-send.py` runs as the browser account
  (via the same `setpriv` drop; the suite feeds the script on stdin, so the account never runs a
  file it could have changed). It opens the run directory with `O_NOFOLLOW`, sends only regular
  files with one link, at most 4 MiB, re-checked with `fstat` after `O_NOFOLLOW|O_NONBLOCK`
  open, and reports anything else as a refused entry. `shots-receive.py` runs in the suite and
  reads only its standard input: header lines at most 256 bytes, stream at most 16 MiB, exactly
  the three expected names once each, no refused entry, each file a PNG (signature, IHDR first,
  1–8192 px). Nothing is written unless the whole stream is admitted; files are then created
  in a new directory `logs/browser-preview/` (refused if it exists) with
  `O_CREAT|O_EXCL|O_NOFOLLOW`, mode 0644, and each admitted file is logged with size,
  dimensions and SHA-256.
- **No browser process during the handoff.** After the browser script returns, the suite waits
  up to 15 s until no process runs under the account (Chrome's helpers exit asynchronously);
  anything left is a mismatch.
- **Cleanup.** The account empties its own run directory (`find -mindepth 1 -delete`); the suite
  then removes only the empty directory with `rmdir`. Work and log directories stay 0700 root.
- **Refusal fixtures.** `shots-handoff-test.py` generates synthetic inputs and runs the same
  sender and receiver: routine screenshots admitted byte-identical; refused with nothing written
  and the synthetic secret never in the stream: link to a root-only synthetic file, link to a
  directory, dangling link, hard link, FIFO, directory, oversize file, non-PNG content, oversized
  PNG dimensions, extra file, missing file, misnamed file, too many entries, run directory
  replaced by a link; crafted streams: traversal and absolute names, duplicate, truncated,
  trailing data, wrong count, bad magic, declared and total size limits, non-ASCII and overlong
  headers, empty stream; existing destination refused; sender refuses root. Section 38 runs it as
  root with the sender under the browser account (29 cases); `ci.yml` runs it as the runner user
  (28 cases, no root case).

### Found while verifying (both fixed in `a1ba543`)

- **Browser account UID shared with PostgreSQL.** The new leftover-process check failed on both
  architectures at `d07ab86`: the processes under the account's UID were `postgres`.
  `useradd --system` had given `aegis-browser` UID 999 on the runners, the UID of the postgres
  user in the official PostgreSQL image, whose container processes share the host PID
  namespace. This also applies to the F-035 runs at `20aaa60` (UID 999 recorded there): the
  account could have signalled the fixture database processes. It had no Docker access and no
  path to their volumes. `deploy.yml` now creates the account with fixed UID/GID 61999, and
  section 38 checks that no process at all runs under the account's UID before anything starts
  as the account; if one does, the browser checks are NOT RUN with a mismatch. The earlier
  `pkill -u` cleanup step was removed, because with a shared UID it killed PostgreSQL processes
  of the disposable installations (it ran in the `d07ab86` jobs after the check failed).
- **New Grype findings in the app image.** The Grype DB built 2026-12-19T06:18:18Z reports two
  High, not-fixed FTS5 heap overflows in `libsqlite3-0 3.46.1-7+deb13u2`
  (CVE-2026-154739 `fts5ExprNearIsMatch()`, CVE-2026-154740 `fts5MergePrefixLists()`); both need
  SQL execution on, or a crafted database file for, an SQLite connection. Section 35 now checks
  in the running product app that no gunicorn process maps `libsqlite3` or `_sqlite3`, with a
  positive control (the check sees the library after `import sqlite3`). Two DEV
  `not-applicable` dispositions scoped to that package version, the app artifact and both
  platforms are added for PO review (SEC-009); they are not a risk acceptance.

Local run (working tree identical to `a1ba543`, binary variant): 344 ok, 0 mismatches; section 35
17/0 (3 gunicorn processes, no SQLite mapping, control passed); section 38 87/0; browser 43/43;
handoff admitted 3 screenshots; fixtures 29/29. Logs: `logs/local-a1ba543/`.

### CI evidence for the F-036 correction (tested `a1ba543129cf…`)

Tested revision `a1ba543129cf33215323969f35d876b1c1f25417d84dcb2ba47b3519af8f2978`. The first
CI run of the handoff at `d07ab863dfd0…` (deploy run 50488602683) passed the handoff and all
fixtures on both architectures and exposed the two items above (section 38 85/1 and section 90
45/4 on each architecture).

| Item | amd64 (job 155795200887) | arm64 (job 155795200530) |
| --- | --- | --- |
| Runner image | ubuntu-24.04 20261129.29.1 | ubuntu-24.04-arm 20261213.212.1 |
| Suite total | 706 ok, 2 mismatches | 706 ok, 2 mismatches |
| Mismatches | `image-db.grype`, `image-proxy.grype` (F-018) | same |
| Section 10 / 35 / 37 / 38 / 90 | 15/0, 17/0, 64/0, 87/0, 45/2 | same |
| Browser account | `aegis-browser` uid 61999, no process under it before start | same |
| Browser executable SHA-256 | `f97d08df3502…c764ad` (unchanged since staging) | `bbef7a14b8e2…dc5300` (unchanged) |
| Browser checks | 43 passed, 0 failed; renderers `Seccomp: 2`, own user namespace | same |
| Leftover browser processes | none after 1 check | none after 1 check |
| Handoff | 3 admitted: overview 68,314 B `a7ccab11…`, settings 62,127 B `6768423e…`, compact menu 50,847 B `0315fb3b…` | identical sizes and hashes |
| Refusal fixtures | 29/29 | 29/29 |
| SQLite in the running app | 3 gunicorn processes, none maps it; control passed | same |
| App image | `sha256:bccfda1063e94734a78bef553f2249acf23575bb3a26b7357c3b66a75b0d1640` | `sha256:71f555b90b55eb163a8cdcb3996e52be45da1371caf90c31254dea6817e13f46` |
| Preview candidate | `sha256:ab1fe168ba8ed638a153a9c2fa0feefbddb45605eb898f31c803ea7cae054f4b` | `sha256:46ffd8fd49230f2d4daf86a27aada0107c851ee3cce9e86b190b2df39134201a` |
| App gate (Grype DB 2026-12-19T06:18:18Z) | 0 fixable Critical/High, 0 without in-scope disposition | same |

CI workflow run 50491594232 (push; lint, types, pytest 590 + 1 skipped, schema, PostgreSQL
contention, DRF probe, fixtures 28/28 as the runner user) and PostgreSQL 19 comparison
50491594215 passed. Deploy run 50491594203 fails only on the two official-image gates (F-018,
unchanged). Extracted logs: `logs/run-a1ba543-amd64/`, `logs/run-a1ba543-arm64/`. Preview and
test-tooling evidence only: no route, Compose service or default is registered.
