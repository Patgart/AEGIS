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
