# WP-002 exact-candidate readiness packet

Answers [COORD-20261220-PO-002](../../../project/AGENT_COORDINATION.md#coord-20261220-po-002--wp-002-exact-candidate-readiness),
refreshed under [COORD-20261220-PO-003](../../../project/AGENT_COORDINATION.md#coord-20261220-po-003--wp-002-image-inventory-evidence-correction)
(F-040 corrected diagnostics, exact-revision CI evidence, single main-integration path) and under
[COORD-20261220-PO-004](../../../project/AGENT_COORDINATION.md#coord-20261220-po-004--wp-002-export-evidence-and-recovery-verification)
(F-041 strict export evidence, arm64 recovery verification in [section 8](#8-recovery-verification-arm64-section-55-refusal)).

This is a disposable, branch-local development candidate. Evidence comes from GitHub-hosted CI and
the DEV container only. Nothing was merged, published or deployed to production. This packet asks
for review; it does not claim acceptance.

## 1. Candidate identification

| Item | Value |
|---|---|
| Tested revision | `89ef6534e0100f7726f51c8a2c3a1e520a7b2651a75b81a4b20cfc13aa4fc03e` (branch `claude/project-thread-phgq1p`, [PR #3](https://github.com/Patgart/AEGIS/pull/3)) |
| Changes since the PO-reviewed `8bf0823` | Test-only (F-041 and PO-004 recovery evidence): `deploy/tests/layer-inventory.py` (`--known` removed; strict `--export`; `--host-export` with the base-bound `--stale-backup`; `--manifest`; archive digest), its fixtures (20 cases), new `deploy/tests/clean-store-export.sh` (clean containerd namespace), the section 10 steps, the section 55 refusal replay, new `deploy/tests/stop-probe.sh` and workflow `stop-probe.yml`. Plus the PO governance merge `ac4fc52` (PO commits `6514928`, `7b21c4f`). The image recipe, runtime code (`aegisctl` included), Compose bundle, dispositions and contract are unchanged. |
| Main target | `main` at `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1`, an ancestor of the candidate. `git merge-tree --write-tree origin/main HEAD` reports no conflicts. |
| Integration proposal (not performed) | See [section 7](#7-proposed-main-integration-path). Single path: PR #2 (`claude/project-thread-phgq1p` → `main`) at the PO-accepted head; PR #3 stays a review vehicle and is not merged or closed by DEV. |
| ci | [50626427640](https://github.com/Patgart/AEGIS/actions/runs/50626427640): success, including layer-inventory fixtures 20/20, frontend SBOM fixtures 28/28, the schema check and ShellCheck. |
| postgres-major-comparison | [50626427578](https://github.com/Patgart/AEGIS/actions/runs/50626427578): success (PostgreSQL 19, sections 00–35, amd64 156215277134 and arm64 156215277453; both export checks MATCH). |
| deploy | [50626427620](https://github.com/Patgart/AEGIS/actions/runs/50626427620) (push): amd64 156215277066 and arm64 156215277450, each 760 ok and 2 mismatches, only the F-018 gates `image-db.grype` and `image-proxy.grype`. Pull-request duplicates: [50626432193](https://github.com/Patgart/AEGIS/actions/runs/50626432193) (amd64 156215427816: only F-018; arm64 156215428072 first attempt: F-018 plus one section 38 throttle check, see below; re-run re-run 156223012240: 760 ok, only the two F-018 gates (image `dda4640d…`, strict and build-host checks MATCH)) and [50626433765](https://github.com/Patgart/AEGIS/actions/runs/50626433765) (amd64 156215427201, arm64 156215427340: only F-018). |
| stop-probe | [50623821999](https://github.com/Patgart/AEGIS/actions/runs/50623821999) at `edbd1b7` (the probe script and workflow are unchanged since): amd64 and arm64, 150 iterations each, see section 8. |

**Section 38 on one arm64 attempt at `89ef653` (not caused by this change).** In job 156215428072 the
relay throttle step `relayW burst --n 6 --source 127.0.0.2 --expect-allowed 0:0` saw 1 of 6 requests
allowed (`xxxx.x`) right after a 40-request burst that allowed 7. The meta throttle is the accepted
best-effort, per-worker design (option C, PO-007): with two workers each keeps its own bucket, so a
request that lands on the less-used worker can still pass. Nothing in this submission touches section
38, the throttle or the app. The section passed in the other five `89ef653` builds. DEV re-ran the
single job. Log: `logs/run-89ef653-arm64-pr-attempt1/`. The assertion's sensitivity to worker
distribution is a test-fixture weakness; DEV proposes, for PO direction, to make the relay check
assert the shared-identity result over both workers (for example by draining both buckets first).
PO-005 recorded this as F-042. It is corrected under WP-003 at `a1ff461`, with one-worker identity proofs and
a retained two-worker aggregate: see [throttle-contrast.md](../wp-003-evidence/throttle-contrast.md).

**Section 55 on the first arm64 attempt at `8bf0823` (DEV-036 record, kept as reviewed; analysed in
[section 8](#8-recovery-verification-arm64-section-55-refusal)).** In job 156186421728 the
fault-injection step `ctlf kill:finalize-before-marker resolve` expected the injected kill (exit 137)
but `aegisctl` exited 4 first: `STOP_UNVERIFIED: writer container(s) still running (proxy
e6a3c0bf3632); the journal is kept`. The proxy container left over from the previous fault step
was still stopping, so `aegisctl` refused to continue, as designed (fail closed), and the following
log assertion failed with it. The section passed in the other five builds of `8bf0823` and in
`2dbe965`. DEV re-ran that single job. Log: `logs/run-8bf0823-arm64-push-attempt1/`.

Per-section results (identical on both architectures):

- 00: 12/0
- 10: 22/0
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
- 55: 30/0 (6 refusal-replay checks added)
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
| App image | `sha256:5b194c089486f1de6a9d777f2f2b22d3fbc440af7944573b8cecc3b70bb3bd4d` (push job 156215277066, small mode) | `sha256:39d38c87a78cbbf5d5d773335df8f87ff7446d8e47866d9424840d1806fda17e` (push job 156215277450, small mode) |
| App base pin | `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e`, libpq5 `17.12-0+deb13u1` | same |
| Compose `db` | `docker.io/library/postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1` | same index digest |
| Compose `proxy` | `docker.io/library/caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` | same |
| Compose `proxy-init` | `docker.io/library/busybox:1.37@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` | same |
| Scanner | Grype 0.122.1, DB built 2026-12-20T06:18:31Z, schema v6.1.11; Syft per `deploy/security/scanners.env` | same |
| SBOMs and reports | Run artifact `deploy-logs-*`: `app-image.cdx.json`, `app-candidate.cdx.json`, `image-{db,proxy,proxy-init}.cdx.json` and `*.grype.json`. The compact logs in `logs/run-89ef653-<arch>/` include the full Syft table, every raw match and the finding map. | same |

The app digests are new again (every build gives a new digest; section 3). The other builds of
`89ef653` have their own digests (table in section 3 and each `10-build.log`). Two things follow for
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
  `sys`, `etc/hosts`, `etc/hostname`, `etc/resolv.conf`, `etc/mtab`. At `8bf0823` any difference failed
  section 10 except a path named with `--known` (only `etc/group-`). PO-004 found that path-only
  exception too broad (F-041); it is replaced at `89ef653`, see "F-041" below.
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
`/etc/passwd` and `/etc/shadow` are identical in all builds. `8bf0823` reported this path as
`export-known` and did not fail on it, whatever its content (F-041).

**F-041 (COORD-20261220-PO-004): strict round trip and a bound build-host exception, at `89ef653`.**

- *Strict round trip of the shipped archive.* Section 10 saves the image (`docker save`), imports
  that archive with `ctr` into a new, empty containerd namespace, checks that the imported image is
  the built one (config digest equals Docker's image ID), mounts it read-only and archives the
  filesystem (`deploy/tests/clean-store-export.sh`). Nothing comes from the build host's layer store
  or BuildKit snapshots; containerd's unpacker rebuilds the filesystem from the archive's layer blobs.
  `layer-inventory.py --export` compares that with the layer-derived filesystem with **no exception**:
  any difference fails section 10.
- *Build-host comparison, kept.* `--host-export` compares `docker export` on the build host.
  `--stale-backup etc/group-:etc/group` accepts exactly one pair at `etc/group-`: the layers must
  hold the pinned base image's `/etc/group-` and the host export the base image's `/etc/group`.
  Both values are taken from the base image archive at run time and are printed (`stale-backup
  bound`); the binding is refused unless both base entries are regular files with the same mode,
  owner and size and different content. Other content, an absent entry, or a difference at any other
  path fails. The binding never applies to the strict comparison.
- *Fixtures* (`layer-inventory-test.py`, 20/20 in CI): the bound pair passes; a changed file of the
  same size at the bound path fails (the benign regression case PO-004 asked for); an absent entry
  fails; without `--stale-backup` the difference fails; the binding does not relax `--export`; a
  binding whose base entries do not qualify is refused; a difference at another path still fails.
- *Rejected approach.* A second `dockerd` with its own data root was tried first in the DEV
  container. Started with `--bridge none`, it deleted the host engine's `docker0` interface, so
  every later suite section would have lost its network. DEV switched to containerd namespaces.
- *Retained evidence.* Each run prints the saved archive's SHA-256, the clean-store and host export
  archive SHA-256s, per-directory digests (including `app` and `opt/venv`) and the SHA-256 of the full
  layer-derived listing, which is written to `app-rootfs-manifest.txt` in the run's log artifact.
  The archives themselves are still not retained.

**All builds of `89ef653` (strict clean-store check MATCH and build-host check MATCH in every one):**

| Job | Arch / mode | Size (bytes) | Image ID | `export-expected etc/group-` | Archive SHA-256 | Listing SHA-256 |
|---|---|---|---|---|---|---|
| deploy push 156215277066 | amd64 small | 183,609,350 | `5b194c08…bd4d` | yes | `2470b3b8…e938` | `1a308de3…cb5a` |
| deploy PR 156215427816 | amd64 large | 184,458,401 | `2b5429a5…1b68` | no | `c9f05296…7351` | `b158f0ba…e43c` |
| deploy PR 156215427201 | amd64 large | 184,458,401 | `4dfbb16a…2857` | no | `e592aa43…4249` | `a0b072b6…3d38` |
| PG19 156215277134 | amd64 large | 184,458,401 | `8d3c3005…62db` | no | `650613ac…f99d` | `1b4c6fc7…f162` |
| deploy push 156215277450 | arm64 small | 220,444,265 | `39d38c87…a17e` | yes | `4563eb5e…03af6` | `163f992a…d3d7` |
| deploy PR 156215427340 | arm64 small | 220,444,265 | `67b83bea…cff1` | yes | `dd40aebc…d1d5` | `75108471…5229` |
| PG19 156215277453 | arm64 small | 220,444,265 | `047cfbc5…43ef` | yes | `10b1b428…9600` | `0351049f…fb13` |

In every build `app` has digest `57e8f43e…7d07` and `opt/venv` `c061c6e1…0276` (6,789 entries,
28,637,103 bytes), the same values as at `8bf0823`. `usr` is `bd962453…` on amd64 and `d6339ec5…` on
arm64 in every build of that architecture. Listing digests differ per build because of the four
build logs/caches (below). Both amd64 modes and arm64 are covered at one revision.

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
- Proven at `89ef653` (F-041): the saved archive round-trips exactly through a clean store on both
  architectures and both amd64 modes; the build host differs only by the bound `etc/group-` pair, and
  only in the small mode.
- Evidence gap: the saved and exported archives (150–220 MB each) are deleted after the step and not
  retained. The committed logs keep their SHA-256s, every entry that differs from the base, the
  per-directory digests and the listing digest; the full listing is in the run's log artifact. To
  replay at a revision: build the image, then
  `AEGIS_TEST_DISPOSABLE=1 deploy/tests/clean-store-export.sh APP.tar "$(docker image inspect -f '{{.Id}}' IMAGE)" CLEAN.tar WORKDIR`
  and `python3 -I deploy/tests/layer-inventory.py 3 --base BASE.tar --skip opt/venv/,app/ --export CLEAN.tar --host-export HOST.tar --stale-backup etc/group-:etc/group --manifest LIST.txt < APP.tar`
  (`APP.tar` from `docker save IMAGE`, `HOST.tar` from `docker export` of `docker create IMAGE`,
  `BASE.tar` from `docker save` of the pinned base).

**What the final filesystem looks like (DEV-035 statement, kept for the record).** At `2dbe965` DEV
reported the same three groups of differences with the uncorrected tool. The corrected tool and the
engine export confirm that list; the `etc/group-` cause above replaces the earlier description.

**Cause (DEV-035 hypothesis, now partly confirmed).** The DEV-035 packet attributed the two modes to
BuildKit exporting `RUN` layers from the overlay upper directory or by comparing trees. The
`etc/group-` omission confirms that the small mode compares metadata, not content. The rest of the
hypothesis (which component chooses, and why) is not verified. Evidence that the packages, Python
closure, app code and frontend are identical in both modes:

- The Syft table and the raw match list are identical at `bccdce8`, `5a99007`, `2dbe965` and `8bf0823`.
- The `app` and `opt/venv` subtree digests are identical in all builds of `8bf0823` and `89ef653`.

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

- `89ef653`: `logs/run-89ef653-amd64/` (small, push job 156215277066, all sections),
  `logs/run-89ef653-arm64/` (push job 156215277450, all sections),
  `logs/run-89ef653-amd64-pr-large/10-build.log` (156215427816),
  `logs/run-89ef653-pg19-{amd64,arm64}/10-build.log`, `logs/run-89ef653-arm64-pr-attempt1/`
  (section 38 attempt);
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
                          --skip opt/venv/,app/ --export CLEAN.tar --host-export HOST.tar \
                          --stale-backup etc/group-:etc/group --manifest app-rootfs-manifest.txt
                      CLEAN.tar: deploy/tests/clean-store-export.sh APP.tar IMAGE_ID CLEAN.tar WORKDIR
stop-probe.yml (push/workflow_dispatch): AEGIS_TEST_DISPOSABLE=1 deploy/tests/stop-probe.sh 150 OUTDIR
official-images.yml (workflow_dispatch): deploy/security/survey-official-images.sh
# DEV container
python3 -I deploy/tests/layer-inventory-test.py                       # 20/20 PASS
AEGIS_TEST_DISPOSABLE=1 deploy/tests/clean-store-export.sh wtest.tar ID wclean.tar /tmp/csw   # identity ok, MATCH
AEGIS_TEST_DISPOSABLE=1 deploy/tests/stop-probe.sh 5 /tmp/probe        # NOT REPRODUCED (0 of 5)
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
`7b21c4fe7c9a63467775b627b9e09a498ba1791446c95ce59364a4815192b29c`) are all ancestors of the DEV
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

- implementation revision (tested): `89ef6534e0100f7726f51c8a2c3a1e520a7b2651a75b81a4b20cfc13aa4fc03e`;
- PO governance revision currently merged: `7b21c4fe7c9a63467775b627b9e09a498ba1791446c95ce59364a4815192b29c`
  (merge `ac4fc52`; includes the F-041 review commit `6514928`);
- submitted DEV head: posted on PR #3 (documentation, logs and coordination on top of `89ef653`).

The WP-002 blocker (F-018) and WP-010 signing still stand; this path only describes how an accepted
head would reach `main`.

## 8. Recovery verification: arm64 section 55 refusal

Answers the recovery item of COORD-20261220-PO-004 (ADM-012, ADR-033). The failed attempt stays on
record: `logs/run-8bf0823-arm64-push-attempt1/55-partial-and-resume.log` (job 156186421728).

**What happened.** After `kill:migrated` (the update was killed right after its migration job), the
next `resolve` must quiesce: stop any leftover writer (here the proxy) and prove none runs. It logged
`stopping leftover proxy container e6a3c0bf3632`, ran `docker stop -t 30`, listed the project's
running proxy containers again within the same second, still found it, and refused:
`STOP_UNVERIFIED: writer container(s) still running (proxy e6a3c0bf3632); the journal is kept`
(exit 4). The test expected the injected kill (137) at the next point, so it and the following log
check mismatched. The next `resolve` in the same job found no running proxy, finished the
interrupted update ("the migration job had completed; finalizing the update") and the section's
later checks passed.

**Invariants on refusal: deterministic replay, every run (new in section 55).** Right after
`kill:migrated`, a test-only `docker` shim on `PATH` turns `docker stop` into a no-op, so the proxy
really keeps running. Checks, all passing on amd64 and arm64 at `89ef653` (and at `19cc240`):

- `resolve` exits 4 with `STOP_UNVERIFIED: writer container(s) still running (proxy <id>); the
  journal is kept`;
- the journal file's SHA-256, its step (`migrating`), the update marker (`<open>`) and the running
  app/proxy/migrate container counts (0/1/0) are identical before and after the refusal: nothing was
  started, selected, restored or finalized;
- with the shim gone, the next `resolve` stops the proxy (`stopping leftover proxy container`), takes
  the recovery path ("the migration job had completed") and the existing finalization fault and
  resume checks pass, ending with the update marker `completed`.

So the refusal path is the supported, fail-closed behaviour, and recovery succeeds once quiescence
is established.

**Engine probe (bounded, disposable; workflow `stop-probe`, run 50623821999).** It repeats the exact
`docker stop -t 30` then `docker ps` pair against a container shaped like the Compose proxy (official
Caddy pin, restart unless-stopped, published loopback port, read-only, no capabilities, UID 10002,
Compose labels), 150 times per runner on Docker 28.0.4:

| Runner | Iterations | Stop time (ms) min / median / max | Still listed, not exited or stop error |
|---|---|---|---|
| ubuntu-24.04 (amd64) | 150 | 74 / 100 / 123 | 0 |
| ubuntu-24.04-arm (arm64) | 150 | 152 / 178 / 303 | 0 |

**Classification.** The refusal is supported recovery behaviour, not a defect: `aegisctl` must not
continue while a writer may still run, and it kept the journal and recovered on the next run. The
trigger, a proxy still listed as running after `docker stop` returned, is not reproduced: 0 of 300
engine iterations, and no other section 55 run at `8bf0823`, `19cc240` or `89ef653` refused. Its cause is unknown. `aegisctl` discards the
exit status and output of that `docker stop`, so the original run has no further diagnostics. DEV
requests no production change. For PO direction, two optional `aegisctl` changes would improve
diagnosis without weakening the refusal: log the `docker stop` exit status and error output when the
re-listing still finds the container, and re-list for a short bounded time before refusing. Both
would change product code and are not implemented.
