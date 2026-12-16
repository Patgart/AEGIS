# WP-002 image remediation candidate and adoption proposal (PO-014, DEC-054, PO-001, DEC-055, DEC-056)

Status: **superseded by DEC-057 (COORD-20261216-PO-001, 2026-12-16). Not adopted.** The human
owner chose official runtime images pulled through Compose; the derived images, the multi-image
`aegis-release/2` format and their tooling were removed from the branch in DEV-015 (commit
`346fe77d`). This document is kept as the record of the DEV-013 and DEV-014 engineering work and
its evidence; the code it references exists only in the branch history (up to `144b8d06`). The
current state is in [WP-002-deployment-design.md](WP-002-deployment-design.md) section 13.5 and
`deploy/INVENTORY.md`.

Assignments:
- COORD-20261214-PO-014 approved option B (F-018) for candidate engineering only, with Caddy
  first. The PO prefers a patched official image wherever one passes the gate.
- COORD-20261215-PO-001 (Changes Requested: F-018, F-019, F-020) selected the signed multi-image
  archive path (DEC-055) for a versioned release **candidate** on disposable runners only: one
  operator trust root, no mandatory registry, no production keys, no public distribution.
- COORD-20261215-PO-002 / DEC-056: use the latest stable upstream releases that pass the gates,
  and record every retained older pin with its reason and review trigger (section 1.1).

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

`build-candidates.sh` records the current upstream tag digest on every run
(`provenance.json`, `upstream_tag_digest_now`). A moved tag is the first update trigger (section 7).

### 1.1 Latest stable upstream releases (DEC-056, checked 2026-12-15)

Checked against Docker Hub (index digests), the Go module proxy and the PostgreSQL release
announcements on 2026-12-15.

