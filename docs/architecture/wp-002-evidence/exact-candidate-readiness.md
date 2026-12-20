# WP-002 exact-candidate readiness packet

Answers [COORD-20261220-PO-002](../../../project/AGENT_COORDINATION.md#coord-20261220-po-002--wp-002-exact-candidate-readiness).

This is a disposable, branch-local development candidate. Evidence comes from GitHub-hosted CI and
the DEV container only. Nothing was merged, published or deployed to production. This packet asks
for review; it does not claim acceptance.

## 1. Candidate identification

| Item | Value |
|---|---|
| Tested revision | `2dbe96527b2ca5bf42961119f4ae0496f6a0333e87a1dfc1ec92fbe2f3717528` (branch `claude/project-thread-phgq1p`, [PR #3](https://github.com/Patgart/AEGIS/pull/3)) |
| Changes since the PO-reviewed `5a99007` | Test-only: `deploy/tests/layer-inventory.py`, its fixtures `layer-inventory-test.py`, two steps in suite section 10, CI wiring. The image recipe, runtime code, Compose bundle, dispositions and contract are unchanged. |
| Main target | `main` at `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1`. This is the merge base of the candidate, so the candidate contains all of `main`. `git merge-tree --write-tree origin/main 2dbe965` reports no conflicts. |
| Integration proposal (not performed) | After PO acceptance and an authorised integration decision, integrate the reviewed head into `main`: a fast-forward is possible, or a merge commit through the PR chain (PR #2 → PR #3). Re-run CI on the resulting `main` commit before any release work. |
| ci | [50606446493](https://github.com/Patgart/AEGIS/actions/runs/50606446493): success. Includes the 4/4 layer-inventory fixtures and 28/28 frontend SBOM fixtures plus the schema check. |
| postgres-major-comparison | [50606446480](https://github.com/Patgart/AEGIS/actions/runs/50606446480): success (PostgreSQL 19, sections 00–35, amd64 and arm64). |
| deploy | [50606446620](https://github.com/Patgart/AEGIS/actions/runs/50606446620): amd64 job 156152815536 and arm64 job 156152815362. Each has 751 checks ok and 2 mismatches, both only the F-018 gates `image-db.grype` and `image-proxy.grype`. The pull-request duplicates on the same SHA are [50606450154](https://github.com/Patgart/AEGIS/actions/runs/50606450154) and [50606452630](https://github.com/Patgart/AEGIS/actions/runs/50606452630); their finished jobs show the same two mismatches. |

Per-section results (identical on both architectures):

- 00: 12/0
- 10: 19/0
- 15: 94/0
- 20: 18/0
- 25: 20/0
- 30: 16/0
- 35: 17/0
- 37: 67/0
- 38: 100/0 (browser 43/43)
- 40: 33/0
- 45: 7/0
- 50: 23/0
- 55: 24/0
- 60: 11/0
- 65: 56/0
- 66: 18/0
- 68: 22/0
- 69: 27/0
- 70: 18/0
- 75: 5/0
- 80: 18/0
- 85: 16/0
- 90: 67/2
- 95: 40/0
- 99: 3/0

The suite records 7 informational lines and no skipped section.

### Images per platform

| | amd64 | arm64 |
|---|---|---|
| App image | `sha256:521a0b1c8dd1b5eae64c1f51ae914e0637ab525fde0f30c1d36b1c2368bf538b` | `sha256:79fb34ea39d82a6694329e46d4fe689f2894d4137871bed3d95e37ccdaf6b5e3` |
| App base pin | `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e`, libpq5 `17.12-0+deb13u1` | same |
| Compose `db` | `docker.io/library/postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` | same index digest |
| Compose `proxy` | `docker.io/library/caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | same |
| Compose `proxy-init` | `docker.io/library/busybox:1.37@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` | same |
| Scanner | Grype 0.122.1, DB built 2026-12-20T06:18:31Z, schema v6.1.11; Syft per `deploy/security/scanners.env` | same |
| SBOMs and reports | Run artifact `deploy-logs-*`: `app-image.cdx.json`, `app-candidate.cdx.json`, `image-{db,proxy,proxy-init}.cdx.json` and `*.grype.json`. The compact logs in `logs/run-2dbe965-<arch>/` include the full Syft table, every raw match and the finding map. | same |

The app digests are new again; section 3 explains why. Two things follow for these digests:

- The F-038 finding map was rerun and is in `90-sbom-and-scan.finding-map.excerpt.log`.
- The runtime applicability checks passed in this run: Perl `Module::Load` absent, no sqlite3
  shell, and no libsqlite3 mapping in the running app (section 35).

**SEC-009 request.** The PO renews the five determinations per digest, so DEV requests renewal for
these two digests.

## 2. Acceptance criteria → evidence (tested revision, both architectures)

| Criterion | Evidence (suite section, both platforms) | Result |
|---|---|---|
| ADM-012 documented host-side, administrator-initiated update | `docs/administration/updates-and-recovery.md`, `docs/installation/deployment.md`; `aegisctl` runs on the host and the app has no Docker socket (35) | pass |
| ADM-012 controlled migrations | 25 (writers stopped, bound backup, migrate-first cut-over), 30 (only the migration principal changes the schema), 40 (lock serialisation, interrupted update, second marker refused) | pass |
| ADM-012 failure recovery and rollback | 45, 50 (atomic failure, interrupted finalisation resumed), 55 (partial migration, resume, edited migration refused), 60 (evidence binding), 65 (non-atomic failure, restore required, recover to the previous release), 66 (cross-image restore verified), 68 (database pin finalisation), 69 (resolve preflight) | pass |
| ADM-016 integrated proxy with operator-supplied certificate | 15, 20 (synthetic CA, install refused without a certificate source), 38 (default app through Caddy) | pass |
| ADM-016 existing reverse proxy (relay) | 70 (operator proxy, client CA, spoofed headers, handshake denial) | pass |
| ADM-016 custom HTTPS certificates / internal CA | 20, 75 | pass |
| ADM-016 optional ACME | 80 (local ACME CA issuance, refused configuration without a directory) | pass against a local ACME CA only; no public CA (not authorised) |
| ADR-033 clean install, private ports, egress | 20, 35, 95 (clean host, official pins pulled by digest through Compose) | pass |
| ADR-033 concurrent migrations, gates, restore before cut-over, evidence refusal | 40, 50, 55, 60, 65, 66 | pass |
| ADR-033 / NFR-009 IPv6 | 85 (dual-stack install, app→db over IPv6) | pass |
| ADR-005 three principals, pure Psycopg with Debian libpq | 10 (`pq.__impl__`, libpq5 version, no `psycopg_binary`), 30 (privilege matrices, `pg_hba` rejection, per-container secrets) | pass |
| SEC-009 pins, SBOM, scan | 10 (lock and fragment identity), 90 (per-image, per-architecture SBOM and gate) | **fail: F-018** (official PostgreSQL and Caddy gates). App, merged candidate SBOM and BusyBox gates pass. |
| SEC-009 signature verification before update | 15 (untrusted key, tampered manifest, bundle and image refused), 25/65 (signed twin refused) | pass for the branch-local release format; public signing is WP-010 |
| NFR-010 least privilege | 30, 35 (non-root, capabilities, read-only root filesystem, private networks) | pass |

**Not run or not applicable:**

- Windows and macOS hosts (not in the platform matrix).
- Public ACME CA issuance.
- Publishing or signing public release artifacts (WP-010).
- Production deployment.
- Main integration.
- A local Grype scan (the scanner database host is blocked in the DEV container).

## 3. amd64 image size: account

**The two sizes.** On amd64 the reported app image size alternates between two values, 849,051
bytes apart, for identical sources. In the committed history:

| Size (bytes) | Revisions |
|---|---|
| 183,305,723 | `ff555e2`, `20aaa60` |
| 184,154,774 | `a1ba543` |
| 183,609,350 | `bccdce8` |
| 184,458,401 | `5a99007` |

At `2dbe965` itself, four amd64 builds gave:

- 184,458,401 bytes: deploy jobs 156152815536, 156152814971 and 156152829374;
- 183,609,350 bytes: PostgreSQL 19 job 156152718116.

arm64 always reports a single value (220,444,265 bytes) and behaves like the smaller mode.

**Where the difference sits.** The per-layer inventory, run on the same revision, puts it in three
layers. Every other layer listing is identical in both modes.

| Layer (Dockerfile step) | Small mode | Large mode | Only in the large mode |
|---|---|---|---|
| 4 `apt-get install libpq5 …` | 5,428,689 B, 179 entries, 6 whiteouts | 6,259,807 B, 206 entries, 21 whiteouts | `var/cache/debconf` (831,118 B, 4 files), `var/cache/apt`, `etc/default`, `etc/pam.d`, `tmp`, extra `usr/share/doc` and `usr/lib` directory entries, 15 whiteouts |
| 5 `pip uninstall` / `ensurepip` removal | 206 entries | 208 entries | `etc`, `tmp` directory entries |
| 6 `groupadd` / `useradd` | 3,884 B, 8 entries | 4,318 B, 10 entries | `etc/group-` (434 B), `etc/.pwd.lock` |

**How the bytes add up.** The file bytes account for 831,552 of the 849,051 bytes. The remaining
17,499 bytes are not file content; they are consistent with the 31 extra directory and whiteout
entries. That last point is an inference: DEV has not proved it.

**What the final filesystem looks like.** The flattened root filesystem was compared against the
base image, with `opt/venv/` and `app/` excluded because their layer listings are identical in both
modes. Large-mode jobs 156152815536 and 156152814971 were compared with small-mode job 156152718116:

- The `var/cache/debconf` files and the other extra entries do **not** appear in the final
  filesystem of either mode. Their content equals what the base image already has, so the large
  mode stores redundant copies.
- **One file really differs between the modes:** `/etc/group-`, the shadow-utils backup that
  `groupadd` writes.
  - Large mode: the image carries the backup written at build time (434 bytes, SHA-256
    `74842904…`).
  - Small mode: the image keeps the base image's `/etc/group-`.
  - Nothing reads `/etc/group-` at run time, and the live `/etc/group`, `/etc/passwd` and
    `/etc/shadow` are identical in both modes.
- **Four files differ between every pair of builds, in either mode:** `var/log/apt/history.log`,
  `var/log/apt/term.log`, `var/log/dpkg.log` and `var/cache/ldconfig/aux-cache`. They keep the same
  size but contain build timestamps or inode data. They are build logs and a cache. The app never
  reads them.

**Cause (hypothesis, not verified).** The pattern fits BuildKit on the amd64 runners exporting
`RUN` layers in two ways: from the overlay upper directory, which also keeps files that were copied
up but not changed, or by comparing the two trees, which drops unchanged files. The installed
packages, Python closure, app code and frontend are identical in both modes. Evidence for that:

- The Syft table and the raw match list are identical at `bccdce8`, `5a99007` and `2dbe965`.
- The `opt/venv` and `app` layer listings are identical.

**Impact on reproducibility.**

- The app image is not bit-reproducible: the revision label, layer timestamps, the four files above
  and the amd64 export mode all change the digest.
- The SBOM and vulnerability results do not depend on the mode.
- Each build needs its own digest-scoped SEC-009 evidence, which is already how the PO renews the
  determinations.

**Possible remedy (proposal only; it would change the image and its digests).** In the apt layer,
remove the apt and dpkg logs and `ldconfig/aux-cache`. Remove `/etc/group-`, `/etc/gshadow-` and
the other backups after `useradd`. Build with a fixed `SOURCE_DATE_EPOCH` and BuildKit
timestamp rewriting. DEV has not made this change; it needs PO direction because it alters the
release image recipe.

**Raw data:**

- large-mode builds: `logs/run-2dbe965-amd64/10-build.log`, `logs/run-2dbe965-amd64-rerun/10-build.log`;
- small-mode build: `logs/run-2dbe965-pg19-amd64/10-build.log`;
- arm64: `logs/run-2dbe965-arm64/10-build.log`.

**Comparison with the approved digest.** The previously approved amd64 digest `abe2a0b8…70ae`
(`5a99007`) had the large-mode size, 184,458,401 bytes. Its Dockerfile steps, build output, Syft
table and match list equal those of the large-mode builds here. The image config differs only in
the revision label. Its layers were not retained, so no direct layer listing of `abe2a0b8` exists.

## 4. Official runtime images (F-018), candidate run

All three pins are the same index digest on both architectures. Gate results are per platform, from
the same run and database. `MISSING` means no in-scope disposition exists; DEC-056/057 allow none to
be added just to pass.

| Image | Platform | Critical / High by fix state | Policy | Gate |
|---|---|---|---|---|
| `postgres:18-trixie@sha256:768da55b…b2a1` | amd64, arm64 (same counts) | Critical: 3 fixed, 8 not-fixed, 1 wont-fix. High: 37 fixed, 16 not-fixed, 89 wont-fix. All `MISSING`. Fixable: Go `stdlib` (38, in gosu), `login.defs`, `passwd`. | 40 fixable Critical/High; 114 without in-scope disposition | fail |
| `caddy:2@sha256:ba5419d5…4ab7` | amd64, arm64 | Critical: 1 fixed. High: 41 fixed, 1 not-fixed (`not-applicable`: the go-jose ACME-server finding). Fixable: Alpine `libssl3`/`libcrypto3` (9 each), `busybox`, `busybox-binsh`, `ssl_client` (5 each), `zlib` (1), Go `stdlib` (4), `golang.org/x/net` (3), `klauspost/compress` (1). | 42 fixable Critical/High | fail |
| `busybox:1.37@sha256:5b0da975…1028` | amd64, arm64 | none | 0 | pass |

**Options survey.** The official-image survey was run on demand (`official-images.yml`,
[50600413110](https://github.com/Patgart/AEGIS/actions/runs/50600413110), 2026-12-20, both
architectures) with the same scanner and policy:

| Candidate (current index digest) | Version | Matches | Critical/High | Fixable C/H | Gate |
|---|---|---|---|---|---|
| `postgres:18-trixie@sha256:5bf055c7…e579` (new upstream build since the pin) | 18.7 | 453 | 152 | 38 | fail |
| `postgres:18-bookworm@sha256:d010eedf…fbc0` | 18.7 | 635 | 167 | 38 | fail |
| `postgres:18-alpine@sha256:8b91ad9f…61ce5` | 18.7 | 79 | 47 | 47 | fail |
| `postgres:19-trixie@sha256:f8f9045d…80c6` | 19.0 | 453 | 152 | 38 | fail |
| `postgres:19-bookworm@sha256:4883da92…578b` | 19.0 | 635 | 167 | 38 | fail |
| `postgres:19-alpine@sha256:6b82e2d3…b6b8` | 19.0 | 79 | 47 | 47 | fail |
| `caddy:2@sha256:ba5419d5…4ab7` (= pin) | 2.11.9 | 69 | 43 | 42 | fail |
| `caddy:2-alpine@sha256:003a9780…36f0` | 2.11.9 | 69 | 43 | 42 | fail |
| `busybox:1.37@sha256:5b0da975…1028` (= pin) | 1.37.0 | 3 | 0 | 0 | pass |
| `busybox:1.38` (`-glibc`, `-musl`, `-uclibc`) | 1.38.0 | 3 | 3 | 0 | fail (undisposed High) |

Counts are identical on amd64 and arm64.

**Result.** No official PostgreSQL or Caddy image passes the gate today, so **no compliant
official-image option exists**. That is the blocker for SEC-009 on a standard candidate. Under
PO-003 it gates v1.0 through WP-075. The scheduled recheck on 2026-12-23 at 05:17 UTC stays
in place.

## 5. Gaps and remaining work for a standard v0.1 candidate

1. **PO decisions**: WP-002 acceptance at an exact revision, and SEC-009 renewal for the two app
   digests above.
2. **F-018 / WP-075**: the official PostgreSQL and Caddy gates are red. That gates v1.0 only; the
   v0.1 release authority decides how it is treated there.
3. **Main integration**: authorised integration of the accepted head into `main`, then a CI rerun
   on the resulting commit.
4. **WP-010**: production signing keys, public release artifacts, and binding the signed SBOM to
   the exact candidate. The suite uses per-run synthetic keys.
5. **Optional**: reproducible app image builds (section 3 remedy). This needs PO direction.
6. **Not covered**: public ACME CA issuance, Windows/macOS hosts and production deployment, all by
   scope.

## 6. Commands

```
# CI (GitHub-hosted, both architectures)
deploy.yml: AEGIS_TEST_FRONTEND_DIST=frontend/dist bash deploy/tests/run-deployment-tests.sh <work> <logs>
official-images.yml (workflow_dispatch): deploy/security/survey-official-images.sh
# DEV container
python3 -I deploy/tests/layer-inventory-test.py                       # 4/4 PASS
docker save IMAGE | python3 -I deploy/tests/layer-inventory.py 3 --base BASE.tar --skip opt/venv/,app/
git merge-tree --write-tree origin/main HEAD                          # clean
```
