# WP-001 discovery evidence (disposable probes)

> **Not product code and not project dependency pins.** Everything in this directory is a bounded, disposable WP-001 discovery probe authorised by [COORD-20261214-PO-001](../../../project/AGENT_COORDINATION.md#coord-20261214-po-001--wp-001-architecture-discovery). Manifest files carry a `.probe` / `.txt` suffix on purpose so that dependency tooling does not treat them as AEGIS manifests. All credentials in these files are synthetic placeholder strings used only inside a throw-away network.

## Environment

| Item | Value |
|---|---|
| Run time (UTC) | 2026-12-14T10:59Z – 11:12Z |
| Host | Ephemeral cloud container supplied for this DEV session: Ubuntu 24.04.5 LTS, x86_64, 4 vCPU, 15 GiB RAM, cgroup v1. Not the human owner's workstation. |
| Repository base | `main` at `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1` (SHA-256 object format) |
| Docker | Engine 29.9.3 (daemon started inside the disposable container), Compose v5.7.1, buildx 0.39.0 |
| Host toolchain | git 2.43.0, Python 3.13.18 / 3.12.3, uv 0.11.32, pip 24.0, Node 22.23.5, npm 10.9.9, psql 16.15 |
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
| `probe-backend/` | Minimal Django/DRF/drf-spectacular/Celery project with one durable job model, one API view and an idempotent task. `requirements.lock.probe` is a `uv pip compile --generate-hashes` lock for Python 3.14. |
| `probe-stack/` | Compose topology used for the runtime probes (internal backend network, hardened containers) and the Caddy TLS overlay. |
| `probe-frontend/` | Vite/React/TypeScript/Tailwind/i18next/Vitest probe sources (scaffolded with `create-vite`, then upgraded to the candidate versions). |
| `logs/` | Raw command output with exit codes, licence inventories and the Django 5.2 alternative resolution. |

## Reproduce

```sh
# backend image (offline, hash-checked install from a pre-downloaded wheelhouse)
cd probe-backend
cp requirements.lock.probe requirements.txt   # only inside a scratch copy
pip download --no-deps --only-binary=:all: --platform manylinux_2_28_x86_64 \
  --platform manylinux_2_17_x86_64 --python-version 3.14 --require-hashes \
  -r requirements.lock.probe -d wheels-3.14-x86_64
docker build -f Dockerfile.probe -t aegis-probe-py:3.14 --build-arg PY=3.14 --build-arg WHEELS=wheels-3.14-x86_64 .
# runtime stack
cd ../probe-stack && cp compose.probe.yaml.txt compose.yaml && cp compose.proxy.probe.yaml.txt compose.proxy.yaml
docker compose up -d --wait
```

The exact command sequences and exit codes are in `logs/evidence-*.log`. The results are summarised and interpreted in [WP-001 discovery proposal](../WP-001-discovery-proposal.md).
