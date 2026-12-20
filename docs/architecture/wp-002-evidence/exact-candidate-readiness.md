# WP-002 exact-candidate readiness packet

Answers [COORD-20261220-PO-002](../../../project/AGENT_COORDINATION.md#coord-20261220-po-002--wp-002-exact-candidate-readiness),
refreshed under [COORD-20261220-PO-003](../../../project/AGENT_COORDINATION.md#coord-20261220-po-003--wp-002-image-inventory-evidence-correction)
(F-040 corrected diagnostics, exact-revision CI evidence, single main-integration path).

This is a disposable, branch-local development candidate. Evidence comes from GitHub-hosted CI and
the DEV container only. Nothing was merged, published or deployed to production. This packet asks
for review; it does not claim acceptance.

## 1. Candidate identification

| Item | Value |
|---|---|
| Tested revision | `8bf0823a865f5d4671425d687f6657868fe0fb6c29f292f6e183d059f300698d` (branch `claude/project-thread-phgq1p`, [PR #3](https://github.com/Patgart/AEGIS/pull/3)) |
| Changes since the PO-reviewed `2dbe965` | Test-only (F-040): `deploy/tests/layer-inventory.py` (two-pass whiteouts, root opaque, hard links, `--export` engine cross-check, subtree digests, `--known`), its fixtures (13 cases) and the section 10 export step. Plus the PO governance merge `081a7ca` (PO commit `aee8688`). The image recipe, runtime code, Compose bundle, dispositions and contract are unchanged. |
| Main target | `main` at `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1`, an ancestor of the candidate. `git merge-tree --write-tree origin/main HEAD` reports no conflicts. |
| Integration proposal (not performed; corrected under PO-003) | See [section 7](#7-proposed-main-integration-path). Single path: PR #2 (`claude/project-thread-phgq1p` → `main`) at the PO-accepted head; PR #3 stays a review vehicle and is not merged. |
| ci | [50617132151](https://github.com/Patgart/AEGIS/actions/runs/50617132151): success, including layer-inventory fixtures 13/13 and frontend SBOM fixtures 28/28 plus the schema check. |
| postgres-major-comparison | [50617132155](https://github.com/Patgart/AEGIS/actions/runs/50617132155): success (PostgreSQL 19, sections 00–35, amd64 and arm64; export check MATCH on both). |
| deploy | [50617132130](https://github.com/Patgart/AEGIS/actions/runs/50617132130) (push): amd64 job 156186421471, 752 ok and 2 mismatches, only the F-018 gates `image-db.grype` and `image-proxy.grype`. arm64 job 156186421728 first attempt: the same two plus 2 in section 55 (timing; see below); re-run 156193250706: 752 ok, only the two F-018 gates. Pull-request duplicates on the same SHA: [50617136050](https://github.com/Patgart/AEGIS/actions/runs/50617136050) (amd64 156186433445, arm64 156186433190) and [50617137423](https://github.com/Patgart/AEGIS/actions/runs/50617137423) (amd64 156186442533, arm64 156186442865): each 752 ok, only the two F-018 mismatches. |

**Section 55 on the first arm64 attempt (not caused by this change).** In job 156186421728 the
fault-injection step `ctlf kill:finalize-before-marker resolve` expected the injected kill (exit 137)
but `aegisctl` exited 4 first: `STOP_UNVERIFIED: writer container(s) still running (proxy
e6a3c0bf3632); the journal is kept`. The proxy container left over from the previous fault step
was still stopping, so `aegisctl` refused to continue, as designed (fail closed), and the following
log assertion failed with it. The section passed in the other five builds of `8bf0823` and in
`2dbe965`. DEV re-ran that single job. Log: `logs/run-8bf0823-arm64-push-attempt1/`. If it recurs,
DEV will propose a wait for the leftover container in the test step; nothing in this submission
changes section 55 or `aegisctl`.

Per-section results (identical on both architectures):

- 00: 12/0
- 10: 20/0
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
- 90: 67/2 (F-018 gates)
- 95: 40/0
- 99: 3/0

The suite records 7 informational lines and no skipped section.

### Images per platform

| | amd64 | arm64 |
|---|---|---|
| App image | `sha256:25d20e6b698be6736de11add1b6c427ccd1197a8f6e35e7a57eb2ac154513cd8` (push job 156186421471, large mode) | `sha256:69b61b210c730b537362acee7f8123d19567852c73ef578820b0790f4e97c6ee` (push job 156193250706, re-run; small mode) |
| App base pin | `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e`, libpq5 `17.12-0+deb13u1` | same |
| Compose `db` | `docker.io/library/postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` | same index digest |
| Compose `proxy` | `docker.io/library/caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | same |
| Compose `proxy-init` | `docker.io/library/busybox:1.37@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` | same |
| Scanner | Grype 0.122.1, DB built 2026-12-20T06:18:31Z, schema v6.1.11; Syft per `deploy/security/scanners.env` | same |
| SBOMs and reports | Run artifact `deploy-logs-*`: `app-image.cdx.json`, `app-candidate.cdx.json`, `image-{db,proxy,proxy-init}.cdx.json` and `*.grype.json`. The compact logs in `logs/run-8bf0823-<arch>/` include the full Syft table, every raw match and the finding map. | same |

The app digests are new again (every build gives a new digest; section 3). The other builds of
`8bf0823` have their own digests: amd64 `a0257a93…a9a9` (156186442533), `d2dc5068…b904`
(156186433445), arm64 `3749d3be…2c83` (156186433190); see each `10-build.log`. Two things follow for
the two candidate digests:

- The F-038 finding map was rerun and is in `90-sbom-and-scan.finding-map.excerpt.log`.
- The runtime applicability checks passed in this run: Perl `Module::Load` absent, no sqlite3
  shell, and no libsqlite3 mapping in the running app (section 35).

**SEC-009 request.** The PO renews the five determinations per digest, so DEV requests renewal for
the two candidate digests in the table.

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

**Correction under F-040 (COORD-20261220-PO-003).** The flattened comparison below first relied on
`layer-inventory.py` at `2dbe965`, whose opaque-whiteout handling was wrong (a marker listed after
entries of its own layer deleted them; a marker at the archive root removed nothing) and which
recorded hard links as zero-byte entries. DEV corrected the tool and repeated the comparison at
`8bf0823`, with an independent cross-check against the container engine:

- `apply()` now works in two passes per layer: whiteouts and opaque markers act on the lower layers
  only, wherever they appear in the archive; a root opaque marker hides every inherited path. Hard
  links are recorded as the file they name. Fixtures `layer-inventory-test.py`: 13/13 pass; the
  `2dbe965` tool fails 5 of them (late opaque, root opaque, hard-link order, both export cases).
- Section 10 now also runs `docker create` + `docker export` on the built image and compares the
  layer-derived root filesystem with that export, entry by entry (type, mode, owner, size, content
  SHA-256, link target). Only engine-added runtime paths are excluded: `.dockerenv`, `dev`, `proc`,
  `sys`, `etc/hosts`, `etc/hostname`, `etc/resolv.conf`, `etc/mtab`. Any difference fails section 10,
  except a path named with `--known`; the suite names only `etc/group-` (next point).
- It prints entry count, bytes and a content digest per top-level directory and for `opt/venv`, so
  `app/` and `opt/venv/` are compared too.

**Engine cross-check result.** The first run at `20352af` failed section 10 in the PostgreSQL 19
jobs (amd64 [156185011983](https://github.com/Patgart/AEGIS/actions/runs/50616708301/job/156185011983),
arm64 156185012386), both small mode, with exactly one difference, `etc/group-`:

- image layers: SHA-256 `0cc1a09e…fc41`, the base image's backup;
- engine export (the build host's snapshot): `74842904…8379`, the backup `useradd` wrote.

Cause, shown from the base image: `/etc/group` and `/etc/group-` in
`python:3.14-slim-trixie@sha256:03d49e06…` both have 434 bytes, mode 0644 and the clamped mtime
2026-11-23 00:00:00, but different content (`74842904…` and `0cc1a09e…`). shadow-utils copies
`/etc/group` to `/etc/group-` and keeps the mtime, so the new backup has the same size, mode and
mtime as the old one. A layer differ that compares metadata only cannot see that change, and the
small-mode `useradd` layer (8 entries) omits it. The large-mode layer (10 entries) carries it, and its
export check matches with no difference. So the two modes are two layer differs: one that records
every copied-up file and one that compares metadata. Which BuildKit code path picks the mode on the
amd64 runners remains unverified. DEV has not reproduced the choice: the DEV container's engine uses
the containerd snapshotter, and only a small synthetic image was checked there (export check MATCH,
see section 6), not the app image.

Consequence: in the small mode, the shipped image (the layers) and the build host's own container
filesystem differ in `/etc/group-`. Nothing reads `/etc/group-` at run time; `/etc/group`,
`/etc/passwd` and `/etc/shadow` are identical in all builds. `8bf0823` reports this path as
`export-known` and does not fail on it; every other path must match.

**Both amd64 modes at the same revision `8bf0823` (corrected tool, export check MATCH in each):**

| Job | Mode | Size (bytes) | Layer 4 | Layer 6 | `export-known etc/group-` |
|---|---|---|---|---|---|
| deploy push [156186421471](https://github.com/Patgart/AEGIS/actions/runs/50617132130/job/156186421471) | large | 184,458,401 | 6,259,807 B / 206 / 21 wh | 4,318 B / 10 | no |
| deploy PR [156186442533](https://github.com/Patgart/AEGIS/actions/runs/50617137423/job/156186442533) | large | 184,458,401 | 6,259,807 B / 206 / 21 wh | 4,318 B / 10 | no |
| deploy PR [156186433445](https://github.com/Patgart/AEGIS/actions/runs/50617136050/job/156186433445) | small | 183,609,350 | 5,428,689 B / 179 / 6 wh | 3,884 B / 8 | yes |
| PostgreSQL 19 [156186336613](https://github.com/Patgart/AEGIS/actions/runs/50617132155/job/156186336613) | large | 184,458,401 | 6,259,807 B / 206 / 21 wh | 4,318 B / 10 | no |

The size difference is again 849,051 bytes, and the per-layer split is as in the table above. The
flattened root filesystems of the three deploy builds (12,158 entries, 8,410 files, 149,058,385 bytes each) compare as
follows; all digests are in the committed `10-build.log` files:

- identical in every build: `app` (51 entries, digest `57e8f43e…7d07`), `opt/venv` (6,789 entries,
  `c061c6e1…0276`), `usr` (`bd962453…de0f`) and every other top-level directory except `etc` and
  `var`;
- `etc`: differs between modes only in `etc/group-` (above); equal within a mode;
- `var`: differs between every pair of builds only in `var/log/apt/history.log`,
  `var/log/apt/term.log`, `var/log/dpkg.log` and `var/cache/ldconfig/aux-cache` (same sizes, different
  content);
- the extra large-mode files in layers 4 and 6 (`var/cache/debconf`, directory entries, whiteouts)
  leave no trace in the flattened filesystem: their content equals the lower layers'. They account
  for the stored size difference, not for any content difference.

**Proven, observed and open.**

- Proven (layer data and engine export, both modes, same revision): the content differences are
  `/etc/group-` (mode-dependent, explained above) and four build logs/caches (every build); `app/` and
  `opt/venv/` are identical.
- Observed: the 849,051-byte stored size difference and its per-layer location. The 17,499 bytes
  not in file content are attributed to tar headers of the 31 extra entries by inference only.
- Open: the mechanism that makes BuildKit on the amd64 runners choose one differ or the other. DEV
  has no reproduction; arm64 runners always give the small mode.
- Evidence gap: the exported and saved archives (~180 MB each) are deleted after the step and are not
  retained as artifacts. The logs keep every per-entry digest that differs from the base and the
  per-directory digests. To replay: build the image at the revision, then
  `docker save IMAGE | python3 -I deploy/tests/layer-inventory.py 3 --base BASE.tar --skip opt/venv/,app/ --export FLAT.tar --known etc/group-`
  with `FLAT.tar` from `docker export` of `docker create IMAGE`.

**What the final filesystem looks like (DEV-035 statement, kept for the record).** At `2dbe965` DEV
reported the same three groups of differences with the uncorrected tool. The corrected tool and the
engine export confirm that list; the `etc/group-` cause above replaces the earlier description.

**Cause (DEV-035 hypothesis, now partly confirmed).** The DEV-035 packet attributed the two modes to
BuildKit exporting `RUN` layers from the overlay upper directory or by comparing trees. The
`etc/group-` omission confirms that the small mode compares metadata, not content. The rest of the
hypothesis (which component chooses, and why) is not verified. Evidence that the packages, Python
closure, app code and frontend are identical in both modes:

- The Syft table and the raw match list are identical at `bccdce8`, `5a99007`, `2dbe965` and `8bf0823`.
- The `app` and `opt/venv` subtree digests are identical in the three `8bf0823` amd64 deploy builds.

**Impact on reproducibility.**

- The app image is not bit-reproducible: the revision label, layer timestamps, the four files above
  and the amd64 layer mode all change the digest.
- In the small mode, the build host's container filesystem differs from the shipped layers in
  `/etc/group-` only.
- The SBOM and vulnerability results do not depend on the mode.
- Each build needs its own digest-scoped SEC-009 evidence, which is already how the PO renews the
  determinations.

**Possible remedy (proposal only; it would change the image and its digests).** In the apt layer,
remove the apt and dpkg logs and `ldconfig/aux-cache`. Remove `/etc/group-`, `/etc/gshadow-` and
the other backups after `useradd` (this also removes the metadata-only difference). Build with a fixed
`SOURCE_DATE_EPOCH` and BuildKit timestamp rewriting. DEV has not made this change; it needs PO
direction because it alters the release image recipe.

**Raw data:**

- `8bf0823`: `logs/run-8bf0823-amd64/` (large, job 156186421471, full sections),
  `logs/run-8bf0823-amd64-pr-large/10-build.log` (156186442533),
  `logs/run-8bf0823-amd64-pr-small/10-build.log` (156186433445), `logs/run-8bf0823-arm64/`;
- `20352af` (first export check, failed on `etc/group-`): `logs/run-20352af-pg19-{amd64,arm64}/10-build.log`;
- `2dbe965` (DEV-035, uncorrected tool): `logs/run-2dbe965-*`.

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
3. **Main integration**: the single path in section 7 (PR #2 at the accepted integration head),
   then a CI rerun on `main`.
4. **WP-010**: production signing keys, public release artifacts, and binding the signed SBOM to
   the exact candidate. The suite uses per-run synthetic keys.
5. **Optional**: reproducible app image builds (section 3 remedy, which also removes the
   `/etc/group-` metadata-only difference). This needs PO direction.
6. **Not covered**: public ACME CA issuance, Windows/macOS hosts and production deployment, all by
   scope.

## 6. Commands

```
# CI (GitHub-hosted, both architectures)
deploy.yml: AEGIS_TEST_FRONTEND_DIST=frontend/dist bash deploy/tests/run-deployment-tests.sh <work> <logs>
  section 10 (F-040): cid=$(docker create --network none IMAGE); docker export "$cid" -o FLAT.tar; docker rm "$cid"
                      docker save BASE -o BASE.tar
                      docker save IMAGE | python3 -I deploy/tests/layer-inventory.py 3 --base BASE.tar \
                          --skip opt/venv/,app/ --export FLAT.tar --known etc/group-
official-images.yml (workflow_dispatch): deploy/security/survey-official-images.sh
# DEV container
python3 -I deploy/tests/layer-inventory-test.py                       # 13/13 PASS (the 2dbe965 tool fails 5)
# synthetic image with whiteouts and hard links (python base + rm/mkdir/useradd/ln layers):
docker save wtest | python3 -I deploy/tests/layer-inventory.py 1 --export wflat.tar   # export-check MATCH, 0 differences
docker run --rm BASE stat -c '%n %s %y' /etc/group /etc/group-; sha256sum /etc/group /etc/group-
git merge-tree --write-tree origin/main HEAD                          # clean
```

## 7. Proposed main integration path

Corrected under COORD-20261220-PO-003. The two pull requests share one head but have different
bases:

| PR | Base | Head |
|---|---|---|
| [#2](https://github.com/Patgart/AEGIS/pull/2) | `main` at `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1` | `claude/project-thread-phgq1p` |
| [#3](https://github.com/Patgart/AEGIS/pull/3) | `codex/wp-001-discovery-review` at `1b511aea84b45904b4b7f1d21930a384edc9dfe260ee982ecda0f60c809d3700` | `claude/project-thread-phgq1p` |

`main`, `codex/wp-001-discovery-review` and `codex/wp-002-design-review` (PO governance head
`aee8688f68eb2529f53cb7c73778d4904f3a62ecd8195c63041b70ff6b46a615`) are all ancestors of the DEV
head, so the DEV head contains every commit of both bases. `git merge-tree --write-tree origin/main
HEAD` reports no conflict.

**Single proposed path (not performed):**

1. The PO records acceptance in a governance commit on `codex/wp-002-design-review`, built on the
   accepted DEV head. DEV merges it into `claude/project-thread-phgq1p`. The **integration head** is
   that commit: it contains the accepted implementation revision and the PO governance revision.
2. CI (ci, postgres-major-comparison, deploy) runs on the integration head on both architectures.
3. The authorised integrator merges **PR #2** into `main` at that exact head SHA, as a
   fast-forward (`main` is an ancestor, so no merge commit or new tree is needed and the tested tree
   is what lands on `main`).
4. PR #3 is not merged. It is closed as the review record once PR #2 has landed; its base
   branch is already contained in `main` at that point.
5. CI runs again on `main` before any release work.

Revisions for this submission (the governance revision changes when the PO records acceptance):

- implementation revision (tested): `8bf0823a865f5d4671425d687f6657868fe0fb6c29f292f6e183d059f300698d`;
- PO governance revision currently merged: `aee8688f68eb2529f53cb7c73778d4904f3a62ecd8195c63041b70ff6b46a615`
  (merge `081a7ca`);
- submitted DEV head: posted on PR #3 (documentation, logs and coordination on top of `8bf0823`).

The WP-002 blocker (F-018) and WP-010 signing still stand; this path only describes how an accepted
head would reach `main`.
