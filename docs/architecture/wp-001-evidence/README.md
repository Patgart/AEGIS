# WP-001 discovery evidence (disposable probes)

> **Not product code and not project dependency pins.** Everything in this directory is a bounded, disposable WP-001 discovery probe authorised by [COORD-20261214-PO-001](../../../project/AGENT_COORDINATION.md#coord-20261214-po-001--wp-001-architecture-discovery). Manifest files carry a `.probe` / `.txt` suffix on purpose so that dependency tooling does not treat them as AEGIS manifests. All credentials in these files are synthetic placeholder strings used only inside a throw-away network.

## Environment

| Item | Value |
|---|---|
| Run time (UTC) | Initial session 2026-12-14T10:59Z–11:12Z; clean replay 11:33:01Z–11:39:10Z |
| Host | Ephemeral cloud container supplied for this DEV session: Ubuntu 24.04.5 LTS, x86_64, 4 vCPU, 15 GiB RAM, cgroup v1. Not the human owner's workstation. |
| Repository | Initial session base `main` 666fb81a58cf; replay checkout `425af2b24a48` (SHA-256 object format) |
| Docker | Engine 29.9.3 (daemon started inside the disposable container), Compose v5.7.1, buildx 0.39.0 |
| Host toolchain | git 2.43.0, Python 3.13.18, uv 0.11.32, pip 24.0; Node 26.15.0 / npm 11.21.3 (official tarball) for the replay; Node 22.23.5 was used only in the initial session |
| Network | Egress via an allow-listing proxy. PyPI, npm and Docker Hub reachable. GHCR blob storage (`pkg-containers.githubusercontent.com`) and `releases.astral.sh` refused. |

Image digests (index digests as reported by `docker image inspect`):

| Image | Version observed | Digest |
|---|---|---|
| `python:3.14-slim` | Python 3.14.11, Debian 13.8 | `sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e` |
| `python:3.13-slim` | Python 3.13.18 | `sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7` |
| `postgres:18` | 18.7 (Debian 18.7-1.pgdg13+5) | `sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328` |
| `valkey/valkey:9` | 9.2.2 | `sha256:1789cb9924bde095461d6d1f4543deefa5929aaff7808a86f4b8f0f275a60b91` |
| `caddy:2` | v2.11.9 | `sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7` |
| `node:26-slim` | 26.15.0 (pulled, not used for the build probe) | `sha256:d1bc497dd8ceb2b022365a924f667bca16d1cfe64079911ede70f426a8346818` |

## Contents

| Path | Purpose |
|---|---|
| `replay.sh` | Deterministic runner. Replays every probe from a clean checkout into a scratch directory and logs UTC time, command and exit code per step. Since F-006 it requires `AEGIS_PROBE_DISPOSABLE=1`, uses a unique Compose project per run (passed as `-p` to every Compose call) and refuses existing project resources and unsafe scratch/log paths before touching anything. Since F-008 it also refuses when a required tool, the Docker daemon, the Compose plugin or `NODE26_BIN` is unavailable, and when any Docker inventory command fails. Since F-009 the project name is generated per run (epoch, PID and 64 random bits) and cannot be chosen: `AEGIS_PROBE_PROJECT` and `COMPOSE_PROJECT_NAME` are refused. |
| `replay-lib.sh` | Preflight library sourced by `replay.sh`: path checks, prerequisites, project-name generation and the read-only project inventory. Tests call `check_project_unused` directly for occupied-project cases, so the runner itself has no test seam. |
| `replay-guard-test.sh` | F-006 guard test. Creates labelled decoy resources and proves `replay.sh` refuses (exit 64) before creating or removing anything. Does not run the probes. |
| `replay-preflight-test.sh` | F-008/F-009 regression test. Also proves that a project override is refused with no Docker call, that 10 invocations (2 concurrent) generate 10 distinct projects and each touches only its own, and that every Compose call and teardown is scoped with `-p "$PROJECT"`. Runs `replay.sh` against a Docker test double that answers only read-only queries and fails one of them per case. It proves refusal (exit 64) before any scratch or log directory exists and before any mutating call. It never reaches a real daemon. |
| `logs/f008-preflight-test/` | `preflight-test.log`: 8 refusal cases plus the read-only check, all PASS. `preflight-test-against-1b219bb.log`: the same test against the reviewed head `1b219bb`. That runner treated a failed inventory as empty, created the scratch and log directories and went on to `build`, `compose up` and `compose down -v` (all absorbed by the test double). `guard-test-real-docker.log`: the F-006 decoy test rerun on the corrected runner, all PASS. |
| `logs/f009-namespace-test/` | `preflight-test.log`: 12 checks, all PASS. `guard-test-real-docker.log`: 17 checks, all PASS. `demo-against-9e70fc2.log` and `.sh`: on the previously reviewed head, two concurrent invocations given the same allowed override both passed preflight and entered the run under `aegisprobe-shared`. The test double stopped each one at its first post-preflight call. |
| `logs/f006-guard-test/` | Guard-test output: `guard-test.log` (all checks PASS) and `guard-test-first-run-FAIL.log` (first run, which caught a `//root` path-join defect in the `$HOME` check, fixed before the passing run). |
| `probe-backend/` | Minimal Django/DRF/drf-spectacular/Celery project (one durable job model, one API view, an idempotent task, a Beat tick task). `requirements.lock.probe` (Django 6.1.4) and `requirements-django52.lock.probe` (Django 5.2.20) are `uv pip compile --generate-hashes` locks for Python 3.14 that differ only in `django`. `Dockerfile.probe` builds from a digest-pinned base, offline, with `pip --require-hashes --no-index`. |
| `probe-stack/` | Compose topology (digest-pinned images, internal backend network, hardened app/worker/broker; database deliberately left at image defaults) and the Caddy TLS overlay. Rename the `.probe.yaml.txt` files to use them. |
| `probe-frontend/` | Complete Vite/React/TypeScript/Tailwind/i18next/Vitest/ESLint probe: `package.json.probe`, `package-lock.json.probe`, `index.html`, `src/main.tsx`, TS configs and `eslint.config.js`. |
| `logs/replay-425af2b/` | **Primary evidence.** Clean-checkout replay of commit `425af2b24a4870a8858c280cc6bb258dde84900cfab0867f2b2393cabbd42961` on 2026-12-14T11:33:01Z–11:39:10Z. |
| `logs/initial-e9df9fd/` | First-session logs reviewed by the PO at `e9df9fdd33f5`. Kept for history; superseded where the replay repeats a check. The licence inventories here are the screening inputs cited in the proposal section 4.1. |

## Reproduce

```sh
git clone --branch claude/project-thread-phgq1p https://github.com/Patgart/AEGIS checkout
git -C checkout checkout 425af2b24a4870a8858c280cc6bb258dde84900cfab0867f2b2393cabbd42961
# The 425af2b runner predates the F-006 guard: run it only on a throwaway Docker host,
# or use the guarded runner from the WP-001 bootstrap revision instead:
#   AEGIS_PROBE_DISPOSABLE=1 NODE26_BIN=... replay.sh <evidence-dir> <new-scratch-dir> <new-log-dir>
# Scratch and log dirs must be new or empty and outside the checkout.
# needs: docker engine + compose, python3/pip, uv, network to PyPI and npm,
# and the official Node 26.15.0 linux-x64 tarball (verify against SHASUMS256.txt)
AEGIS_PROBE_DISPOSABLE=1 NODE26_BIN=/path/to/node-v26.15.0-linux-x64/bin \
  ./checkout/docs/architecture/wp-001-evidence/replay.sh \
  checkout/docs/architecture/wp-001-evidence /tmp/aegis-scratch /tmp/aegis-logs
# Guard tests (no probes run), each with a new empty work dir outside the checkout:
#   replay-guard-test.sh <evidence-dir> <work-dir>      (real Docker, labelled decoys only)
#   replay-preflight-test.sh <evidence-dir> <work-dir>  (Docker test double, no daemon used)
```

The runner pulls nothing by tag at run time if the digest-pinned images are already present; otherwise Compose pulls the pinned digests. Results are interpreted in the [WP-001 discovery proposal](../WP-001-discovery-proposal.md) section 5.
