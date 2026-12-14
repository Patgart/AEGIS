# WP-002 image remediation candidate and adoption proposal (PO-014, DEC-054)

Status: **candidate for PO review. Not adopted.** The product bundle (`deploy/bundle/compose.yaml`)
still pins the official PostgreSQL and Caddy images. Nothing has been pushed to a registry or
published. Adopting the candidates needs a separate PO decision. That decision should also cover
the open distribution question in section 6.

Assignment: COORD-20261214-PO-014 approved option B (F-018) for candidate engineering only, with
Caddy first. The PO prefers a patched official image wherever one passes the gate.

## 1. Why

The pinned official images fail the SEC-009 gate with fixable Critical/High findings.

- **`postgres:18-trixie@sha256:64c8b0d3…`:** 70 fixable, all in Debian glibc and OpenSSL
  packages that have trixie-security updates. The image also contains gosu, which is built with
  an older Go.
- **`caddy:2@sha256:ba5419d5…`:** 24 fixable, in the Go modules `golang.org/x/net` and
  `klauspost/compress` and in the Alpine packages OpenSSL, BusyBox and zlib.

On 2026-12-14 at 23:10Z, upstream had not published a patched build of either image:

- Caddy v2.11.9 is the newest release, and the `caddy:2` tag still pointed at the pinned digest.
- PostgreSQL 18 has no newer image than the pinned build.

`build-candidates.sh` records the current upstream tag digest on every run. A moved tag is the
first update trigger (section 7).

## 2. What the candidates are

The candidates are in `deploy/candidates/image-remediation/`. Each candidate is the official image
with only the changes needed to clear its fixable findings.

| | PostgreSQL candidate | Caddy candidate |
|---|---|---|
| Runtime base | `postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` (unchanged entry point, PostgreSQL build, paths, defaults) | `caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` (unchanged user, paths, defaults) |
| Build image | none | `golang:1.27.5-trixie@sha256:0927a69e8e51ee2a7c8a9eebd81faf0dc9b363f3192a7e84f8c9b41635565f3c` |
| Package changes | Exact versions: libc6, libc-bin, libc-l10n, locales `2.41-12+deb13u6`; libssl3t64, openssl, openssl-provider-legacy `3.5.10-1~deb13u1`. Read only from `snapshot.debian.org/archive/debian-security/20261214T230000Z` (trixie-security). | Exact versions: libssl3, libcrypto3 `3.5.10-r0`; busybox, busybox-binsh, ssl_client `1.37.0-r32`; zlib `1.4-r0`. |
| Binary changes | `/usr/local/bin/gosu` removed | `/usr/bin/caddy` rebuilt: Caddy v2.11.9 standard distribution (same module list as the official binary, checked on every build). Locked graph in `caddy/go.mod` and `caddy/go.sum`; `-mod=readonly`, `go mod verify`, `CGO_ENABLED=0`, `-trimpath`. |
| Recorded in image | `/usr/share/aegis-candidate/postgres/` (snapshot URL, SHA-256 of every installed .deb) | `/usr/share/aegis-candidate/caddy/` (`go version -m` build information, go.mod, go.sum, main.go, installed apk list); `/usr/share/licenses/aegis-caddy-candidate/` (module licence files) |

**Go module changes.** These are the differences from the module graph that upstream's v2.11.9
`go.mod` selects:

- `golang.org/x/net` goes from v0.60.0 to v0.62.0.
- `klauspost/compress` goes from v1.20.1 to v1.20.2.
- x/net v0.62.0 raises these minimum versions:
  - x/crypto to v0.58.0
  - x/sync to v0.24.0
  - x/sys to v0.49.0
  - x/term to v0.47.0
  - x/text to v0.43.0

Nothing else changes.

**Reproducibility.**

- *Inputs.* Each base and build image is pinned by its digest inside the Dockerfile, and every
  package is pinned to an exact version. Debian packages come from a fixed snapshot. apt checks
  the archive signature and each package's SHA-256 from the signed index. Go modules are checked
  against `go.sum` and the Go checksum database.
