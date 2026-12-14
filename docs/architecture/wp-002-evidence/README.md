<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# WP-002 deployment design probe (disposable)

Discovery evidence for COORD-20261214-PO-007 and the corrections in COORD-20261214-PO-008. It is not product code and not a release artifact. All data, secrets, certificates and CAs are synthetic and generated per run. No public ACME CA is contacted.

## Contents

| Path | Purpose |
|---|---|
| `probe.sh` | Runner. Reuses the WP-001 fail-closed preflight from `../wp-001-evidence/replay-lib.sh` (generated project name, refusal on failed inventory, per-run scratch). Every step has an expected exit status (`=N`, `!0`, or `~` for informational); mismatches go to `expectations.txt` and the run exits 1. Teardown removes only this run's project, fixture container and image tag |
| `probe-app/` | Synthetic Django 6.1.4 project. `requirements.lock`: pure `psycopg` (design variant); `requirements-binary.lock`: binary wheel for offline debugging in the DEV container only. `libpq5.version`: exact Debian `libpq5` pin. `Dockerfile`: `PSYCOPG_VARIANT=system` (default) or `binary`, explicit final-stage file list. `deployprobe/releases.py`: release manifests. Management commands `migrate_locked`, `role_check`, `schema_state`, `release_gate` |
| `probe-stack/compose.yaml` | Candidate topology: `db`, `migrate`, `app`, `proxy-init`, `proxy` |
| `probe-stack/db-init/` | First-run principal setup (F-010) |
| `probe-stack/caddy/` | Caddyfile with `AEGIS_PROXY_MODE` (integrated, relay) and `AEGIS_TLS_MODE` (files, internal, acme, acme-private) snippets |
| `probe-stack/compose.acme-fixture.yaml`, `acme-fixture/` | Test fixture: local ACME CA (Caddy `acme_server`) |
| `probe-stack/operator-proxy/nginx.conf` | Test fixture: an operator's existing reverse proxy (nginx) for relay mode |
| `logs/run-9d8dfd0-amd64/`, `logs/run-9d8dfd0-arm64/` | Raw logs of the recorded r2 runs (sections 00–99), `console.txt` and the Syft package table |
| `logs/run-41f7876/` | Raw logs of the r1 run reviewed in PO-008 (kept for history) |
| `../../../.github/workflows/wp002-deployment-probe.yml` | Discovery-only workflow that runs the probe on disposable GitHub-hosted runners |

## Recorded r2 runs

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

- Four local runs in the DEV container with `AEGIS_PROBE_PSYCOPG=binary` (Docker 29.9.3, amd64) while writing the probe. They found and fixed: a non-readable bootstrap secret in the `pg_hba` test (root without `CAP_DAC_OVERRIDE`), a Host check that ignored the port, `docker cp` not reading the fixture's tmpfs, the base image's own pip and `ensurepip` wheel, `~` tilde expansion in the expectation token, and Docker Hub rate limits on re-pulls.
- One GitHub run at `18124a14bf28` showed the initial `libpq5` pin (`17.7-0+deb13u1`) was not in the archive; `apt-cache policy` gave `17.12-0+deb13u1`, which is now pinned. A run at `1eb4bbd554a5` passed all expectations on both architectures before the final input revision.

## Not run

IPv6, public ACME and DNS-01 (excluded), client-address propagation in relay mode, host-firewall restriction of proxy egress, rootless Docker/Podman, resource sizing.
