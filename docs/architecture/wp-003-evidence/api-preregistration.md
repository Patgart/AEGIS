<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# `getApiMeta` pre-registration evidence (COORD-20261217-PO-006)

Scope: evidence for a later decision on registering `GET /api/v1/meta` in the default product routes. Nothing here registers the route. The default image, its URL configuration (`aegis.urls`: `livez`, `readyz`), the Compose bundle, Caddy configuration and trust boundaries are unchanged. Locked contract: `1.0.0-proposal.5`, SHA-256 `9040bd78f1bb5cbf3973b0596ff7060bc4ae1f4935ff4d5282aae861768775ba` (unchanged).

## How it was measured

Deployment-suite section `37-api-preview` (`deploy/tests/run-deployment-tests.sh`, runs with `AEGIS_TEST_STOP_AFTER=37` or the default `99`). It is a test fixture, not product behaviour:

- A second, disposable installation (`<project>api`, home `home-api`, HTTPS on `127.0.0.1:8445`) of the same signed product release, installed by the extracted `aegisctl` with an operator-supplied certificate from the suite's synthetic CA. The official images are the pinned ones from `deploy/bundle/compose.yaml` (DEC-057), pulled through Compose.
- A **test-only Compose overlay**, generated in the run's scratch directory, recreates only the `app` service with `DJANGO_SETTINGS_MODULE=api_preview_settings`, `PYTHONPATH=/app/src:/preview:/preview/fixture`, optionally `AEGIS_API_META_RATE`, and two read-only bind mounts: `backend/apidev` and `deploy/tests/fixtures/api-preview`. The app keeps its user, read-only root filesystem, capabilities, networks and secrets (`inspect_containers` passes with the overlay applied).
- `api_preview_urls` = `apidev.urls` (`getApiMeta` + problem 404/500 handlers) plus a diagnostic route `/__preview__/ident` that returns what the throttle keys on (`ApiMetaThrottle().get_ident()`), `REMOTE_ADDR`, `X-Forwarded-For` and the worker PID.
- Clients: `deploy/tests/api-preview-client.py` (standard library). Every request opens a new TLS connection with certificate and host-name verification against the synthetic CA (SNI `aegis.test`). Python's additional strict RFC 5280 profile flag is cleared because the suite's synthetic CA, shared with curl and nginx in other sections, has no keyUsage extension; chain and host-name verification stay on.
  - *Host clients*: from the runner through the published loopback port, source `127.0.0.1`, `127.0.0.2` or `127.0.0.3`.
  - *Independent clients*: long-running hardened containers `a`, `b`, `c`, `d` on the installation's `ingress` network (each its own address), connecting to the proxy's `aegis.test` alias on 443.
  - *Relay clients*: host clients of the operator proxy fixture (nginx 1.29-alpine pinned by digest, host network, `127.0.0.1:9445`), which forwards with the installer-generated client certificate, as in section 70.
- Gunicorn runs with the image's default `AEGIS_WEB_WORKERS=2`. The overlay recreates the app before each measurement, so worker-local counters start empty.
- Fixture rate: `5/min`. Default: `AEGIS_API_META_RATE` unset, so the settings default `60/min` applies.

