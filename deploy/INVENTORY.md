# WP-002 pinned artifact, licence and provenance inventory

Scope: everything the v0.1 deployment pulls, builds or runs (COORD-20261214-PO-011, PO-012,
COORD-20261216-PO-001).
The `deploy` workflow produces, in every run and for each architecture, a package-level SBOM
(CycloneDX and table, Syft) and a raw Grype report for every deployed image: the AEGIS app image
(`app-image.*`) and the pinned PostgreSQL, Caddy and BusyBox images (`image-db.*`,
`image-proxy.*`, `image-proxy-init.*`), each scanned by its pinned digest. They are in the run's
`deploy-logs-<runner>` artifact and printed in the job log. Vulnerability dispositions are scoped
to vulnerability, package, package version, artifact and platform
(`deploy/security/vulnerability-dispositions.json`). The app image is rebuilt per candidate, so its
dispositions are scoped either to the pinned base image (`aegis-app/base=<ref>`; the gate requires
the component, by name, version and type, to be in the SBOM of that base, `base-image.cdx.json`)
or to the pinned libpq5 layer (`aegis-app/libpq5=<version>`; the component must not be in the base).
A disposition never covers another package version, artifact, platform or layer.
Licence identifiers below are the upstream projects' declared licences; the SBOM lists the
licence metadata of every installed Debian and Python package.

## Runtime images (DEC-057: pulled by `aegisctl` from Docker Hub by digest; not in the release)

The signed release contains only the AEGIS app image and the deployment bundle. The bundle pins
each third-party runtime image as a fully qualified official Docker Hub reference by its
multi-architecture index digest (amd64 and arm64); a missing pin is pulled by Docker Compose
(`docker compose pull --policy missing <service>`, aegisctl preflight) and any other image is
refused. Digests observed and surveyed on 2026-12-16 (workflow `official-images`).

