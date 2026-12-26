# Third-party software inventory

| Field | Value |
|---|---|
| Owner | DEV ([AGENTS.md](../AGENTS.md) document ownership; assignment [COORD-20261222-PO-019](../project/AGENT_COORDINATION.md#coord-20261222-po-019--third-party-inventory-and-operator-documentation)) |
| Baseline revision | `a495f40a14dfc320d4b196248d747593d450247ed48a7d0be68f398c20591fdb` (DEV-066). Reconciled from the files linked in each section, not from memory. |
| Scope | Everything AEGIS ships, pulls at install time, requires on the host, or uses to build, test and scan |
| Generated detail | Lock files and SBOMs linked below are authoritative for versions and hashes; this file summarises them |

Scope classes used below:

- **Shipped**: inside the AEGIS app image or release bundle.
- **Pulled**: separate official images that `aegisctl` pulls by digest through Compose (DEC-057); not built or modified by AEGIS.
- **Host**: prerequisites the operator installs.
- **Dev/CI**: development, build, test and scanning only; never in the image or bundle.

## 1. Shipped: backend runtime (app image `/opt/venv`)

Source of truth: [`backend/uv.lock`](../backend/uv.lock) (hash-locked; the image installs `uv export --no-dev` with `--require-hashes`), closure list `RUNTIME` in [`backend/apidev/closure.py`](../backend/apidev/closure.py), licence texts in [`backend/THIRD-PARTY-NOTICES.txt`](../backend/THIRD-PARTY-NOTICES.txt) (shipped as `/app/THIRD-PARTY-NOTICES.txt`, checked against the installed distributions by `apidev.notices --check` in the image).

| Package | Version | Purpose | Licence | Notes |
|---|---|---|---|---|
| Django | 6.1.4 | Web framework | BSD-3-Clause | Direct |
| djangorestframework | 3.18.3 | REST API framework | BSD-3-Clause | Direct (DEC-027 D-03) |
| psycopg | 3.3.10 | PostgreSQL driver, pure Python | LGPL-3.0-only | Direct; loads the Debian `libpq5` below dynamically (ADR-005) |
| gunicorn | 27.0.1 | WSGI server | MIT | Direct (DEC-053) |
| cryptography | 51.0.1 | K1 key ring AES-256-GCM/HKDF | Apache-2.0 OR BSD-3-Clause | Direct since DEV-064 (DR-19, DEC-029); bundles OpenSSL (section 2) |
| cffi | 2.1.1 | C bindings for cryptography | MIT-0 | Transitive |
| pycparser | 3.12 | C parser for cffi | BSD-3-Clause | Transitive |
| asgiref | 3.14.0 | Django dependency | BSD-3-Clause | Transitive |
| sqlparse | 0.6.1 | Django dependency | BSD-3-Clause (metadata: "BSD License") | Transitive |

The development-only variant (`build-image.sh … binary`, never a release artifact) adds `psycopg-binary` at the same version.

## 2. Shipped: bundled native libraries and OS packages

| Component | Version | Where | Licence | Inventory |
|---|---|---|---|---|
| **OpenSSL in the cryptography wheel** | 4.1.1 (1 Dec 2026) | Linked statically into `cryptography/hazmat/bindings/_rust.abi3.so` | Apache-2.0 | Not catalogued by Syft. Recorded explicitly in `/app/k1.cdx.json` and merged into the image SBOM with a `cryptography -> openssl` dependency ([ADR-034 D4](adr/ADR-034-local-identity-enrolment-and-sessions.md), [k1-runtime evidence](architecture/wp-004-evidence/k1-runtime/README.md)). Patched only by a new cryptography release. Affected by CVE-2026-120664 (fixed upstream in 4.1.2, 26 Jan 2027) but **not matched by Grype**; no code path reaches its verifier ([F-076 evidence](architecture/wp-002-evidence/f076/README.md)). |
| **System OpenSSL (Debian libssl3t64)** | 3.5.10-1~deb13u1 | Base image; used by Python's `ssl` module | Apache-2.0 | Catalogued by Syft as Debian packages (`libssl3t64`, `openssl`, `openssl-provider-legacy`); patched by base image or Debian updates. CVE-2026-120664: scanner High, project Low (DEC-062), Debian fix postponed; dependants, verify callbacks and scan identifiers in the [F-076 evidence](architecture/wp-002-evidence/f076/README.md) |
| Base image `python:3.14-slim-trixie` | `@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` | Every app image layer below `/opt/venv` | PSF-2.0 (CPython) plus Debian package licences | Pinned in [`deploy/image/Dockerfile`](../deploy/image/Dockerfile). Full OS package list: base SBOM (`base-image.cdx.json`) generated per run in deploy suite section 90 |
| Debian `libpq5` | 17.12-0+deb13u1 | Installed on the base, `apt-mark hold` | PostgreSQL licence | [`deploy/image/libpq5.version`](../deploy/image/libpq5.version); pulls its Debian dependencies (Kerberos, SASL libraries) |
| Debian security updates | `login.defs`, `passwd` 1:4.17.5-0+deb13u1 | Installed over the base | Debian package licences | [`deploy/image/debian-updates.txt`](../deploy/image/debian-updates.txt) |

## 3. Shipped: frontend bundle (`/app/frontend`)

Source of truth: [`frontend/package-lock.json`](../frontend/package-lock.json); component record `/app/frontend.cdx.json` generated and verified by [`deploy/release/frontend-sbom.py`](../deploy/release/frontend-sbom.py); notices in the bundle's `THIRD-PARTY-NOTICES.txt` and `third-party-inventory.json`.

| Package | Version | Licence | Notes |
|---|---|---|---|
| react | 19.3.1 | MIT | Direct, bundled |
| react-dom | 19.3.1 | MIT | Direct, bundled |
| i18next | 27.2.13 | MIT | Direct, bundled |
| react-i18next | 18.0.3 | MIT | Direct, bundled |
| scheduler | 0.28.0 | MIT | Transitive (react-dom), bundled |

The lock marks 9 packages non-development. Four of them are not in the bundle: `@types/react`, `csstype` and `typescript` (type-only peer metadata) and `html-parse-stringify` (eliminated by the bundler). The bundle verification (F-037/F-039) is what decides the shipped set. No Node.js runtime is shipped.

DEC-083 candidate (DEV-101): the disposable candidate shell (`frontend/scripts/build-identity-candidate.mjs`) is built from the same lock file with the installed Vite and React plugin and bundles exactly the packages above; it is packed only into the disposable candidate image of the deployment suite (`deploy/candidate/`), never into the product image or a release. The candidate image adds the repository's own `backend/identity` and `backend/apidev` packages to the product image; their runtime dependencies (K1 `cryptography`) are already in section 1. No dependency was added, upgraded or removed. DEV-102 (DEC-084): no dependency, image or pin changed; `deploy/security/applicability-probe.py` uses the standard library only and the section 88 candidate scan uses the already pinned Syft, Grype and base image.

DEV-103 (DEC-085): the product image now ships the repository's own `backend/identity` package at `/app/src/identity` and the identity shell in the normal frontend build (`frontend/dist`); the DEC-083 candidate build and `deploy/candidate/` are removed. Python lock (`backend/uv.lock`), npm lock, image pins and base image are unchanged: identity's runtime dependency (K1 `cryptography`) was already in section 1 and the frontend bundles exactly the packages above. The section 88 upgrade source is the accepted pre-integration product built from `4b7d1b2` with its own unchanged locks.

## 4. Pulled: official runtime images (not built by AEGIS)

Pinned in [`deploy/bundle/compose.yaml`](../deploy/bundle/compose.yaml); pulled by digest through Compose with `pull_policy: never` plus `aegisctl` preflight pulls (DEC-057, F-021). Scanned per architecture in deploy suite section 90.

| Image | Digest | Role | Licence | Known state |
|---|---|---|---|---|
| `docker.io/library/postgres:18-trixie` | `sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` | Database | PostgreSQL licence plus Debian packages | Fails the SEC-009 gate (F-018, WP-075) |
| `docker.io/library/caddy:2` | `sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | Reverse proxy, TLS | Apache-2.0 plus Alpine packages | Fails the SEC-009 gate (F-018, WP-075) |
| `docker.io/library/busybox:1.37` | `sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` | One-shot proxy-init | GPL-2.0 | Passes the gate |

## 5. Host prerequisites

From [`docs/installation/deployment.md` section 1](installation/deployment.md#1-supported-platforms-and-preconditions): Docker Engine 27+ with Compose v2 and BuildKit; Python 3.9.17+/3.10.12+/3.11.4+/3.12+ for `aegisctl` (standard library only); OpenSSH `ssh-keygen` 8.1+ for release signature verification; `openssl` CLI only for `aegisctl relay-credentials`. None is shipped by AEGIS.

## 6. Development, build, test and CI (never shipped)

| Tool | Version / pin | Purpose | Source |
|---|---|---|---|
| uv | 0.13.15 (hash-locked) | Lock, sync, export | [`.github/ci-tools/requirements.txt`](../.github/ci-tools/requirements.txt), `backend/pyproject.toml` `required-version` |
| Python dev group | 66 packages beyond the runtime | pytest 9.2.0, pytest-django 4.14.0, ruff 0.17.7, mypy 2.4.1, django-stubs 6.1.3, djangorestframework-stubs 3.18.2, pip-audit 2.10.1, cyclonedx-bom 9.0.2, openapi-spec-validator 0.9.0, openapi-schema-validator 0.9.0, pyyaml 6.0.5, types-pyyaml, drf-spectacular 0.30.0 and their transitive packages | `backend/uv.lock` (dev group); licences mostly MIT, Apache-2.0, BSD; `certifi` and `pathspec` MPL-2.0 |
| K1 test environment | cryptography 51.0.1, cffi 2.1.1, pycparser 3.12 (DR-19 hashes) | Identity tests | [`backend/identity_tests/k1-requirements.txt`](../backend/identity_tests/k1-requirements.txt) |
| Node.js / npm | 26.15.0 (SHA-256 checked) / 11.21.3 | Frontend build and tests | `.github/workflows/ci.yml`, `frontend/package.json` `engines` |
| Frontend dev packages | 237 locked packages (Vite 8.4.4, Vitest 5.1.2, TypeScript 6.0.3, ESLint 10.17.0, typescript-eslint 8.76.0, jsdom 31.3.0, Testing Library) | Build, lint, tests | `frontend/package-lock.json`; licences mostly MIT, also Apache-2.0, MPL-2.0, ISC, BSD, BlueOak-1.0.0, CC-BY-4.0 (data) |
| Playwright | 1.66.1 (playwright, playwright-core) | Screenshot checks in suite section 38; same-origin identity check in section 88 (DEV-095) | [`deploy/tests/browser/package-lock.json`](../deploy/tests/browser/package-lock.json) |
| Chrome Headless Shell | 161.0.8219.4 (SHA-256 per architecture) | Browser for Playwright | [`deploy/tests/browser/chromium.lock`](../deploy/tests/browser/chromium.lock) |
| Syft | `anchore/syft@sha256:e97e20b6…` | SBOM generation | [`deploy/security/scanners.env`](../deploy/security/scanners.env) |
| Grype | `anchore/grype@sha256:66158370…` (database downloaded per run; date in each report) | Vulnerability scan | same |
| gitleaks | 8.30.1 (SHA-256 checked) | Secret scan | `.github/workflows/ci.yml` |
| ShellCheck | Runner-provided (version printed in CI) | Shell lint | `.github/workflows/ci.yml` |
| GitHub Actions | `actions/checkout@d23441a4…`, `actions/setup-python@6d4fd22b…`, `actions/upload-artifact@cf430e03…` (commit pins) | CI | `.github/workflows/*.yml` |
| Test images | `nginx:1.29-alpine@sha256:56168782…` (fixture backend); `postgres:18-trixie@sha256:64c8b0d3…` (database-pin fixture); `postgres:19-trixie@sha256:ffa9a690…` (major comparison) | Deployment fixtures | `deploy/tests/run-deployment-tests.sh`, `deploy/tests/build-fixture-releases.sh`, `.github/workflows/postgres-major-comparison.yml` |
| **Selected, not installed** (age approved by the human owner as the backup encryption dependency, COORD-20261223-PO-004; DEV-069 evaluation kept as history) | age v1.4.0 release binaries for linux/amd64 and linux/arm64 (archive SHA-256 `63d2f666…`, `2d6f8a8c…`), BSD-3-Clause; Go modules edwards25519 v1.2.0, hpke v0.4.0, nistec v0.0.4, x/crypto v0.55.0, x/sys v0.47.0, x/term v0.45.0, BSD-3-Clause; `sigsum-verify` v0.13.1 (provenance check) | Test use only: downloaded by the WP-009 CI step at the pinned SHA-256 (COORD-20261226-PO-042); not committed, not in any image, lock, release bundle or host prerequisite | [`docs/architecture/wp-009-evidence/e1-age/`](architecture/wp-009-evidence/e1-age/README.md) (historical evaluation); selection versus installation, delivery comparison (DEV recommends a verified host binary in the signed release bundle), reader policy and acceptance plan: [WP-009 discovery section 4.4.1](architecture/WP-009-backup-discovery.md#441-d3-decided-age-selected-not-installed-coord-20261223-po-004-dev-079). Pin chosen under DEC-056 at implementation; this row moves to shipped software only when installed |

## 7. SBOMs, scans and notices

- App image SBOM (Syft), K1-merged SBOM (`app-k1.cdx.json`), candidate SBOM with the frontend fragment (`app-candidate.cdx.json`) and raw Grype reports are produced per architecture by deploy suite section 90 and uploaded as the run's `deploy-logs-*` artifacts. Example: [deploy run 51098567110](https://github.com/Patgart/AEGIS/actions/runs/51098567110) at `c352f89`.
- Backend CycloneDX SBOM (`cyclonedx-bom`) and `pip-audit` run in CI (`backend checks`).
- Gate policy and dispositions: [`deploy/security/check-scan.py`](../deploy/security/check-scan.py), [`vulnerability-dispositions.json`](../deploy/security/vulnerability-dispositions.json).

## 8. Gaps and discrepancies

- G-1: no SBOM is committed or signed with a release yet; per-run SBOMs live in CI artifacts with limited retention. Signed release SBOMs are WP-010.
- G-2: the base image's OS packages are listed only in the generated base SBOM, not here.
- G-3: the metadata licence parser reports `boolean-py` and `license-expression` (dev only, via cyclonedx-bom) as UNKNOWN. Investigated in DEV-070 from the locked wheels (hashes checked): `boolean-py` 5.0 is BSD-2-Clause (declared and shipped text); `license-expression` 30.4.4 is Apache-2.0 with a NOTICE and bundles a public-domain module and CC-BY-4.0 licence-index data. UNKNOWN comes from the missing `License-Expression` field and classifiers. Evidence: [WP-010 index section 4.5](architecture/WP-010-foundation-evidence-index.md#45-third-party-inventory-gaps-g-1-to-g-7). Accepted by the PO for these two locked development wheels only (DEC-056, revision `764854d`); the parser limitation, the licence and NOTICE texts and the bundled-data obligations are kept; this is no redistribution clearance and does not change the AEGIS licence.
- G-4: transitive licences of the 237 frontend development packages are summarised from the lock file's `license` fields and not individually reviewed (never shipped).
- G-5: host prerequisites are version floors, not pins; the operator's Docker, Python and OpenSSH builds are outside AEGIS's inventory.
- G-6: the two official runtime images fail the SEC-009 gate (F-018); they are listed here as pulled, not as accepted.
- G-7: the app image fails its SEC-009 scan gate on CVE-2026-120664 (Debian OpenSSL 3.5.10, scanner High, project Low under DEC-062, F-076 open); no disposition, no fixed package yet. The bundled OpenSSL 4.1.1 is affected by the same advisory but is not matched by the scanner: a known scanner miss, recorded in the [F-076 evidence](architecture/wp-002-evidence/f076/README.md) section 5. DEC-063 keeps both gates failing, declines an image-scoped disposition (R5), defers removing the CLI (R4) and prefers the Debian fix or a fixed base (R1/R2) plus a fixed wheel (R3). Reconciled at `bcf365b` (deploy run 51328051146, DEV-083): unchanged on both platforms; on 2026-12-23 Debian still postpones the fix and cryptography 51.0.1 is the newest release, so no pin can change yet ([F-076 section 8.1](architecture/wp-002-evidence/f076/README.md), [dev-083.md](architecture/deploy-accounting/dev-083.md)).
- G-7 addendum (DEV-089, COORD-20261224-PO-006): CVE-2026-144715 in Debian `krb5` (`libgssapi-krb5-2`, `libk5crypto3`, `libkrb5-3`, `libkrb5support0` 1.21.3-5+deb13u2; scanner Unknown, no Debian fix) is matched in the app image (libpq dependencies) and the official PostgreSQL image. In PostgreSQL the Kerberos code is reachable before authentication from the internal `backend` network. Below the SEC-009 gate, no disposition, not dismissed; triage and retest triggers in the [WP-010 index](architecture/WP-010-foundation-evidence-index.md) section 4.5.

## 9. Operator-facing impact (for the PO's install and upgrade guide)

- Since DEV-064 the app image contains a second OpenSSL (4.1.1, inside the cryptography wheel) that Debian updates do not patch; it is listed in `/app/k1.cdx.json`. No operator action, configuration or migration is needed; nothing in the running app uses it yet.
- Rollback: installing the previous release removes it; no database change depends on it.