- *Outputs.* The images are not bit-for-bit reproducible, because package installation
  timestamps differ between builds. For that reason:
  - vulnerability dispositions are scoped to the **inputs hash**
    (`aegis-candidate/<name>@inputs-sha256:<hash>`, the SHA-256 over the files in `<name>/`) and
    to the platform;
  - every scan report records the real local image ID it scanned.
- *Failure behaviour.* Alpine keeps only the newest build of each package in a branch. Once one of
  the pinned Alpine versions is superseded, the Caddy build fails; it does not drift to the new
  version. That failure is an update trigger (section 7).

**Provenance.** `build-candidates.sh` writes `provenance.txt` on every run for its architecture.
It records:

- the inputs hashes and each input file's SHA-256;
- for each pinned image: the index digest, the platform image on that architecture, the per-platform
  manifest digests and the current upstream tag digest;
- the package differences from the official image, with the Debian source package and version;
- the `go version -m` output;
- the licence index;
- the gosu check;
- the image IDs and sizes.

The candidate workflow uploads this file together with the SBOMs, the raw Grype reports and the
Caddy source archive.

## 3. Evidence required by PO-014 and where it is produced

Workflow: `.github/workflows/image-candidate.yml`. It runs the complete WP-002 suite with
`AEGIS_TEST_IMAGE_CANDIDATE=1` on amd64 and arm64, with system libpq, IPv6 and scans. Each
architecture is a separate job and gets its own result.

| PO-014 requirement | Suite section |
|---|---|
| Real official-to-candidate PostgreSQL upgrade | 20: product release installed on the official images; a storage baseline is written. 25: `update f1`, whose bundle pins both candidates; checks that the running images are the candidates. |
| Rollback, or verified restore | 65: the backup taken under the official image is restored into a new database on the candidate and passes the recovery gate. 68: `update fdbpin` pins the **official** PostgreSQL image again (rollback), then `update fpartialfix` returns to the candidate; data is checked at each step. |
| Writes preserved after interruption | 50, 55, 65 and 68: SIGKILL at each finalization point, a write after start, then `resolve`; the write is still there. Database images are the candidates, and the official image in 68. |
| Storage, checksum and collation checks | 20, 25 and 68 (`storage_*`):<br>- data checksums stay on;<br>- server build, `datlocprovider`, `datcollate`, `datctype` and `datcollversion` are identical to the official baseline;<br>- recorded collation version equals the actual version for every database;<br>- amcheck `bt_index_parent_check` (heapallindexed, rootdescend) passes on a collation-sensitive index of 20,000 rows, and `verify_heapam` finds nothing;<br>- zero checksum failures. |
| Integrated and relay TLS with the actual Caddy candidate | 25 (integrated, operator certificate), 70 (relay, mTLS from the operator proxy), 75 (internal CA), 80 (ACME against a local CA; `caddy adapt` with the candidate). Each checks that the proxy container runs the candidate. |
| Four image scans | 90: app, PostgreSQL candidate, Caddy candidate and BusyBox are gated. The official PostgreSQL and Caddy images are scanned for comparison only, and `compare.py` lists every Critical/High finding the candidate has that the official image lacks. |
| Scope refusal regressions | 90: the app-scope tests; the same version, artifact and platform refusals for a candidate disposition; and official-image dispositions do **not** cover either candidate (`out of scope … artifact=postgres:18…` and `caddy:2…`). |
| gosu removal compatibility | 10 and 85 (see section 8). |
| Compact per-scenario logs | One log per section, plus `summary.txt` with the ok, mismatch and info counts per section. |

