# WP-002 pinned artifact, licence and provenance inventory

Scope: everything the v0.1 deployment pulls, builds or runs (COORD-20261214-PO-011, PO-012).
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

## Runtime images (pulled by digest; multi-arch index digests, amd64 and arm64)

| Component | Reference | Licence | Provenance | Role |
|---|---|---|---|---|
| Python base | `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` | PSF-2.0 (CPython); Debian packages per SBOM | Docker Official Image | base of the AEGIS app image |
| PostgreSQL | `postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` | PostgreSQL | Docker Official Image | `db` |
| Caddy | `caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | Apache-2.0 | Docker Official Image | `proxy` |
| BusyBox | `busybox:1.37@sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb` | GPL-2.0-only | Docker Official Image | `proxy-init` (`chown` only) |

## Image remediation candidates (not shipped; PO-014, DEC-054)

`deploy/candidates/image-remediation/` builds a PostgreSQL candidate and a Caddy candidate on top
of the pinned official images above. Their pins, package versions, locked Go module graph,
licence notices and source obligations are listed in
`docs/architecture/WP-002-image-remediation-proposal.md`. The bundle does not reference them. Their
dispositions are scoped to `aegis-candidate/<name>@inputs-sha256:<hash>` and never cover the
official images, or the reverse.

Current candidate pins (PO-001, DEC-056):
- PostgreSQL candidate: official PostgreSQL 18.7 image, with glibc `2.41-12+deb13u6` and OpenSSL
  `3.5.10-1~deb13u1` (Debian security snapshot `20261214T230000Z`), and gosu removed.
- Caddy candidate: Caddy v2.11.9 from upstream's verbatim `cmd/caddy/main.go` (Apache-2.0), built
  with Go 1.27.5. Module changes against the official binary: `golang.org/x/net` v0.65.0,
  `klauspost/compress` v1.21.0, x/crypto v0.61.0, x/sync v0.25.0, x/sys v0.51.0, x/term v0.49.0
  and x/text v0.45.0. Alpine packages: OpenSSL 3.5.10-r0, BusyBox 1.37.0-r32 and zlib 1.4-r0.
- Corresponding source: `caddy-candidate-source.tar.gz` (module download cache, rebuilt offline
  and byte-compared). Every GPL/LGPL package and runtime of a multi-image release is listed in
  `source-inventory.json` by the candidate suite.

Multi-image release candidates (`aegis-release/2`, DEC-055) carry these images as signed
archives. They are built on disposable runners only and are not distributed.

## AEGIS app image contents

| Component | Version | Licence | Source and pinning |
|---|---|---|---|
| Django | 6.1.4 | BSD-3-Clause | PyPI wheel, hash-locked in `backend/uv.lock` |
| asgiref | 3.13.0 | BSD-3-Clause | PyPI, hash-locked |
| sqlparse | 0.6.1 | BSD-3-Clause | PyPI, hash-locked |
| psycopg (pure Python implementation) | 3.3.10 | LGPL-3.0-only | PyPI, hash-locked; dynamically loads system libpq |
| gunicorn | 27.0.1 | MIT | PyPI, hash-locked |
| libpq5 | 17.12-0+deb13u1 | PostgreSQL | Debian trixie archive, version pinned in `deploy/image/libpq5.version` and held with `apt-mark hold`; its dependency closure is listed in the SBOM |
| AEGIS code, `aegisctl`, compose bundle | this revision | AGPL-3.0-only | this repository |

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
| actions/checkout, actions/upload-artifact | pinned to full commit SHAs in the workflows | MIT |

## Licence compatibility note

All runtime components are under licences compatible with distributing AEGIS as
AGPL-3.0-only: permissive (BSD, MIT, Apache-2.0, PostgreSQL, PSF) or LGPL-3.0 (psycopg, used as
an unmodified library). BusyBox (GPL-2.0-only) runs as a separate, unmodified container image
and is not combined with AEGIS code. This is a DEV inventory, not legal advice; the human owner
decides on release licensing (AGENTS.md section 6).
