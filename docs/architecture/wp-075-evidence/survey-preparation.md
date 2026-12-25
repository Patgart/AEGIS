# WP-075 official-image survey: preparation for the 23 December recheck (COORD-20261220-PO-007)

| Field | Value |
|---|---|
| Status | Preparation, DEV, 2026-12-20. Monitoring evidence only. No pin, policy, disposition or Compose change. |
| Finding / gate | F-018 (High, WP-075). Under the DEC-060 follow-up it gates only acceptance and integration of the WP-075 implementation commit and the v1.0 release. |
| Recheck | 2026-12-23 05:17 UTC (06:17 Europe/Berlin) |

## 1. What was confirmed

| Item | State |
|---|---|
| Compose pins (`deploy/bundle/compose.yaml`) | postgres `18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1`, caddy `2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7`, busybox `1.37@sha256:5b0da975…` (unchanged since DEC-057). The current `postgres:18-trixie` tag already resolves to a newer index (`5bf055c7…` on 2026-12-20), so the survey checks the newest upstream build, not the pin. |
| Candidate list | `deploy/security/official-image-candidates.txt`: PostgreSQL 18/19 (trixie, bookworm, alpine), Caddy 2 (default, alpine), BusyBox 1.37/1.38 variants. Unchanged. |
| Platform jobs | `official-images.yml` matrix `ubuntu-24.04` (amd64) and `ubuntu-24.04-arm` (arm64), `fail-fast: false`, 60 min timeout. |
| Scanners | Syft `anchore/syft@sha256:e97e20b6…`, Grype `anchore/grype@sha256:66158370…` (0.122.1), from `deploy/security/scanners.env`. |
| Scanner database | Downloaded fresh per job. The last run (2026-12-20, run [50600413110](https://github.com/Patgart/AEGIS/actions/runs/50600413110)) used DB built 2026-12-20T06:18:31Z, schema v6.1.11, valid on both platforms. Each gate output records the DB identity. |
| Artifact retention | Artifacts `official-images-ubuntu-24.04` and `official-images-ubuntu-24.04-arm` are kept for 30 days (`retention-days: 30`). The 2026-12-20 artifacts expire 2027-01-19. The job log prints the summary, every gate output and (from this revision) the undisposed-finding lists and manifest digests. Its retention is the repository's log setting, which this DEV environment cannot read (the Actions retention API is blocked by the proxy). |
| **Trigger** | The workflow's weekly `schedule` (Mon 05:17 UTC) **does not fire**: GitHub runs scheduled workflows only from the default branch, and `main` does not contain `official-images.yml` (checked 2026-12-20). Every survey so far was a push or a manual dispatch on the DEV branch. The 23 December recheck is therefore a `workflow_dispatch` on `claude/project-thread-phgq1p`. DEV's scheduled check-in (2026-12-23 05:20 UTC, enabled and confirmed 2026-12-20) dispatches it and reports the result. Where that check-in's older note mentions re-pinning a passing digest, COORD-20261220-PO-007 takes precedence: a passing candidate is submitted for PO review first. Integrating the workflow into `main` remains with the main-integration decision. **Dispatch verified (COORD-20261220-PO-009):** `workflow_dispatch` on `claude/project-thread-phgq1p` ran as [50660872782](https://github.com/Patgart/AEGIS/actions/runs/50660872782) (2026-12-20, head `ab4c2d8`, success on both platforms). **Fallbacks**, in order: (1) re-dispatch once if the first dispatch is rejected or the run fails for infrastructure reasons (for example Docker Hub rate limits), using a single job rerun (`POST actions/jobs/<id>/rerun`); (2) a DEV push that changes `deploy/security/**` or the workflow file triggers the same survey by `push`; (3) if GitHub Actions is unavailable, DEV records the outage and the PO decides on a new date. The survey cannot run in the DEV container (the Grype DB host and GHCR blobs are blocked there), so no local result replaces the CI run. |

## 2. Survey output added (this revision)

`deploy/security/survey-official-images.sh` now records, per image and platform:

- the **platform manifest digest** inside the index (from `docker buildx imagetools inspect --raw`, attestation manifests excluded; the job fails if there is not exactly one match), next to the index digest that a Compose pin names and the image ID;
- the **Grype DB identity** taken from the gate output;
- the **exact outstanding Critical/High findings**: the gate lines without a disposition, in `<image>.outstanding.txt` (printed in the job log and kept in the artifact), with their count in `summary.json` and `summary.md`.

The push of this revision runs the survey (path trigger), which gives the first output in the new format before the recheck.

## 3. Last complete survey before this change (2026-12-20, DB 2026-12-20T06:18:31Z)

Index digest and image ID shortened. "Undisposed" counts the gate's Critical/High lines with `disposition=MISSING`. amd64 job [156133836448](https://github.com/Patgart/AEGIS/actions/runs/50600413110/job/156133836448), arm64 job [156133836286](https://github.com/Patgart/AEGIS/actions/runs/50600413110/job/156133836286).

### amd64

| tag | platform | index digest | image ID | Critical/High | undisposed | gate |
|---|---|---|---|---|---|---|
| postgres:18-trixie | linux/amd64 | sha256:5bf055c7e002… | sha256:d476eb14946f… | 152 | 152 | fail |
| postgres:18-bookworm | linux/amd64 | sha256:d010eedf02d9… | sha256:5b9bcddf45e7… | 167 | 167 | fail |
| postgres:18-alpine | linux/amd64 | sha256:8b91ad9fee48… | sha256:3489980cd9c3… | 47 | 47 | fail |
| postgres:19-trixie | linux/amd64 | sha256:f8f9045d6c44… | sha256:aaedd39cfb96… | 152 | 152 | fail |
| postgres:19-bookworm | linux/amd64 | sha256:4883da92f578… | sha256:9487e36582e5… | 167 | 167 | fail |
| postgres:19-alpine | linux/amd64 | sha256:6b82e2d3451f… | sha256:c1832a53d85e… | 47 | 47 | fail |
| caddy:2 | linux/amd64 | sha256:ba5419d52b77… | sha256:5813f7eb9b94… | 43 | 42 | fail |
| caddy:2-alpine | linux/amd64 | sha256:003a97808e78… | sha256:5813f7eb9b94… | 43 | 43 | fail |
| busybox:1.37 | linux/amd64 | sha256:5b0da975d434… | sha256:6829467b9c16… | 0 | 0 | pass |
| busybox:1.38 | linux/amd64 | sha256:850f8d5ddea5… | sha256:62fb3ecf4ae7… | 3 | 3 | fail |
| busybox:1.38-glibc | linux/amd64 | sha256:850f8d5ddea5… | sha256:62fb3ecf4ae7… | 3 | 3 | fail |
| busybox:1.38-musl | linux/amd64 | sha256:d08c8fa1bd2f… | sha256:5b73c4977e02… | 3 | 3 | fail |
| busybox:1.38-uclibc | linux/amd64 | sha256:b2e35951f725… | sha256:9e0a645bc4cf… | 3 | 3 | fail |

### arm64

| tag | platform | index digest | image ID | Critical/High | undisposed | gate |
|---|---|---|---|---|---|---|
| postgres:18-trixie | linux/arm64 | sha256:5bf055c7e002… | sha256:644959e2c789… | 152 | 152 | fail |
| postgres:18-bookworm | linux/arm64 | sha256:d010eedf02d9… | sha256:98eef11468ab… | 167 | 167 | fail |
| postgres:18-alpine | linux/arm64 | sha256:8b91ad9fee48… | sha256:cb8dc84633e5… | 47 | 47 | fail |
| postgres:19-trixie | linux/arm64 | sha256:f8f9045d6c44… | sha256:a09de41b8d74… | 152 | 152 | fail |
| postgres:19-bookworm | linux/arm64 | sha256:4883da92f578… | sha256:01a636b9f1ef… | 167 | 167 | fail |
| postgres:19-alpine | linux/arm64 | sha256:6b82e2d3451f… | sha256:c726edfe76fa… | 47 | 47 | fail |
| caddy:2 | linux/arm64 | sha256:ba5419d52b77… | sha256:6e5bf6e6409f… | 43 | 42 | fail |
| caddy:2-alpine | linux/arm64 | sha256:003a97808e78… | sha256:6e5bf6e6409f… | 43 | 43 | fail |
| busybox:1.37 | linux/arm64 | sha256:5b0da975d434… | sha256:a820ce839666… | 0 | 0 | pass |
| busybox:1.38 | linux/arm64 | sha256:850f8d5ddea5… | sha256:315a862e3ba9… | 3 | 3 | fail |
| busybox:1.38-glibc | linux/arm64 | sha256:850f8d5ddea5… | sha256:315a862e3ba9… | 3 | 3 | fail |
| busybox:1.38-musl | linux/arm64 | sha256:d08c8fa1bd2f… | sha256:b48de2664ac0… | 3 | 3 | fail |
| busybox:1.38-uclibc | linux/arm64 | sha256:b2e35951f725… | sha256:01b470a722bf… | 3 | 3 | fail |

Only BusyBox 1.37 (the current pin) passes. No PostgreSQL or Caddy candidate passes on either platform, so F-018 stays open. Most of the PostgreSQL findings with fixes are Go standard-library findings in `gosu` (go1.24.6).

## 4. Recheck procedure (2026-12-23)

1. `gh api -X POST repos/Patgart/AEGIS/actions/workflows/official-images.yml/dispatches -f ref=claude/project-thread-phgq1p` at the 05:20 UTC check-in (the survey resolves tags at run time, so the three minutes do not change what is surveyed).
2. From both job logs, record per platform: tag, index digest, platform manifest digest, image ID, Grype DB built time and schema, matches, Critical/High, undisposed Critical/High (exact list) and gate result.
3. If a PostgreSQL and a Caddy candidate pass on both architectures, submit them with a compatibility plan (PostgreSQL 18.7 baseline: same major version, or a major upgrade plan; Caddy configuration unchanged) and a disposable smoke and recovery plan (deployment suite with the candidate pins, sections 00–99, plus the update and restore cases), for PO review. Do not change the pins before that review.
4. If the gates still fail, keep the exact failed evidence in `docs/architecture/wp-075-evidence/` and report the next upstream trigger (the next survey, or the release of an upstream PostgreSQL/Caddy image built with a fixed Go toolchain).

## 5. First survey in the new format (push of `36c0201`, 2026-12-20)

Run [50655913249](https://github.com/Patgart/AEGIS/actions/runs/50655913249): amd64 job 156307687723 and arm64 job 156307687470, both passed (the workflow records gate results and does not fail on them). Grype DB built 2026-12-20T06:18:31Z (schema v6.1.11) on both platforms. The results equal the 2026-12-20 morning run, with platform manifest digests now recorded.

- Summaries: [amd64](logs/survey-36c0201-amd64/summary.md) and [arm64](logs/survey-36c0201-arm64/summary.md), with the index digest, platform manifest digest, version, counts, gate result and DB for every candidate.
- Platform manifest digests: `logs/survey-36c0201-<arch>/<image>.manifest.txt`.
- Exact outstanding Critical/High findings for the tags behind the current pins: `postgres_18-trixie.outstanding.txt` (152 per platform), `caddy_2.outstanding.txt` (42 per platform) and `busybox_1.37.outstanding.txt` (none). The lists for the other candidates are in the job logs and artifacts.

| Role | Tag (current index) | amd64 manifest | arm64 manifest | Undisposed Critical/High (amd64/arm64) | Gate |
|---|---|---|---|---|---|
| db | `postgres:18-trixie@sha256:5bf055c7…` | `sha256:07315615d76e…` | `sha256:3f8da32bcff2…` | 152 / 152 | fail |
| proxy | `caddy:2@sha256:ba5419d52b77…` (= Compose pin) | `sha256:fc9cbc100585…` | `sha256:9ee998103a2b…` | 42 / 42 | fail |
| proxy-init | `busybox:1.37@sha256:5b0da975d434…` (= Compose pin) | `sha256:aa0fa572d063…` | `sha256:049bef498eca…` | 0 / 0 | pass |

The PostgreSQL Compose pin (`768da55b…`) is older than the current `18-trixie` index. The survey looks for a newer passing candidate. The deployment suite (section 90) scans the pinned image itself and fails it as F-018. No candidate PostgreSQL or Caddy image passes on either architecture, so F-018 stays open. Next trigger: the 2026-12-23 recheck.

## 6. Recheck of 23 December 2026 (COORD-20261220-PO-007, dispatched at the 05:20 UTC check-in)

Run [51255324846](https://github.com/Patgart/AEGIS/actions/runs/51255324846) (`workflow_dispatch` on
`claude/project-thread-phgq1p` at `9351f24`, created 2026-12-23T05:20:52Z): amd64 job 158324242856
and arm64 job 158324243290, both completed (the workflow records gate results and does not fail on
them). Grype DB built **2026-12-22T06:20:55Z**, schema v6.1.11, valid, on both platforms (no newer
database had been published at run time). Summaries with the index digest, platform manifest
digest, version, counts, gate result and DB for every candidate:
[amd64](logs/survey-9351f24-amd64/summary.md), [arm64](logs/survey-9351f24-arm64/summary.md);
platform manifests and the exact outstanding lists for the tags behind the current pins in
`logs/survey-9351f24-<arch>/`.

| Role | Tag (current index) | amd64 manifest | arm64 manifest | Undisposed Critical/High (amd64/arm64) | Fixable Critical/High | Gate |
|---|---|---|---|---|---|---|
| db | `postgres:18-trixie@sha256:5bf055c7…` | `sha256:07315615d76e…` | `sha256:3f8da32bcff2…` | 152 / 152 | 38 | fail |
| db | `postgres:18-bookworm@sha256:d010eedf…` | `sha256:6cac465fdb2d…` | `sha256:cbf115aa75eb…` | 166 / 166 | 38 | fail |
| db | `postgres:18-alpine@sha256:8b91ad9f…` | `sha256:e36f9d7e8a6e…` | `sha256:b9b4c4309aca…` | 48 / 48 | 48 | fail |
| db | `postgres:19-trixie@sha256:a3b48114…` (index changed, platform manifests unchanged) | `sha256:d455254c50c6…` | `sha256:d6722b8662a9…` | 152 / 152 | 38 | fail |
| db | `postgres:19-bookworm@sha256:4883da92…` | `sha256:f421e087ff12…` | `sha256:36a262dd8ae8…` | 166 / 166 | 38 | fail |
| db | `postgres:19-alpine@sha256:6b82e2d3…` | `sha256:89b4108c50af…` | `sha256:0a6a3fe9e27c…` | 48 / 48 | 48 | fail |
| proxy | `caddy:2@sha256:ba5419d52b77…` (= Compose pin) | `sha256:fc9cbc100585…` | `sha256:9ee998103a2b…` | 42 / 42 | 42 | fail |
| proxy | `caddy:2-alpine@sha256:003a9780…` | `sha256:fc9cbc100585…` | `sha256:9ee998103a2b…` | 43 / 43 | 42 | fail |
| proxy-init | `busybox:1.37@sha256:5b0da975d434…` (= Compose pin) | `sha256:aa0fa572d063…` | `sha256:049bef498eca…` | 0 / 0 | 0 | pass |
| proxy-init | `busybox:1.38` (all variants) | — | — | 3 / 3 | 0 | fail |

**Result: no PostgreSQL or Caddy candidate passes on either platform; F-018 stays open, the gate
is kept and nothing is re-pinned** (PO-007: passing candidates go to PO review first). Compared with
the 20 December survey: every platform manifest is unchanged, so no upstream image was rebuilt; the
`postgres:19-trixie` index digest changed without a platform change; the count changes (bookworm
167 → 166, alpine 47 → 48) come from the newer scanner database, not from new images. The exact
outstanding lists for `postgres:18-trixie` (152) and `caddy:2` (42) are byte-identical to the
20 December lists. The deployment suite keeps scanning the pinned `postgres:18-trixie@sha256:768da55b…`
and `caddy:2@sha256:ba5419d5…` and fails them as F-018 (DEV-068 accounting: 2 mismatches per
platform).

Next upstream trigger: an official PostgreSQL image with `gosu` rebuilt on a fixed Go toolchain and a
Caddy release built with a fixed Go toolchain; the next survey is at the PO's direction.

## 7. Survey after the Grype database change (PO-004 item 4, DEV-095)

PO-004 asked for a refreshed official digest survey because the scanner database changed (Grype DB
built **2026-12-25T06:20:05Z**, schema v6.1.11). Run
[51780024197](https://github.com/Patgart/AEGIS/actions/runs/51780024197) (`workflow_dispatch` on
`claude/project-thread-phgq1p` at `482863c`): amd64 job 160077074954 and arm64 job 160077074716,
both completed. Summaries: [amd64](logs/survey-482863c-amd64/summary.md),
[arm64](logs/survey-482863c-arm64/summary.md); platform manifests and the exact outstanding lists for
the tags behind the current pins in `logs/survey-482863c-<arch>/`.

| Role | Tag (current index) | Undisposed Critical/High (amd64/arm64) | Change from 23 Dec | Fixable Critical/High | Gate |
|---|---|---|---|---|---|
| db | `postgres:18-trixie@sha256:5bf055c7…` | 155 / 155 | +3 | 38 | fail |
| db | `postgres:18-bookworm@sha256:d010eedf…` | 168 / 168 | +2 | 38 | fail |
| db | `postgres:18-alpine@sha256:8b91ad9f…` | 48 / 48 | 0 | 48 | fail |
| db | `postgres:19-trixie@sha256:a3b48114…` | 155 / 155 | +3 | 38 | fail |
| db | `postgres:19-bookworm@sha256:4883da92…` | 168 / 168 | +2 | 38 | fail |
| db | `postgres:19-alpine@sha256:6b82e2d3…` | 48 / 48 | 0 | 48 | fail |
| proxy | `caddy:2@sha256:ba5419d52b77…` (= Compose pin) | 57 / 57 | +15 | 42 | fail |
| proxy | `caddy:2-alpine@sha256:003a9780…` | 58 / 58 | +15 | 42 | fail |
| proxy-init | `busybox:1.37@sha256:5b0da975d434…` (= Compose pin) | 0 / 0 | 0 | 0 | pass |
| proxy-init | `busybox:1.38` (all variants) | 3 / 3 | 0 | 0 | fail |

Every platform manifest file is byte-identical to the 23 December survey on both platforms, so no
upstream image was rebuilt; all count changes come from the scanner database. Exact deltas in the
outstanding lists (`diff` of the sorted 9351f24 and 482863c lists, identical on both platforms):

- `postgres:18-trixie` +3 High: CVE-2026-120664 in `libssl3t64`, `openssl` and
  `openssl-provider-legacy` 3.5.10-1~deb13u1 (deb, `wont-fix`). This is the same advisory that has
  failed the app-image gate since the database of 2026-12-23 (WP-010 G-7, DEC-063); the
  22 December database used by the previous survey did not have it. No new advisory.
- `caddy:2` +15 High: curl 8.23.0-r0 (apk, fix unknown): CVE-2026-111483, -111484, -111878,
  -111950 … -111954, -115528, -115529, -124332, -124334, -124335, -125700, -125701. The same 15
  appear in the deployment suite's section 90 scan of the pinned Caddy image (DEV-095 accounting).
  AEGIS does not run curl in the proxy container (no health check uses it). Tracked under
  F-018/WP-075; no disposition.

**Result: no PostgreSQL or Caddy candidate passes on either platform; F-018 stays open, nothing is
re-pinned and no disposition is added.** Retest triggers: an Alpine curl fix in a rebuilt Caddy
image, a Debian trixie OpenSSL or SQLite fix in a rebuilt PostgreSQL image, or the next Grype
database change, at the PO's direction.