Commands, environment, digests and every output are in the committed section logs (below). CI: deploy run [50030229073](https://github.com/Patgart/AEGIS/actions/runs/50030229073) at `5da001a30482`, `AEGIS_TEST_PSYCOPG=system`, GitHub-hosted `ubuntu-24.04` (amd64) and `ubuntu-24.04-arm` (arm64).

Official images used (from the bundle and the suite): PostgreSQL `postgres:18-trixie@sha256:768da55bc59463b98ff61568830df30af8bd092a37cd58b96de65ce3ceb8b2a1`, Caddy `caddy:2@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7`, BusyBox (proxy-init) as pinned in `compose.yaml`, nginx fixture `nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de`. App base `python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e`.

## Results (run 50030229073: amd64 job 154225793254, arm64 job 154225793992)

Section summary on both architectures: `37-api-preview ok=58 mismatch=0 info=4`. The tables show amd64; arm64 gave the same identities (same addresses), the same allowed counts (10 of 40 at 5/min, 120 of 150 at 60/min, 0 after a bucket was used up), `Retry-After` 54–60 and the same health, TLS and packaged-runtime results. Only the position of the first 429 differs (arm64: 7, 10, 11, 119; relay 6 and 94). The full deploy job failed on both architectures only in `90-sbom-and-scan`: the known F-018 official-image gates (PostgreSQL, Caddy) and, new with the Grype database built 2026-12-17T06:19:49Z, two Critical perl-base findings in the app image (see the DEV-025 handoff).

### Which identity each proxy mode presents

Caddy has no `trusted_proxies` (unchanged). It replaces any client `X-Forwarded-For` with its own TCP peer address, and DRF (`NUM_PROXIES = 1`) keys on the last `X-Forwarded-For` entry. So the identity is always **the address Caddy's TCP peer has**.

| Client | Path | Identity seen by the app | Shared bucket? |
|---|---|---|---|
| Host, `127.0.0.1` | published loopback port → Caddy | `172.23.0.1` (ingress network gateway, Docker's port forwarding) | Yes, with every other loopback host client (`127.0.0.2` got the same identity, and 0 of 3 requests after `127.0.0.1` used up the bucket) |
| Container `a`, `172.23.0.3` | ingress network → Caddy | `172.23.0.3` (itself) | No |
| Container `b`, `172.23.0.4` | ingress network → Caddy | `172.23.0.4` (itself) | No: allowed 10/40 right after `a` was limited |
| Relay client `127.0.0.1`, `.2`, `.3` | operator nginx (mTLS) → published port → Caddy | `172.23.0.1` for all three | **Yes: one bucket for every public client** (after the first used it up, `.2` and `.3` got 0 of 6) |

`REMOTE_ADDR` in the app is always Caddy's address on the `edge` network (`172.22.0.3`).

Not measured: integrated-mode clients arriving on a non-loopback host interface. There, Docker's port forwarding normally keeps the client's source address (DNAT); on loopback it shows the gateway as above. Hosted CI runners offer no second machine to test it from.

### Forwarded metadata from clients does not change the identity

| Test | Result |
|---|---|
| Host client with `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Forwarded-Host`, `Forwarded`, `X-Real-IP`, `X-Forwarded-Port` | same identity as without (`172.23.0.1`); app sees `X-Forwarded-For: 172.23.0.1` |
| Container `a`, after its bucket was used up, with spoofed `X-Forwarded-For`, `X-Real-IP`, `Forwarded` | 0 of 6 allowed (no new bucket) |
| Relay client `.3` with spoofed headers through nginx | same identity as the others; 0 of 6 allowed after the bucket was used up |
| Operator client certificate directly at the relay port with spoofed `X-Forwarded-For` | identity unchanged (`172.23.0.1`) |

### Two workers: effective limits, version-only responses and `Retry-After`

| Mode | Rate | Requests | Allowed | First 429 at | `Retry-After` values |
|---|---|---|---|---|---|
| Integrated, container `a` | 5/min | 40 | 10 | 10 | 59, 60 |
| Integrated, container `b` | 5/min | 40 | 10 | 9 | 59, 60 |
| Integrated, host | 5/min | 40 | 10 | 11 | 59, 60 |
| Integrated, container `c` | 60/min (default) | 150 | 120 | 121 | 54–60 |
| Relay, all public clients | 5/min | 40 | 10 | 8 | 60 |
| Relay, all public clients | 60/min (default) | 150 | 120 | 104 | 60 |

Each run sent requests back to back. Both worker PIDs served requests (`/__preview__/ident` reports PIDs 10 and 11). The effective limit was 2 × rate in every run: each worker counts separately. Allowed and limited responses interleave near the limit because a worker that still has slots answers 200 after the other has started answering 429.

Every 200 was exactly `{"api_version": "1", "supported_versions": ["1"], "deprecated_versions": []}` as `application/json`. Every 429 was an `application/problem+json` `rate-limited` problem whose `request_id` matches the `X-Request-ID` header, with `Retry-After` between 1 and 60. After waiting the largest `Retry-After` seen plus one second, client `a` was allowed again (1 of 1).

### Health and TLS in both modes

| Mode | `/readyz` | `/livez` | Without the synthetic CA |
|---|---|---|---|
| Integrated (`:8445`) | 200 `{"status": "ready"}` | 200 `{"status": "alive"}` | curl exit 60 |
| Relay, through the operator proxy (`:9445`) | 200 | 200 | curl exit 60 |
| Relay port without the operator client certificate | TLS handshake refused (host client and container `d`) | | |

With the overlay removed, the default app answers `GET /api/v1/meta` with 404 (route not registered), before and after the preview.

### Packaged runtime (built app image)

`apidev.runtime_smoke` ran inside the built `aegis-app-test` image (`--network none`, read-only, no capabilities; `apidev`, `uv.lock` and `THIRD-PARTY-NOTICES.txt` mounted read-only from the checkout, `PYTHONPATH=/app/src:/x`). It passed: the installed distributions are exactly the runtime closure (asgiref 3.14.0, Django 6.1.4, djangorestframework 3.18.3, gunicorn 27.0.1, psycopg 3.3.10, sqlparse 0.6.1); no generator or test package is installed; Django checks pass with the image's source; gunicorn from the image serves the meta, problem, throttle and health requests; the repository notices match the installed licences. The suite expects this to fail in the `binary` development variant, which adds psycopg-binary.

Image contents: every runtime distribution carries its licence file in `*.dist-info/licenses/`, but the image ships **no `THIRD-PARTY-NOTICES.txt`** (search of the whole file system for `THIRD-PARTY-NOTICES*` and `NOTICE*`).

## Packaged-integration prerequisites found

| # | Prerequisite | Evidence | Proposed change (not made) |
|---|---|---|---|
| P1 | The image must ship the runtime notices | No `THIRD-PARTY-NOTICES.txt` in the image | Copy `backend/THIRD-PARTY-NOTICES.txt` to `/app/THIRD-PARTY-NOTICES.txt` in `deploy/image/Dockerfile` and check its presence and digest in section 10 |
| P2 | Default routing must include `aegis.api.urls` and the problem 404/500 handlers | Default app: 404 for `/api/v1/meta`; the problem handlers exist only in `apidev.urls` | Add `path("api/v1/", include("aegis.api.urls"))` and `handler404`/`handler500` to `aegis.urls` when the PO opens route registration. Caddy needs no change: it already forwards every path to the app in both modes |
| P3 | gunicorn's control socket fails on the read-only root filesystem | `[ERROR] Control server error: [Errno 30] Read-only file system: '/home/aegis'` at every default app start (gunicorn ≥ 25.1 creates `$HOME/.gunicorn/gunicorn.ctl`). The app still serves; the socket is a runtime management interface AEGIS does not use | Add `--no-control-socket` to `deploy/image/aegis-serve` (and the smoke check's gunicorn command), which removes an unused local management interface. This affects the WP-002 image, so it awaits PO direction |
| P4 | The meta rate cannot be set by operators | `AEGIS_API_META_RATE` is read by the settings but not passed by `compose.yaml`; only the overlay sets it | Only needed if the PO chooses an operator-tunable rate (see below) |

## Throttle options for the production decision

The development/CI default stays best-effort 60/min per worker (PO-005, PO-006). For production, the measured behaviour gives:

| Option | Integrated mode | Relay mode | Trust boundary | Cost |
|---|---|---|---|---|
| A. Keep: per worker, keyed on Caddy's peer | Per client, up to 120/min with 2 workers; loopback clients share | **One bucket for the whole installation**: 120/min in total with 2 workers, and one client can make `getApiMeta` answer 429 to every user for up to 60 s | unchanged | none |
| B. Trust the operator proxy's `X-Forwarded-For` at Caddy (`trusted_proxies` = the mTLS-authenticated operator proxy's address, relay only) | unchanged | per client, as the operator proxy reports it | **changes**: Caddy trusts the operator proxy for client addresses; needs an operator-configured address and an operator proxy that overwrites, not appends, the header | Caddyfile + aegisctl setting + suite fixtures |
| C. Keep A in integrated mode; in relay mode, no app-side limit on `getApiMeta` and rate limiting is the operator proxy's job | unchanged | no shared bucket; abuse handling by the operator's proxy (already the public endpoint) | unchanged | app needs the proxy mode in its environment (one bundle variable) and an operator documentation line |
| D. Shared limiter (database or cache service) | exact | still one bucket unless combined with B | unchanged | not authorised (PO-006) |