| Component | Latest stable | Pinned here | Decision |
|---|---|---|---|
| PostgreSQL | **19.0** (released 2026-11-19); `postgres:19-trixie` = `sha256:4ea94de5…` | 18.7, `postgres:18-trixie@sha256:64c8b0d3…` (newest 18 build; tag unchanged) | **Retained 18.** A major version changes the on-disk format (dump/restore or `pg_upgrade`, which `aegisctl` does not do), changes ADR-033's pinned database contract, and needs PO/architecture approval; the 19 image was built on 2026-11-24 from the same Debian trixie base, so it carries the same fixable glibc/OpenSSL findings. v0.1 is unreleased, so this is the cheapest time to move: **PO decision requested** (adopt 19 for v0.1 or keep 18). Review trigger: the PO decision, a rebuilt `postgres:19-trixie` that passes the gate, or the end of the 18 minor-release line. |
| Caddy | v2.11.9 (`caddy:2` and `caddy:2.11` unchanged) | v2.11.9 | Latest; kept. |
| Go toolchain | 1.27.5 (`golang:1.27-trixie` = `golang:1-trixie` = `sha256:0927a69e…`) | 1.27.5 | Latest; kept. |
| Python app base | 3.14.11 (`python:3.14-slim-trixie` unchanged) | 3.14.11 | Latest; kept. |
| BusyBox (`proxy-init`) | `busybox:1.37` rebuilt 2026-12-09 = `sha256:adfef5f4…` (same BusyBox v1.37.0 binary) | **re-pinned** to `sha256:adfef5f4800c15bc6e1abf1ea2c6545cf9b4584b28d35014f5b9cd9569b17cdb` (was `a7dbc319…`) in the product bundle, INVENTORY and design doc | Latest; gated in both workflows (scan section 90). |
| `golang.org/x/net` | v0.65.0 (2026-12-09) | v0.65.0 in the Caddy candidate | Latest. |
| `klauspost/compress` | v1.21.0 (2026-12-13) | v1.21.0 in the Caddy candidate | Latest. |
| `golang.org/x/crypto`, `sync`, `sys`, `term`, `text` | v0.61.0, v0.25.0, v0.51.0, v0.49.0, v0.45.0 | same | Latest. |
| `go-jose/go-jose/v3` | v3.0.5 (no fixed v3; v4.1.9 is a different API) | v3.0.5 (Caddy's requirement) | Cannot be raised without changing Caddy/smallstep code; disposition in section 4. |

## 2. What the candidates are

The candidates are in `deploy/candidates/image-remediation/`. Each candidate is the official image
with only the changes needed to clear its fixable findings.

| | PostgreSQL candidate | Caddy candidate |
|---|---|---|
| Runtime base | `postgres:18-trixie@sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` (unchanged entry point, PostgreSQL build, paths, defaults) | `caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` (unchanged user, paths, defaults) |
| Build image | none | `golang:1.27.5-trixie@sha256:0927a69e8e51ee2a7c8a9eebd81faf0dc9b363f3192a7e84f8c9b41635565f3c` |
| Package changes | Exact versions: libc6, libc-bin, libc-l10n, locales `2.41-12+deb13u6`; libssl3t64, openssl, openssl-provider-legacy `3.5.10-1~deb13u1`. Read only from `snapshot.debian.org/archive/debian-security/20261214T230000Z` (trixie-security). | Exact versions: libssl3, libcrypto3 `3.5.10-r0`; busybox, busybox-binsh, ssl_client `1.37.0-r32`; zlib `1.4-r0`. |
| Binary changes | `/usr/local/bin/gosu` removed | `/usr/bin/caddy` rebuilt the way upstream builds its release binary (F-020): upstream's `cmd/caddy/main.go` of v2.11.9 **verbatim** (Apache-2.0 header, `time/tzdata` and standard-modules imports; the build fails unless it is byte-identical to the file in the checksum-verified module), main module `caddy` with a `go 1.27` directive, tags `nobadger,nomysql,nopgx`, `-trimpath`, `CGO_ENABLED=0`, `-buildvcs=false`. Locked graph in `caddy/go.mod` and `caddy/go.sum`; `-mod=readonly`, `go mod verify`. |
| Recorded in image | `/usr/share/aegis-candidate/postgres/` (snapshot URL, SHA-256 of every installed .deb) | `/usr/share/aegis-candidate/caddy/` (`go version -m` build information, go.mod, go.sum, main.go, installed apk list, `source-verified.txt`); `/usr/share/licenses/aegis-caddy-candidate/` (module licence files) |

**Go module changes (DEC-056: latest stable).** Compared with the official binary's linked
modules (`go version -m`), the candidate differs only in:

- `golang.org/x/net` v0.60.0 → v0.65.0 and `klauspost/compress` v1.20.1 → v1.21.0 (the two
  modules with fixable findings);
- the golang.org/x modules that x/net requires or that are released with it: x/crypto v0.57.0 →
  v0.61.0, x/sync v0.23.0 → v0.25.0, x/sys v0.48.0 → v0.51.0, x/term v0.46.0 → v0.49.0, x/text
  v0.42.0 → v0.45.0.

`caddy-deps-check.py` enforces this on every build against the official binary extracted from
the pinned image: same main package and module, same build settings (`-buildmode`, `-compiler`,
`-tags`, `-trimpath`, `DefaultGODEBUG`, `CGO_ENABLED`, `GOOS`, `GOARCH`, `GOAMD64`/`GOARM64`),
same 147 linked modules, and only the listed modules may differ, each as an upgrade. Checked
locally on amd64 (2026-12-15): PASS. The official binary was built with Go 1.27.3 and carries a
VCS stamp; the candidate uses Go 1.27.5 and no VCS stamp (both reported, not compared).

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

**Provenance (F-019).** `build-candidates.sh` writes `provenance.json` (`provenance.py`) on every
run for its architecture; the build fails if any required identity is unavailable. Per pinned
base and build image (PostgreSQL, Caddy, golang, BusyBox):

- the index digest (the pin) and the **platform entry selected by its own `platform` field**, never
  by position (this fixes both PO-001 defects: the empty amd64 local-image line and manifest names
  paired with the following platform);
- that entry's manifest digest, the registry config digest and layer digests;
- the image this engine holds: local ID, platform, repo digests, and the config/layer digests of a
  `docker save` of it. The saved config digest must equal the registry's;
- the upstream tag digest today and whether it moved.

Per candidate: the inputs artifact, local ID, platform and saved config/layer digests. It also
carries the inputs (every file's SHA-256) and the Caddy source archive digest and verification.
The suite then binds these to what is shipped and scanned (section 3): every fixture release's
signed `services.<role>` entry names the candidate ID and an archive whose SHA-256 is the signed
one, and the scan reads **that exact archive** (`archive:` mode of `scan_image`).
`provenance.txt` remains as the human-readable log (package differences with Debian source
versions, Go build information against the official binary, licence index, gosu check).

## 3. Evidence required by PO-014 and where it is produced

Workflow: `.github/workflows/image-candidate.yml`. It runs the complete WP-002 suite with
`AEGIS_TEST_IMAGE_CANDIDATE=1` on amd64 and arm64, with system libpq, IPv6 and scans. Each
architecture is a separate job and gets its own result.

| PO-014 requirement | Suite section |
|---|---|
| Real official-to-candidate PostgreSQL upgrade | 20: product release (format 1, official images) installed; a storage baseline is written. 25: `update f1`, a format-2 release that carries both candidates as signed archives; checks that the running images are the candidates. This is also the format 1 → 2 upgrade path. |
| Rollback, or verified restore | **66 (F-019): official-origin restore.** The backup that the product → f1 update captured with `pg_dump` in the **official** database container (capture image recorded and asserted) is restored, with aegisctl's own recover steps (new database, PUBLIC revoked, `pg_restore --exit-on-error`, recovery attestation), into the running **candidate** container (restore image recorded and asserted different in candidate mode). It must pass the recovery gate from the product image (`RESTORED_VERIFIED`: recorded data, ACLs and migration integrity), then owner/ACLs, collation version = actual, checksums and the runtime role's privilege matrix are checked, and the database is dropped. 65 is a different case: it restores a backup **captured under the candidate** (fpartialfix → fnonatomic) into the candidate. 68: `update fdbpin` carries the **official** PostgreSQL image again (rollback), then `update fpartialfix` returns to the candidate; data is checked at each step. |
| Writes preserved after interruption | 50, 55, 65 and 68: SIGKILL at each finalization point, a write after start, then `resolve`; the write is still there. Database images are the candidates, and the official image in 68. |
| Storage, checksum and collation checks | 20, 25 and 68 (`storage_*`):<br>- data checksums stay on;<br>- server build, `datlocprovider`, `datcollate`, `datctype` and `datcollversion` are identical to the official baseline;<br>- recorded collation version equals the actual version for every database;<br>- amcheck `bt_index_parent_check` (heapallindexed, rootdescend) passes on a collation-sensitive index of 20,000 rows, and `verify_heapam` finds nothing;<br>- zero checksum failures. |
| Integrated and relay TLS with the actual Caddy candidate | 25 (integrated, operator certificate), 70 (relay, mTLS from the operator proxy), 75 (internal CA), 80 (ACME against a local CA; `caddy adapt` with the candidate). Each checks that the proxy container runs the candidate. |
| Four image scans | 90: app, PostgreSQL candidate, Caddy candidate and BusyBox are gated. The official PostgreSQL and Caddy images are scanned for comparison only, and `compare.py` lists every Critical/High finding the candidate has that the official image lacks. |
| Scope refusal regressions | 90: the app-scope tests; the same version, artifact and platform refusals for a candidate disposition; and official-image dispositions do **not** cover either candidate (`out of scope … artifact=postgres:18…` and `caddy:2…`). |
| gosu removal compatibility | 10 and 85 (see section 8). |
| Compact per-scenario logs | One log per section, plus `summary.txt` with the ok, mismatch and info counts per section. |
| DEC-055 signed multi-image release | 10: fixtures built as `aegis-release/2` (`build-release.sh --service`), each carrying db, proxy and proxy-init archives. 15: release-add verifies every archive before loading any. 90: the candidate archives signed into all fixture releases are identical, and the scan reads that exact archive. |
| DEC-055 offline host and pre-load refusals | **95**: all deployments and **every image** removed from the disposable host (asserted: 0 images); Docker Hub names resolved to an unreachable address and a pull asserted to fail. Then, with the f1 bundle's own aegisctl in a fresh home, nine defective copies (`craft-release.py`, hard-linked; re-signed with the test key where the signature must stay valid) are refused with exit 5, each followed by "0 images on this host" and "nothing staged or registered": missing `images/db.tar`; corrupted `proxy-init.tar`; db and proxy archives swapped; db entry naming `images/proxy.tar`; proxy-init role dropped; extra role; bundle db service taking `${AEGIS_PROXY_IMAGE}`; proxy signed for the other architecture; proxy-init archive whose image config is for the other architecture. The genuine f1 is then added (log: "staged image archives verified (app, db, proxy, proxy-init); loading them"), installed and served over HTTPS; db, proxy and proxy-init containers run the signed IDs. |
| Default Caddy candidate behaviour (F-020) | 10: official and candidate default command, entry point, user, working directory serve the same default page (SHA-256 compared); neither has system zone files and both binaries embed the zone database. |
| F-018 reachability checks | 30: no xml-typed column, no XML-using routine, no XML SQL in the application code (libxml2). 80: every shipped proxy/TLS mode adapted; no `acme_server` handler (go-jose v3). |

**Evidence at `1ab6570`.** [image-candidate run 49419073202](https://github.com/Patgart/AEGIS/actions/runs/49419073202)
passed on both architectures:

- amd64 job 152114381736 and arm64 job 152114381363 each matched all 414 checked steps.
- Both candidate scans had 0 fixable and 0 undisposed findings.
- Storage settings were identical after every database image change, amcheck was clean, and there
  were 0 checksum failures.
- The full results, with candidate image IDs, are in COORD-20261214-DEV-013.

**Evidence at `c7f7b60` (DEV-014).** [image-candidate run 49497126736](https://github.com/Patgart/AEGIS/actions/runs/49497126736)
passed on both architectures: amd64 job 152377883933 and arm64 job 152377884582 each matched all
515 checked steps in 22 sections, including section 66 (capture image ≠ restore image,
`RESTORED_VERIFIED`) and section 95 (0 images, registry unreachable, nine refusals, offline
install). Candidate scans: PostgreSQL 341 raw matches, Caddy 12, BusyBox 3, app 216; 0 fixable,
0 undisposed and 0 stale for every gated image. The product deploy run 49497126366 matched 405
steps per architecture and failed only the two official-image gates.

**Suite defect fixed in this revision.** `expect_in_log` matched its own command line in the
section log (the pattern is logged before it runs), so every expectation step could pass by
itself. It now ignores the suite's own lines (`--- `, `found: `, `missing: `). A full local
official-mode run after the fix (binary variant, no scan, no IPv6) showed no previously hidden
failure; CI evidence at the DEV-014 head replaces the earlier runs.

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
- Re-scoped to the new inputs hash `ac72c089…` after the F-020 rebuild.

**Scope review of all 92 candidate rows (PO-001).** Each row is scoped to one vulnerability,
package, exact package version, inputs-hash artifact and the two platforms. In run 49419073202
every row matched a finding on both architectures (`stale: 0`), and nothing was undisposed. Any
input change changes the hash, so all rows stop matching together and must be reviewed again.

**F-018: the two findings without a fix.**

- **CVE-2026-6653, libxml2 `2.12.7+dfsg+really2.9.14-2.1+deb13u3` (Critical, PostgreSQL).**
  - What it is: a use-after-free in internal DTD subset parsing (`xmlParseInternalSubset`). The
    complete upstream fix is in libxml2 2.11.0. Debian's tracker marks trixie affected,
    `<no-dsa>`, "Minor issue", with no fixed trixie package.
  - Reachability: the PostgreSQL server calls libxml2 only for SQL that asks for XML (xml type
    input through a cast or an xml-typed column or parameter, `XMLPARSE`, `xpath`,
    `xml_is_well_formed*`, `*_to_xml`). That needs an authenticated role. Only `aegis_migrator`
    and `aegis_app` connect, over the internal network with SCRAM; the bootstrap superuser only
    over the container-local socket.
  - AEGIS has no xml-typed column, no routine that uses XML, and its code issues no XML SQL.
    Untrusted data reaches PostgreSQL only as bound values for non-XML columns, so PostgreSQL never
    parses it as XML. Suite section 30 checks all three facts.
  - Mitigations considered: revoking EXECUTE does not help, because type input functions run
    without an EXECUTE check. PostgreSQL without libxml2 is not a supported upstream build. No
    supported mitigation beyond keeping XML out of the schema and the SQL exists today.
  - Review triggers: an XML column, XML SQL or any XML-processing feature (the section 30 check
    then fails), a Debian fix (the gate blocks as soon as Grype reports one), or a libxml2 version
    change.
- **GHSA-mgcc-cww5-fp2q, go-jose v3.0.5 (High, Caddy).**
  - What it is: RSA modulus and prime sizes in a JWK are not bounded before validation, so parsing
    untrusted JOSE input with an embedded RSA JWK costs cubic CPU (denial of service). It is fixed
    in v4.1.6 only.
  - Reachability: in the locked Caddy graph, `go-jose/v3` is imported only by
    `go.step.sm/crypto/jose`. That parses client-supplied JWS/JWK only in smallstep's ACME server
    (`acme`, `acme/api`), which Caddy reaches only through the `acme_server` HTTP handler
    (`modules/caddypki/acmeserver`). Caddy's ACME client (acmez) signs with its own account key,
    and the internal issuer signs certificates; neither parses client JWKs. Traced with
    `go list -deps`; this is not a code audit of smallstep.
  - The shipped Caddyfile configures no `acme_server` in any proxy or TLS mode. Section 80 adapts
    every mode and fails on such a handler. (The suite's own ACME CA fixture is a separate test
    container.)
  - Review triggers: an `acme_server` or any JWT/JOSE-consuming handler or plugin, a go-jose v3
    fix, or a change of the Caddy module graph.

All of these are DEV assessments for PO review, not risk acceptances. The official-image
dispositions stay as they are, and the tests show that they do not cover the candidates.

## 5. Licences and source obligations

| Component | Licence | Obligation | How it is met |
|---|---|---|---|
| Caddy and its Go modules (147 linked) | Apache-2.0 (Caddy) and the modules' own licences (BSD, MIT, Apache-2.0, MPL-2.0 and others) | Keep notices; for MPL-2.0 files, make the source available | Every linked module's LICENSE, COPYING and NOTICE files and the Go licence are in the image under `/usr/share/licenses/aegis-caddy-candidate/`, with `INDEX.txt`. Modules without such a file in their own directory are listed in `MISSING.txt` and in the provenance. **Corresponding source (verified):** `caddy-candidate-source.tar.gz` holds the Dockerfile, `REBUILD.sh`, go.mod, go.sum, main.go, Caddy's LICENSE, the toolchain version and the Go module download cache of the locked graph (every module zip the build used). The `source-verify` build stage extracts it and, **with no network**, rebuilds the binary and byte-compares it with the image's; the runtime image copies the resulting `source-verified.txt`, so the image cannot be built unless the check passes. Checked locally on amd64: identical. |
| `caddy/main.go` | Apache-2.0 | Keep the notice | A byte-identical copy of upstream's `cmd/caddy/main.go` of v2.11.9, with its copyright and Apache-2.0 header, `time/tzdata` import and the standard-modules import (F-020). The build compares it with the checksum-verified module file. AEGIS adds nothing to it, so the proxy binary keeps Caddy's licence terms and is not an AGPL work. Keeping it under Apache-2.0 is part of the human-owner decision requested. |
| Go standard library and runtime (statically linked into Caddy) | BSD-3-Clause | Notice | `go-stdlib.LICENSE` in the licence directory; toolchain pinned by digest. |
| CPython (app image) | PSF-2.0 | Notice | Inherited from the official python image; recorded in the source inventory. |
| glibc (libc6, libc-bin, libc-l10n, locales) | LGPL-2.1-or-later (with GPL parts in tools) | Corresponding source on request or alongside | Debian `copyright` files stay in the image (`/usr/share/doc/<pkg>/copyright`). The exact source package and version are recorded (`source=glibc/2.41-12+deb13u6`). The source is on snapshot.debian.org at the same timestamp. |
| OpenSSL 3.5.10 (Debian and Alpine) | Apache-2.0 | Notices | Package copyright files and the SBOM licence fields |
| BusyBox 1.37.0-r32 (Alpine, in the Caddy image) | GPL-2.0-only | Corresponding source | The Alpine aports source and version are recorded in the SBOM. When distributing, ship or offer the matching aports source tarball. The same obligation already applies to the official `busybox` image used by `proxy-init`. |
| zlib 1.4 | Zlib | Notices | Package metadata |
| Unchanged layers of the official images | as in `deploy/INVENTORY.md` | unchanged | unchanged |

**Source inventory.** In candidate mode the suite writes `source-inventory.json`
(`source-inventory.py`) for every image a format-2 release carries: the app image, the PostgreSQL
and Caddy candidates and BusyBox. It lists every package whose copyright file or licence field
names GPL or LGPL (over-inclusive on purpose), with its exact source package and version and the
place that keeps it:

- Debian: `https://snapshot.debian.org/package/<source>/<version>/`. snapshot.debian.org keeps
  every uploaded source version indefinitely.
- Alpine: the aports commit recorded in the apk database (`c:` field) plus the upstream tarball it
  names. aports git history and the Alpine distfiles mirror keep them.
- BusyBox (`proxy-init`, no package database): the busybox.net release tarball and the official
  image's build recipe.
- Runtimes: CPython (app) and the Go runtime linked into Caddy.

Retention: third-party archives keep their own sources. AEGIS keeps the Caddy corresponding
source with every candidate build (a CI artifact today). **Before any distribution**, AEGIS would
need to keep a copy of every listed GPL/LGPL source next to the release for at least three years
(GPL-2.0 section 3(b)), or ship it with the release. That policy is part of the requested
distribution decision.

Distributing candidate images (section 6) makes AEGIS the distributor of these binaries. The
source offers for glibc and BusyBox then become AEGIS's responsibility. They are not covered by
Docker Official Images any more.

## 6. Signing, operator trust path, registry and offline use (DEC-055)

DEC-055 selected option A: carry the images in the signed release. This revision implements it
as a **release candidate format on disposable runners only**. No production key is used,
nothing is published, and the product release stays format 1.

**Formats.** Both are accepted by `aegisctl`:

- `aegis-release/1` (existing, unchanged for the product). `release.json` signs the app image
  (archive digest, image digests, platform) and the bundle. The bundle pins db, proxy and
  proxy-init by registry digest; `aegisctl` now refuses a format-1 bundle in which any of those
  three is not pinned by digest.
- `aegis-release/2` (new). In addition, `release.json` has a `services` map with exactly the
  roles `db`, `proxy` and `proxy-init`. Each entry has `archive` (must be `images/<role>.tar`),
  `sha256`, `id`, `ids` (every content digest under which an engine can know the image: config
  digest for the classic store, OCI index/manifest digest for the containerd store), `platform`
  and `ref` (the source reference, informational). The bundle's three services must take
  exactly `${AEGIS_DB_IMAGE}`, `${AEGIS_PROXY_IMAGE}` and `${AEGIS_PROXY_INIT_IMAGE}`, each once
  and only in its own service. `aegisctl` sets each variable to the verified local image ID.

**Order of checks in `release-add`.** All checks happen on installer-owned staged copies, and
nothing is loaded until every check has passed:

1. Stage the manifest and signature, then verify them with `ssh-keygen -Y` against the single
   operator trust root (`allowed_signers`, namespace `aegis-release`).
2. Parse the manifest: the format, the exact role set and each entry's fixed archive path,
   digests and platform.
3. Stage the bundle and every named archive.
4. Check the release name, the app platform, the bundle digest, and the bundle's role bindings.
5. Check that each signed service platform equals the host's.
6. For every archive: it exists, its SHA-256 is the signed one, its image digests equal the signed
   list, and the platform in its own image configuration equals the host's.
7. Only then `docker load` each archive. Each role's local ID must be one of its signed digests.
   After that, `images/` is removed from the registered release.

Every later use (`compose_cmd`) re-verifies the registered release and resolves the service
images from the signed digests; `local.json` is informational only.

**Upgrade path.** A format-1 installation updates to a format-2 release with a normal
`aegisctl update`. The suite does exactly this: product (format 1) → f1 (format 2). It also goes
back to format 1 (fdbpin → fpartialfix in official mode). No migration of installer state is
needed. Rollback to a format-1 release works the same way; its db image is then pulled from the
registry pin again, unless it is already present.

**Building.** `build-release.sh <image> <out> <key> [--development] --service db=<img> --service
proxy=<img> --service proxy-init=<img>` (all three or none). It refuses a service image whose
platform differs from the app image's. It rewrites the three image lines in a scratch copy of the
bundle and saves each image by ID.

**Offline use.** Suite section 95 installs a format-2 release on a host with no images at all
and no reachable registry (section 3).

**Cost.** Each format-2 release carries the PostgreSQL, Caddy and BusyBox archives as well,
roughly 160 MB more per platform. In the suite, the defective copies are hard links, so they cost
no space.

**What stays open.** Distribution itself (public hosting of the release archives, keys,
retention of sources, section 5) needs the human owner's decision. Option B (a registry under
AEGIS control) is not pursued.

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
  suite's candidate wiring (format-2 fixtures, sections 66 and 95) was run with stand-in images
  (the official images with a label, and gosu removed). That run is not evidence for the
  candidates. The offline Caddy rebuild and the Go build-information comparison were checked
  locally with the Go 1.27.5 toolchain outside Docker.
- Section 95's "no registry" is a name-resolution block for Docker Hub's hosts on the runner
  (`/etc/hosts`), verified by a failing pull. It is not a network-level block.
- snapshot.debian.org is rate-limited and sometimes slow. A failed fetch fails the build, which
  is detected; it never falls back to another source.
- The dispositions are DEV assessments based on configuration. They are not code audits.