**Evidence at `1ab6570`.** [image-candidate run 49419073202](https://github.com/Patgart/AEGIS/actions/runs/49419073202)
passed on both architectures:

- amd64 job 152114381736 and arm64 job 152114381363 each matched all 414 checked steps.
- Both candidate scans had 0 fixable and 0 undisposed findings.
- Storage settings were identical after every database image change, amcheck was clean, and there
  were 0 checksum failures.
- The full results, with candidate image IDs, are in COORD-20261214-DEV-013.

**F-015.** Section 68 repeats the database-pin finalization with the real replacement image:
finalization runs from the candidate to the official image, then back to the candidate. Data is
verified on both sides of the rollback.

**F-016.** Each architecture has its own job and log set.

**F-017.** Each candidate report is bound to the real candidate image ID and to the inputs-hash
artifact. The app image's libpq closure is unchanged by this work and is still checked by the
`aegis-app/libpq5=` scope.

## 4. Remaining gated findings and dispositions

The candidates have no fixable Critical/High findings. That is the study result (run
49407100088) and is confirmed per run by the gate. The remaining findings have explicit
dispositions in `deploy/security/vulnerability-dispositions.json`, scoped to the candidate
artifacts:

**PostgreSQL candidate: 91 (1 Critical, 90 High).**
- These are the official image's not-fixable findings, inherited unchanged.
- Exception: the two glibc findings CVE-2026-146837 and CVE-2026-146838. They are not fixed in
  `2.41-12+deb13u6`, so their dispositions move to that version, for 4 packages each.
- The compensating controls are the same as for the official image, except that gosu is now
  removed.

**Caddy candidate: 1 High.**
- GHSA-mgcc-cww5-fp2q in `go-jose/go-jose/v3` v3.0.5. No fixed v3 release exists.
- The applicability is unchanged: no handler parses client-supplied JWKs.

All of these are DEV assessments for PO review, not risk acceptances. The official-image
dispositions stay as they are, and the tests show that they do not cover the candidates.

## 5. Licences and source obligations

| Component | Licence | Obligation | How it is met |
|---|---|---|---|
| Caddy and its Go modules (161 modules) | Apache-2.0 (Caddy) and the modules' own licences (BSD, MIT, Apache-2.0, MPL-2.0 and others) | Keep notices; for MPL-2.0 files, make the source available | Every linked module's LICENSE, COPYING and NOTICE files and the Go licence are in the image under `/usr/share/licenses/aegis-caddy-candidate/`, with `INDEX.txt`. Modules without such a file in their own directory are listed in `MISSING.txt` and in the provenance. `caddy-candidate-source.tar.gz` (go.mod, go.sum, main.go, vendored module sources) is built with `--target source` and uploaded with its SHA-256. |
| `caddy/main.go` | Apache-2.0 | none beyond the above | It is the upstream entry point (blank import of the standard modules). It carries Apache-2.0 so that the proxy binary keeps Caddy's licence terms rather than becoming an AGPL combined work. |
| glibc (libc6, libc-bin, libc-l10n, locales) | LGPL-2.1-or-later (with GPL parts in tools) | Corresponding source on request or alongside | Debian `copyright` files stay in the image (`/usr/share/doc/<pkg>/copyright`). The exact source package and version are recorded (`source=glibc/2.41-12+deb13u6`). The source is on snapshot.debian.org at the same timestamp. |
| OpenSSL 3.5.10 (Debian and Alpine) | Apache-2.0 | Notices | Package copyright files and the SBOM licence fields |
| BusyBox 1.37.0-r32 (Alpine, in the Caddy image) | GPL-2.0-only | Corresponding source | The Alpine aports source and version are recorded in the SBOM. When distributing, ship or offer the matching aports source tarball. The same obligation already applies to the official `busybox` image used by `proxy-init`. |
| zlib 1.4 | Zlib | Notices | Package metadata |
| Unchanged layers of the official images | as in `deploy/INVENTORY.md` | unchanged | unchanged |

Distributing candidate images (section 6) makes AEGIS the distributor of these binaries. The
source offers for glibc and BusyBox then become AEGIS's responsibility. They are not covered by
Docker Official Images any more.

## 6. Signing, operator trust path, registry and offline use

Today the release manifest signs only the app image and the bundle. The database and proxy images
are trusted through their digests, which are pinned in the signed bundle and pulled from Docker
Hub. A candidate has no upstream registry, so adoption needs one of the following.

- **A (recommended): ship the candidate images inside the signed release.** Store them as
  additional archives next to `image.tar`. Their content digests go into `release.json` the same
  way as the app image (`image.ids`). `aegisctl release-add` verifies and loads only its staged
  copies, as it does for the app image (F-016). The bundle refers to the verified image IDs.
  - Offline and air-gapped installations need no registry.
  - The operator's trust path stays one signature (`aegis-release` namespace, `allowed_signers`).
  - Cost: larger releases (about 160 MB more), and an `aegisctl`/manifest format change that the
    PO has to review.
- **B: push the candidates to a registry under AEGIS control.** For example GHCR, pinned by
  digest in the bundle.
  - Needs publication authority, a registry account and retention rules.
  - Offline operators must mirror the images.
  - The trust path still runs through the signed bundle digest.

This revision implements neither. The candidates exist only on the runner that builds them, and
fixture bundles refer to them by local image ID. Both A and B change what is distributed, so they
need PO approval, and B also needs the human owner's approval.

## 7. Maintenance ownership and update triggers

- **Owner.** DEV maintains the candidate inputs. PO approval is needed for any change that reaches
  a release. The candidate is a temporary bridge, not a fork.
- **Triggers.** Act on whichever comes first:
  1. An upstream tag moves (recorded on every build). Rescan the new official image; if it passes
     the gate, return to it (section 9).
  2. A new fixable Critical/High finding in a candidate. The candidate gate fails; raise the pin.
  3. A pinned Alpine version is superseded. The Caddy build fails; raise the pin.
  4. A Debian security update for a package in the candidate. The snapshot timestamp and versions
     must be raised; the scan shows the finding as fixable.
  5. A new Caddy release, or a PostgreSQL 18 minor release. Rebuild on the new official image.
  6. Go toolchain security releases. Raise the `golang` digest.
- **Mechanics.** Every input change changes the inputs hash. The candidate dispositions then stop
  matching (they show as stale or missing), so the dispositions are reviewed again on every
  change. Nothing carries over silently.
- **Cadence.** Without a trigger, rebuild and rescan at least weekly, plus on every release
  candidate.

## 8. gosu removal compatibility

- The official entry point calls gosu only when it starts as root
  (`docker-entrypoint.sh:343`, `exec gosu postgres "$BASH_SOURCE" "$@"`), and nowhere else.
- AEGIS runs the database as `999:999`, and the suite's container inspection fails on a root
  database container.
- Suite section 10 checks three things:
  - gosu is absent from the candidate;
  - started as root, the candidate **fails closed** (`gosu: not found`, non-zero exit) instead of
    running PostgreSQL as root;
  - `postgres` runs as 999.
- Section 85 initialises a new data directory on the candidate as 999 (IPv6 installation).
  Sections 20 to 68 run an existing official data directory under the candidate.
- Consequence: an operator who removes `user: "999:999"` gets a database that does not start, not
  a root database. This is documented, not supported.

## 9. Storage compatibility and the return path to an official image

- **Compatibility.**
  - Same PostgreSQL major version and build: the candidate's server binaries are the official
    image's.
  - Same data directory layout.
  - Same glibc upstream release (2.41). deb13u6 is a Debian security update on the same upstream
    collation data, so `datcollversion` is unchanged and indexes stay valid. Sections 25 and 68
    check this with amcheck.
  - No dump or restore, and no `pg_upgrade`, in either direction.
- **Return path.** When a patched official image passes the gate:
  1. Pin it in the bundle.
  2. Remove the candidate artifacts and their dispositions.
  3. Ship a normal release; `aegisctl update` replaces the database container and keeps the volume.
  - Before that, check that the official image's glibc is at least `2.41-12+deb13u6`. If it is
    older, rebuild collation-dependent indexes (`REINDEX`), because a collation version can only
    be compatible going forward.
  - Section 68 tests exactly this move, from the candidate back to the pinned official image, with
    data and storage checks.
  - Caddy keeps its state in `/data`, and the format is unchanged, so its return path is only the
    pin.

## 10. Limitations

- The DEV container cannot reach snapshot.debian.org or the Alpine CDN, and Go module downloads
  fail TLS inside its Docker builds. So the candidate images were built only in CI. Locally, the
  suite's candidate wiring was run with stand-in images (the official images with a label, and
  gosu removed). That run is not evidence for the candidates.
- snapshot.debian.org is rate-limited and sometimes slow. A failed fetch fails the build, which
  is detected; it never falls back to another source.
- The dispositions are DEV assessments based on configuration. They are not code audits.