`getApiMeta` returns a small constant body and holds no data, so throttling it protects little; the 429 response stays allowed by the locked contract in every option.

**DEV recommendation:** C for `getApiMeta` when route registration opens, because it removes the measured relay-mode shared bucket without changing a trust boundary or adding a service. Separately, any later per-client limit on authentication or session endpoints needs real client identity in relay mode; under A and C every relayed client looks the same. That needs option B or an equivalent trust decision before such endpoints are planned. The decision is the PO's.

## App-image corrections (COORD-20261217-PO-007)

PO-007 selected option C for the eventual `getApiMeta` registration (integrated: best-effort per worker; relay: no app-side meta limit, operator proxy owns public limits) and authorised these candidate corrections. Default routes stay closed.

| Item | Change | Check (deployment suite) |
|---|---|---|
| F-031 runtime notices (P1) | `deploy/release/build-image.sh` stages `backend/THIRD-PARTY-NOTICES.txt`; the Dockerfile copies it to `/app/THIRD-PARTY-NOTICES.txt` (root:root, 0444). `apidev.notices --check` accepts `AEGIS_NOTICES_FILE` and prints the file's SHA-256 | 10-build: path, owner, mode and SHA-256 equal to the reviewed file; `apidev.notices --check` inside the image against the installed distributions, reading the image's own copy. 37: the runtime-only smoke check reads the image's copy (no notice mounted from the checkout); the image file system holds exactly that aggregate notice |
| F-032 control socket (P3) | `aegis-serve` and the smoke check's gunicorn command add `--no-control-socket` | 37: default app log shows two booted workers and no `[ERROR]`/`[CRITICAL]` or control-server line; read-only root, UID 10001, `cap_drop ALL`, healthy; `/proc` shows the master and two workers as UID 10001 with the flag; `/livez` and `/readyz` 200 with valid TLS. The smoke check fails on any gunicorn error line |
| Perl dispositions | none (rows from DEV-025 stay pending PO approval) | 90: for the exact built app image: image ID and base; `perl-base` package and version; no package ships `Module/Load.pm`; absent from every `@INC` directory and from the whole file system; `use Module::Load` fails; the raw Grype match points for CVE-2026-151128/151129 (package, version, PURL, locations, matcher) and the gate's lines for them |
| Default routing | unchanged | 37: `GET /api/v1/meta` is exactly 404 before the overlay, 200 with it, and 404 after it is removed |

Results per architecture and revision are in the DEV-026 handoff.

## Logs

`logs/run-5da001a-amd64/` and `logs/run-5da001a-arm64/`: `37-api-preview.log` and `summary.txt` as the suite wrote them, taken from the job logs ("Print raw logs" groups) with runner timestamps and colour codes removed. Nothing was redacted: section 37 passes no keys or secrets on command lines.