| Component | Reference | Licence | Provenance | Role |
|---|---|---|---|---|
| Python base | `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` | PSF-2.0 (CPython); Debian packages per SBOM | Docker Official Image | base of the AEGIS app image (build time) |
| PostgreSQL 18.7 | `docker.io/library/postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` | PostgreSQL | Docker Official Image | `db` |
| Caddy v2.11.9 | `docker.io/library/caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | Apache-2.0 | Docker Official Image | `proxy` |
| BusyBox 1.37.0 | `docker.io/library/busybox:1.37@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` | GPL-2.0-only | Docker Official Image | `proxy-init` (`chown` only) |

Retained older versions (DEC-056: reason, selected version, review trigger):
- **PostgreSQL 18 instead of 19.0.** 19.0 is the latest stable major. 18.7 stays the development
  and recovery baseline (PO, COORD-20261216-PO-001); 19 cannot use an 18 data directory, so a
  change needs a supported migration or restore path and PO review. The 19 images have the same
  scan result as 18 (see below). Trigger: PO decision on the major version, or a 19 image that
  passes the gate while no 18 image does.
- **BusyBox 1.37.0 instead of 1.38.0.** Every official 1.38 variant (default, glibc, musl,
  uclibc) has three High findings without a fix or an approved disposition (CVE-2026-38753,
  CVE-2026-38754, CVE-2026-38755); 1.37 passes the gate. Trigger: a 1.38 build without those
  findings, or PO-reviewed dispositions for them.

Gate status (SEC-009): no official PostgreSQL image (18 or 19; trixie, bookworm or alpine) and no
official Caddy image passes. All carry fixable Critical/High findings: PostgreSQL in the bundled
`gosu` binary (Go 1.24.6 standard library, 38) and the `shadow` packages (2); Caddy in OpenSSL,
BusyBox and zlib packages and in Go modules and standard library of the `caddy` binary (30).
These remain the F-018 acceptance blocker; no exception is requested.

## AEGIS app image contents

| Component | Version | Licence | Source and pinning |
|---|---|---|---|
| Django | 6.1.4 | BSD-3-Clause | PyPI wheel, hash-locked in `backend/uv.lock` |
| asgiref | 3.14.0 | BSD-3-Clause | PyPI, hash-locked |
| djangorestframework | 3.18.3 | BSD-3-Clause | PyPI wheel, hash-locked; API v1 runtime (WP-003, PO-003/PO-004). The schema generator drf-spectacular is in the development group and is not installed in the image |
| sqlparse | 0.6.1 | BSD-3-Clause | PyPI, hash-locked |
| psycopg (pure Python implementation) | 3.3.10 | LGPL-3.0-only | PyPI, hash-locked; dynamically loads system libpq |
| gunicorn | 27.0.1 | MIT | PyPI, hash-locked |
| libpq5 | 17.12-0+deb13u1 | PostgreSQL | Debian trixie archive, version pinned in `deploy/image/libpq5.version` and held with `apt-mark hold`; its dependency closure is listed in the SBOM |
| login.defs, passwd (shadow security update) | 1:4.17.5-0+deb13u1 | GPL-2.0-or-later / BSD-3-Clause (Debian `shadow`) | Debian trixie archive, pinned in `deploy/image/debian-updates.txt` and held; fixes CVE-2026-150246 in the base image's 1:4.17.4-2 |
| Frontend static build (`/app/frontend`; development candidate, COORD-20261219-PO-002) | this revision | AGPL-3.0-only (AEGIS code); bundled i18next 27.2.13, react 19.3.1, react-dom 19.3.1, react-i18next 18.0.3, scheduler 0.28.0 (all MIT) | `npm ci && npm run build` from `frontend/package-lock.json` with the hash-verified Node.js 26.15.0 tarball (build host only; no Node.js in the image). The build writes its own `THIRD-PARTY-NOTICES.txt` and `third-party-inventory.json`, shipped beside it and checked in suite section 38. A CycloneDX 1.6 fragment of the five bundled packages (lock-reconciled; F-037) ships as `/app/frontend.cdx.json` and is merged into the scanned app SBOM in section 90 |
| AEGIS code, `aegisctl`, compose bundle (with `aegis_edge.py`, a copy of `backend/identity/edge.py`, and the Caddy `trust-*.caddy` snippets since DEV-089) | this revision | AGPL-3.0-only | this repository |

Wheels are downloaded on the build host with `pip download --require-hashes` for the target
architecture and installed with `--no-index --require-hashes --no-deps`; pip is removed from the
final image. Development variant only (never a release): `psycopg-binary` 3.3.10 (LGPL-3.0-only,
bundles its own libpq and OpenSSL), used where the Debian archive is unreachable; releases built
from it carry `"development": true` and are refused by `build-release.sh` without `--development`.

## Host tools (operator-provided, not shipped)

Docker Engine with Compose v2, Python 3 (`aegisctl`, standard library only), OpenSSH
`ssh-keygen` (release signatures), OpenSSL (relay credentials).

## Build and CI-only tools (not shipped)

| Tool | Reference | Licence |
|---|---|---|
| uv | 0.13.15, hash-locked in `.github/ci-tools/requirements.txt` | Apache-2.0 OR MIT |
| Syft | `anchore/syft@sha256:e97e20b6e6d1699c60296b66ab337941724f9bd06ac279d893eda89601fc4b2a` | Apache-2.0 |
| Grype | `anchore/grype@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c` | Apache-2.0 |
| nginx (relay-mode test fixture) | `nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de` | BSD-2-Clause |
| Caddy as local ACME test CA | same digest as the runtime Caddy image | Apache-2.0 |
| PostgreSQL 18 previous build (database-pin test fixture `fdbpin`) | `docker.io/library/postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` | PostgreSQL |
| actions/checkout, actions/upload-artifact | pinned to full commit SHAs in the workflows | MIT |

## Licence compatibility note

All runtime components are under licences compatible with distributing AEGIS as
AGPL-3.0-only: permissive (BSD, MIT, Apache-2.0, PostgreSQL, PSF) or LGPL-3.0 (psycopg, used as
an unmodified library). BusyBox (GPL-2.0-only) runs as a separate, unmodified container image
and is not combined with AEGIS code. Under DEC-057 AEGIS does not redistribute the PostgreSQL,
Caddy or BusyBox images: the operator's Docker pulls them from their official repository, which
provides their source and notices. This is a DEV inventory, not legal advice; the human owner
decides on release licensing (AGENTS.md section 6).
