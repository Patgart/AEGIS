# F-018 image remediation study (disposable)

COORD-20261214-PO-013 authorises a bounded fallback comparison with disposable evidence for a
minimal derived build, in case the official PostgreSQL 18/Trixie and Caddy 2 images stay
unsuitable. **This is not a product build.** The bundle (`deploy/bundle/compose.yaml`) keeps the
official images, nothing here is published, and adopting a derived image needs a separate
PO-reviewed decision covering maintenance, licences, signing, storage compatibility and operator
impact.

| File | Purpose |
|---|---|
| `postgres.Dockerfile` | Official image + Debian security updates for glibc and OpenSSL; `gosu` removed (AEGIS runs the database as uid 999, so the entrypoint never calls it) |
| `caddy.Dockerfile` | Caddy v2.11.9 (the version in the official image) rebuilt with `golang.org/x/net` v0.62.0 and `github.com/klauspost/compress` v1.20.2, on the official image with `apk upgrade` |
| `run-study.sh` | Builds both, SBOM and Grype scan of official and derived images, comparison, smoke tests |
| `compare.py` | Fails if the derived image has a fixable Critical/High or a Critical/High the official image lacks |

Run by `.github/workflows/image-remediation-study.yml` on discarded hosted runners (amd64 and
arm64). Locally: `AEGIS_TEST_DISPOSABLE=1 bash run-study.sh <new-work-dir> <new-log-dir>` on a
disposable Docker host with access to Docker Hub, the Debian and Alpine archives and the Go
module proxy.

Known limits: the derived builds track the archives and module proxy at build time (`apt-get` and
`apk upgrade` are not pinned to a snapshot), and the Go toolchain is newer than upstream's. A
product version would need pinned package versions or snapshots, a rebuild cadence, provenance
records and signing.
