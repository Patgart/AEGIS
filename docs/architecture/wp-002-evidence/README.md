<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-002 deployment design probe (disposable)

Discovery evidence for COORD-20261214-PO-007, the corrections in COORD-20261214-PO-008 and the recovery-contract correction in COORD-20261214-PO-010 (F-014). It is not product code and not a release artifact. All data, secrets, certificates and CAs are synthetic and generated per run. No public ACME CA is contacted.

## Contents

| Path | Purpose |
|---|---|
| `probe.sh` | Runner. Reuses the WP-001 fail-closed preflight from `../wp-001-evidence/replay-lib.sh` (generated project name, refusal on failed inventory, per-run scratch). Every step has an expected exit status (`=N`, `!0`, or `~` for informational); mismatches go to `expectations.txt` and the run exits 1. Teardown removes only this run's project, fixture container and image tag |
| `probe-app/` | Synthetic Django 6.1.4 project. `requirements.lock`: pure `psycopg` (design variant); `requirements-binary.lock`: binary wheel for offline debugging in the DEV container only. `libpq5.version`: exact Debian `libpq5` pin. `Dockerfile`: `PSYCOPG_VARIANT=system` (default) or `binary`, explicit final-stage file list. `deployprobe/releases.py`: release manifests. Management commands `migrate_locked` (advisory lock, migration integrity hashes), `role_check`, `schema_state` (state, or `--artifact` for migration file hashes), `release_gate` (`--mode update|recovery`, bound to the installer's update record). `probepartial/migrations_fixed/`: the corrected `partialfix` release (byte-identical `0001`) |
| `probe-stack/compose.yaml` | Candidate topology: `db`, `migrate`, `app`, `proxy-init`, `proxy` |
| `probe-stack/db-init/` | First-run principal setup (F-010) and the installer-owned `aegis_ops` schema (installation ID, update markers, recovery attestations; F-014) |
| `probe-stack/caddy/` | Caddyfile with `AEGIS_PROXY_MODE` (integrated, relay) and `AEGIS_TLS_MODE` (files, internal, acme, acme-private) snippets |
| `probe-stack/compose.acme-fixture.yaml`, `acme-fixture/` | Test fixture: local ACME CA (Caddy `acme_server`) |
| `probe-stack/operator-proxy/nginx.conf` | Test fixture: an operator's existing reverse proxy (nginx) for relay mode |
| `logs/run-71a811c-amd64/`, `logs/run-71a811c-arm64/` | Raw logs of the recorded r3 runs (sections 00–99 including 73), `console.txt` and the Syft package table |
| `logs/run-9d8dfd0-amd64/`, `logs/run-9d8dfd0-arm64/` | Raw logs of the r2 runs reviewed in PO-010 (kept for history) |
| `logs/run-41f7876/` | Raw logs of the r1 run reviewed in PO-008 (kept for history) |
| `exact-candidate-readiness.md`, `logs/run-2dbe965-{amd64,arm64}/`, `logs/run-2dbe965-amd64-rerun/`, `logs/run-2dbe965-pg19-amd64/` | COORD-20261220-PO-002 readiness packet for the product deployment suite at `2dbe965`: candidate identity, criteria map, amd64 image-size account (layer inventory), official-image gate results and survey. Per-run generated keys redacted. |
| `logs/run-8bf0823-{amd64,arm64}/`, `logs/run-8bf0823-amd64-pr-{large,small}/`, `logs/run-8bf0823-pg19-amd64/`, `logs/run-8bf0823-arm64-push-attempt1/`, `logs/run-20352af-pg19-{amd64,arm64}/` | COORD-20261220-PO-003 (F-040): corrected layer inventory with the engine export cross-check, both amd64 modes at `8bf0823`, the first export check at `20352af` that found `etc/group-`, and the section 55 timing refusal on one arm64 attempt. Packet sections 1, 3 and 7 updated. Per-run generated keys redacted. |
| `logs/run-89ef653-{amd64,arm64}/`, `logs/run-89ef653-amd64-pr-large/`, `logs/run-89ef653-pg19-{amd64,arm64}/`, `logs/run-89ef653-arm64-pr-attempt1/` | COORD-20261220-PO-004 (F-041): strict clean-store round trip and base-bound build-host check for every build of `89ef653`, the section 55 refusal replay, and the section 38 throttle check on one arm64 attempt. Packet sections 1, 3 and 8. Per-run generated keys redacted. |
| `../../../.github/workflows/wp002-deployment-probe.yml` | Discovery-only workflow that runs the probe on disposable GitHub-hosted runners |

## Recorded r3 runs (F-014)

- **Probe input revision:** `71a811c783b4e95d70aa03ea7ff3d264c0cb61c07134fdf055e3caf3c7a5f43b`.
- **Where:** GitHub Actions run [49346505621](https://github.com/Patgart/AEGIS/actions/runs/49346505621), workflow `wp002-deployment-probe`, on 2026-12-14 17:20–17:25 UTC, with `shell: bash` (pipefail).
  - amd64: job 151855699358, `ubuntu-24.04`, Docker 28.0.4, IPv4.
  - arm64: job 151855698851, `ubuntu-24.04-arm`, Docker 28.0.4, IPv4.
- **Command and log extraction:** as for r2 below.
- **Overall:** both consoles end with `all checked steps matched their expected exit status` (192 checked steps per architecture). Sections 00–50 and 80–99 gave the same results as r2 (same scan totals: 214 matches, 0 Critical, 64 High, none fixable), except that section 35 now checks 28 matrix items per role instead of 24: the runtime role cannot write the migration integrity table or the `aegis_ops` tables and can read `aegis_ops`; the migrator can write the integrity table and has no access to `aegis_ops`. 57 PASS, 0 FAIL on each architecture.

Every update scenario first captures an update record with the app stopped: zero runtime sessions, a new update marker, the state read with the previous release, migration file hashes of both artifacts, `pg_dump -Fc` with its SHA-256 and catalogue digest.

| Section | Gate decisions (same on amd64 and arm64) |
|---|---|
| 60 upgrade 1→2 | Record captured; migrate-first applies release 2 with integrity rows; 200; runtime matrix 28/28 PASS on the new table |
| 70 atomic failure | `PREVIOUS_EXACT` (0). One row changed: `RESTORE_REQUIRED` (3), `changed content: ['probecore_item']`. Reverted: `PREVIOUS_EXACT` (0). The previous update's record on the same database: `STOP_UNVERIFIED` (4), only `stale or foreign record`. Release 2 restarted after the allow decision |
| 71 partial release | `PREVIOUS_COMPATIBLE` (0). Fresh restore into `aegis_r1`: backup verified, restored, attested, recovery gate `RESTORED_VERIFIED` (0) **before** cutover, then 200. Resume of the retained database with `partialfix` applied only `0002` |
| 72 non-atomic release | `RESTORE_REQUIRED` (3): shape changed, non-atomic attempted. Fresh restore into `aegis_r2`: `RESTORED_VERIFIED` (0) before cutover, then `/readyz` and `/items` 200 |
| 73 evidence binding | All `STOP_UNVERIFIED` (4): empty record; tampered record (digest); foreign installation; `aegis_r1` record against `aegis_r2` (wrong database, name and OID); stale record on another database (stale plus wrong database); `partial` record with the `partialfix` image (release, artifact and integrity); recovery gate on the updated database (same OID, no attestation); unattested restore `aegis_rx`; attested restore with one modified row (data differs). Corrupted backup: `REFUSED: backup file does not match the recorded digest`, exit 1, `aegis_rc` not created (count 0). Live service still 200 |

The r2 plain-`up` contrast (502 for a failing release) was removed from section 70; the r2 logs keep it.

## Recorded r2 runs (reviewed in PO-010)

- **Probe input revision:** `9d8dfd02c06b1894ebf1c7ab4c6f0c82cdfb2948ab22b7b6f73cf7e7f87e179d`.
- **Where:** GitHub Actions run [49335905447](https://github.com/Patgart/AEGIS/actions/runs/49335905447), workflow `wp002-deployment-probe`, on 2026-12-14 16:31–16:36 UTC.
  - amd64: job 151817537521, `ubuntu-24.04`, Docker 28.0.4, IPv4.
  - arm64: job 151817538335, `ubuntu-24.04-arm`, Docker 28.0.4, IPv4.
- **Why hosted runners:** the Debian archive (for `libpq5`) and the Grype database host are not reachable from the DEV container. The runners are discarded after each job.
- **Command** (workflow step; the scratch and log directories must be new and outside the checkout):

```sh
sudo env "PATH=$PATH" AEGIS_PROBE_DISPOSABLE=1 AEGIS_PROBE_PSYCOPG=system \
  bash docs/architecture/wp-002-evidence/probe.sh docs/architecture/wp-002-evidence \
  "$RUNNER_TEMP/probe-scratch" "$RUNNER_TEMP/probe-logs"
```

- **Log extraction:** the artifact download host is blocked from the DEV container, so the committed files were split from the job logs (`gh api repos/Patgart/AEGIS/actions/jobs/<id>/logs`, "Print raw logs" groups) with timestamps and colour codes removed. Content is otherwise unchanged.
- **Overall:** both consoles end with `all checked steps matched their expected exit status` (174 checked steps per architecture).
  - In this run the workflow step lacked `pipefail`, so the job's green status alone did not prove the probe's exit status; the console line does. The workflow now sets `shell: bash` (`-eo pipefail`).

| Section | amd64 | arm64 |
|---|---|---|
| 10 build (system libpq) | PASS: `libpq5 17.12-0+deb13u1` from `trixie`/`trixie-security`, `.deb` SHA-256 from the signed index; `impl=python libpq=170012`; no `psycopg_binary`; ten added Debian packages; no build artifacts or pip in the image; 179 MB, user 10001 | PASS, same; 215 MB |
| 30 install, integrated, custom cert | PASS: 200 with the synthetic CA, curl exit 60 without; header sanitisation PASS | PASS |
| 35 database principals | PASS: runtime 24/24 and migrator 24/24 matrix items; app `migrate` denied (42501); bootstrap TCP login rejected by `pg_hba`; per-container secrets | PASS |
| 40 privilege and network | PASS 5/5 services; app no default route, DNS and TCP egress fail; db and app not published | PASS |
| 50 concurrent migrations | PASS: second job waited, no duplicate rows | PASS |
| 60 upgrade 1→2 | PASS: known state and dump recorded, migrate-first, 200; runtime matrix PASS on the new table | PASS |
| 70 atomic failure | PASS: nothing applied; previous 200; failed release 503; gate `PREVIOUS_EXACT`; plain `up` 502 (expected, finding from r1); recovery 200 | PASS |
| 71 partial release | PASS: `0001` committed, `0002` failed; previous 200 (`/readyz`, `/items`); failed release 503 pending `0002`; gate `PREVIOUS_COMPATIBLE`; fresh restore into `aegis_r1` matched record, switched, 200, gate `PREVIOUS_EXACT`; resume with corrected release applied only `0002` | PASS |
| 72 non-atomic release | PASS: rename committed, not recorded; previous `/readyz` 200 but `/items` 500; gate `RESTORE_REQUIRED` (exit 3); fresh restore into `aegis_r2` matched record, 200, gate `PREVIOUS_EXACT` | PASS |
| 80 relay with real nginx | PASS: via nginx 200 and sanitised headers; direct without client cert and with rogue CA cert: curl exit 56; trusted client cannot inject headers; foreign Host 421; app unpublished, no egress | PASS |
| 85 internal CA | PASS | PASS |
| 86 ACME | PASS: one issuer per mode in `caddy adapt`; certificate issued by the local ACME CA fixture (issuer `AEGIS probe ACME fixture CA - ECC Intermediate`, SAN `aegis.test`) and served with HTTPS 200 | PASS |
| 90 SBOM and scan | Syft 2,800 components (libpq closure as Debian packages); Grype DB v6.1.10 built 2026-12-14T06:33Z: 214 matches, 0 Critical, 64 High (63 `wont-fix`, 1 `not-fixed`), 0 fixable High | 2,799 components; same scan totals |
| 99 teardown | PASS: no containers or volumes left; image tag removed | PASS |

## Development runs (not recorded evidence)

- r3: local runs in the DEV container with `AEGIS_PROBE_PSYCOPG=binary` while writing the F-014 changes; the last one, before the push of the recorded revision, matched every expectation.

- Four local runs in the DEV container with `AEGIS_PROBE_PSYCOPG=binary` (Docker 29.9.3, amd64) while writing the probe. They found and fixed: a non-readable bootstrap secret in the `pg_hba` test (root without `CAP_DAC_OVERRIDE`), a Host check that ignored the port, `docker cp` not reading the fixture's tmpfs, the base image's own pip and `ensurepip` wheel, `~` tilde expansion in the expectation token, and Docker Hub rate limits on re-pulls.
- One GitHub run at `18124a14bf28` showed the initial `libpq5` pin (`17.7-0+deb13u1`) was not in the archive; `apt-cache policy` gave `17.12-0+deb13u1`, which is now pinned. A run at `1eb4bbd554a5` passed all expectations on both architectures before the final input revision.

## Not run

IPv6, public ACME and DNS-01 (excluded), client-address propagation in relay mode, host-firewall restriction of proxy egress, rootless Docker/Podman, resource sizing.
