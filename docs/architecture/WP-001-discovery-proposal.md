# WP-001 — Discovery proposal for DEC-027 (bootstrap stack, dependency/licence policy and CI)

| Field | Value |
|---|---|
| Status | **Proposed, revision 2.** This revision corrects findings F-001 to F-005 from [COORD-20261214-PO-003](../../project/AGENT_COORDINATION.md#coord-20261214-po-003--wp-001-discovery-review-and-correction-assignment). Decisions the PO has already recorded in [DEC-027](../../project/DECISION_LOG.md#dec-027--wp-001-discovery-review) are referenced here; this document does not restate them as approvals. |
| Author | Developer (DEV) |
| Date (UTC) | 2026-12-14 |
| Revision history | r1 was reviewed by the PO at `e9df9fdd33f5` ([PR #2](https://github.com/Patgart/AEGIS/pull/2)). For r2, the replay inputs are at `425af2b24a48`. [COORD-20261214-DEV-003](../../project/AGENT_COORDINATION.md#coord-20261214-dev-003--wp-001-discovery-corrections-resubmitted-for-po-re-review) names the PR head that contains this document and the replay logs. |
| Evidence | [wp-001-evidence/](wp-001-evidence/README.md). **Primary:** `logs/replay-425af2b/`, a replay from a clean checkout. **Historical:** `logs/initial-e9df9fd/`, from the first session. Where the replay covers the same check, it supersedes the historical log. |
| Related | DEC-026, DEC-027, DEC-033, DEC-052, ADR-001 (accepted at design level), ADR-003 (Proposed), ADR-004/005/006 screening, ADR-019, ADR-028, NFR-006, NFR-010, SEC-009, SEC-010, SEC-014, RSK-002, RSK-018–021, RSK-024, RSK-034 |

## 1. Summary

The candidate baseline builds and runs on upstream versions that are currently supported. A replay from a clean checkout at `425af2b24a48` covered the following:

- It reproduced the backend, broker, proxy and frontend probes.
- It ran both Django candidates on the same Python 3.14 and DRF tuple.
- It recorded the raw `pip-audit` output.

Four findings shape the recommendation:

1. **`django-celery-beat` 2.9.0 does not allow Django 6.1** (`Django<6.1`). The PO has already excluded it from the 6.1 tuple (DEC-027 D-06).
2. **TypeScript 7.0.2 builds and passes the test, but `typescript-eslint` refuses it.** TypeScript 6.0.3 passes all four checks on Node 26.15.0 (DEC-027 D-08).
3. **Celery ran the killed tasks a second time after a delay.** With `acks_late` and a 15 s `visibility_timeout`, the two tasks killed mid-run were redelivered 92 s after the kill and ran again. When the broker was wiped, the jobs survived only as PostgreSQL rows. These are observations of the probe, not a durable job design. DEC-033 owns that design at WP-008/015.
4. **The psycopg binary wheel bundles 14 shared libraries.** The psycopg documentation describes the binary wheel as convenient and calls a local build (`psycopg[c]`) the preferred approach for production. Each bundled library has its own update and notice obligations. Production packaging is decided at WP-002 (DEC-027 D-04).

## 2. Method, environment and limits

- **Runner.** The probes ran in a disposable cloud container for this DEV session: Ubuntu 24.04.5 LTS x86_64, 4 vCPU, 15 GiB RAM, cgroup v1.
  - Containers: Docker Engine 29.9.3, with the daemon started inside the container, and Compose v5.7.1.
  - Host tools: Python 3.13.18 and uv 0.11.32 for locking and auditing.
  - Node: the official Node 26.15.0 Linux x64 tarball. Its SHA-256 checksum was checked against `SHASUMS256.txt`. The GPG signature on that file was not verified.
  - Probe containers have no route to the internet.
- **Clean replay.** The branch `claude/project-thread-phgq1p` was cloned at `425af2b24a4870a8858c280cc6bb258dde84900cfab0867f2b2393cabbd42961`. [`replay.sh`](wp-001-evidence/replay.sh) then ran into a separate scratch directory between 2026-12-14T11:33:01Z and 11:39:10Z. Each step records its UTC start time, the exact command and its exit code. The console summary is in `logs/replay-425af2b/console.txt`.
- **Pinned inputs.** Images are pinned by digest in Compose and in the probe Dockerfile. Python requirements are hash-locked, and npm uses `package-lock.json`. Lock checksums:
  - Django 6.1: `dbbf06fb…a5be5`
  - Django 5.2: `3acb0b8c…115e`
  - npm: `cebe932d…b139`
  
  The full values are in the logs.
- **Not representative.** Memory figures are idle readings on this VM, not workload measurements. The 2–4 GB and 1,000-domain targets remain unverified.
- **Not run or blocked:**
  - ARM64 runtime (only wheel availability was checked)
  - Image SBOM and OS-package licence scan (no scanner was available, and the session's network policy blocked GHCR blob storage)
  - Playwright
  - A GitHub Actions run (section 6.2)
  - IPv6
  - Migration rollback
  - Backup and restore
  - Tests for concurrent duplicate execution
  - Reconciliation after broker loss

## 3. Candidate version, support and licence matrix

Licences come from package metadata, which is a screening-level check (section 4). Support dates come from the sources in section 10.

### 3.1 Backend runtime (bootstrap scope)

| Component | Candidate | Upstream support | Licence (metadata) | Replay result |
|---|---|---|---|---|
| Python | 3.14.11 (`python:3.14-slim@sha256:03d49e06…`, Debian 13) | Bugfix; EOL 2030-10 | PSF-2.0 | PASS. **DEC-027 D-01: accepted by the PO.** |
| Django | 6.1.4 **or** 5.2.20 (see section 6.1) | 6.1: extended support to Dec 2027. 5.2 LTS: extended support to Apr 2028. 6.2 LTS (planned for Apr 2027): to Apr 2030 | BSD-3-Clause | PASS for both, on an identical tuple |
| Django REST Framework | 3.18.3 | Declares support for Django 5.2, 6.0 and 6.1 | BSD-3-Clause | PASS |
| drf-spectacular | 0.30.0 | Classifiers stop at Django 6.0 | BSD-3-Clause | PASS for schema generation on both Django lines. Adoption is deferred to WP-003 (D-03). |
| psycopg | 3.3.10 binary wheel in the probe | — | LGPL-3.0-only, plus the bundled libraries in section 4.2 | PASS. Production packaging is deferred to WP-002 (D-04). |
| Gunicorn | 27.0.1 | — | MIT | PASS |
| Celery / Kombu / redis-py | 5.7.0 / 5.7.0 / 8.2.0 | Celery pins Kombu exactly; Kombu requires `redis>=6.4,<9` | BSD-3-Clause / BSD-3-Clause / MIT | PASS for the observations in section 5.2. Adoption is deferred to WP-008 (D-06). |

The full transitive set has 33 distributions. A `diff` of the two locks shows that the sets are identical for both Django candidates except for `django` itself.

### 3.2 Services, images and build stage

| Component | Candidate (digest) | Upstream support | Licence | Replay result | Owning decision |
|---|---|---|---|---|---|
| PostgreSQL | 18.7 (`postgres:18@sha256:64c8b0d3…`) | EOL 2030-11-14 | PostgreSQL Licence | PASS (migrate). The probe database container was **not** hardened (section 5.1). | WP-002 (D-05) |
| Valkey | 9.2.2 (`valkey/valkey:9@sha256:1789cb99…`) | No formal EOL table found | BSD-3-Clause (upstream `COPYING`) | PASS for authentication, restart and Beat transport | WP-008 (D-06) |
| Caddy | 2.11.9 (`caddy:2@sha256:ba5419d5…`) | Actively maintained | Apache-2.0 | PASS for TLS and non-root operation | WP-002 (D-07) |
| Node (build stage only) | 26.15.0, official tarball | LTS line | MIT | PASS for install, typecheck, build, test and lint | WP-003 (D-08) |

### 3.3 Frontend toolchain (adoption at WP-003)

The committed `package-lock.json` resolves these versions:

- React 19.3.1
- Vite 8.4.3 with @vitejs/plugin-react 6.3.1
- TypeScript 6.0.3
- Tailwind CSS 4.3.5 with `@tailwindcss/vite`
- i18next 27.2.12 and react-i18next 18.0.3
- Vitest 5.1.2 and jsdom 31.3.0
- ESLint 10.17.0, with typescript-eslint at the locked version

shadcn/ui and Playwright: **NOT RUN.**

### 3.4 Supply-chain tooling results

| Check | Result | Evidence |
|---|---|---|
| `pip-audit 2.10.1 --require-hashes -s pypi` on the Django 6.1 lock | "No known vulnerabilities found", exit 0 | `logs/replay-425af2b/11-pip-audit-django61.log` |
| The same check on the Django 5.2 lock | "No known vulnerabilities found", exit 0 | `11-pip-audit-django52.log` |
| `npm audit --omit=dev` | "found 0 vulnerabilities", exit 0 | `40-frontend.log` |
| Advisory source scope | pip-audit used only the PyPI advisory service; OSV was not queried. Packages inside the images were not audited. | — |

## 4. Licence and redistribution screening (SEC-010; F-004)

### 4.1 What was screened

| Scope | Method | What it does **not** establish |
|---|---|---|
| The 33 Python distributions in the locks | `License-Expression`, `License` and classifiers from installed metadata (`logs/initial-e9df9fd/licences-py.txt`) | Each package's licence files, bundled native libraries, data files |
| npm packages | The `license` field of each `package.json` across `node_modules`, split by `npm ls --omit=dev` (`licences-npm.txt`) | **This is not a bundle inventory.** `npm ls` lists the installed runtime packages, not the modules that end up in the built JavaScript or the notices those modules require. |
| psycopg binary wheel | Wheel file listing and version strings (section 4.2) | The licence and source offer for each bundled library |
| Container images | **NOT RUN** | Debian and Alpine package licences, source obligations |

At screening level, every declared runtime licence is permissive except psycopg, which is LGPL-3.0-only. The frontend toolchain also contains build-only packages under MPL-2.0 (`lightningcss`) and CC-BY-4.0 (browser compatibility data). No licence declaration incompatible with the AGPL was found. This screening is not a legal opinion.

### 4.2 psycopg binary wheel contents

The wheel `psycopg_binary-3.3.10-cp314-…x86_64.whl` contains two extension modules. It also vendors 14 libraries in `psycopg_binary.libs/`:

- libpq 5.18 (the PostgreSQL 18 client library)
- OpenSSL 3.5.10 (`libssl`, `libcrypto`)
- MIT Kerberos 1.22.2 (`libkrb5`, `libk5crypto`, `libkrb5support`, `libgssapi_krb5`)
- Two builds of `libcom_err`
- OpenLDAP (`libldap`, `liblber`)
- Cyrus SASL (`libsasl2`)
- `libcrypt` and `libkeyutils`

The aarch64 wheel bundles the same set. The wheel's `licenses/` directory contains only psycopg's own `LICENSE.txt`.

Consequences:

- **Patch ownership.** With the binary wheel, fixes to OpenSSL, libpq and Kerberos reach AEGIS only when psycopg publishes a new wheel, so AEGIS would have to track those releases. With `psycopg[c]`, the same fixes arrive through base-image updates (Debian security updates). The psycopg documentation calls this local build the preferred approach for production.
- **Redistribution.** An AEGIS image that includes the binary wheel redistributes those libraries. The image must then ship their notices, and source offers for the LGPL-licensed ones. The licence of each bundled library has not yet been identified.
- **Proposed resolution at WP-002.** Compare `psycopg[c]` built against Debian 13 `libpq` with the binary wheel on four criteria: image size, build complexity, update path and notice burden. Then pick one. DEV leans towards `psycopg[c]` for production images because of the update path. The binary wheel remains acceptable for developer tooling.

### 4.3 Where the remaining reviews happen

| Item | Package | Required evidence |
|---|---|---|
| Driver packaging choice and notices for bundled libraries | WP-002 | The comparison in section 4.2; a licence list for each bundled or system library |
| Image SBOM, OS-package licences and source obligations | WP-002, before any image is distributed | An SBOM and licence report for each image digest |
| Frontend bundle inventory and third-party notices | WP-003 | A module-level bundle inventory and a generated notices file |
| Offline packages that redistribute build tooling (MPL-2.0, CC-BY-4.0) | WP-068 | Notices included in the package |

## 5. Replay results

All results in this section come from `logs/replay-425af2b/` and are tied to commit `425af2b24a48`. Each step in the logs has a timestamp and an exit code.

### 5.1 Backend: Django 6.1 and 5.2 LTS on the same tuple

The tuple: Python 3.14.11, DRF 3.18.3, Celery 5.7.0, Kombu 5.7.0, redis-py 8.2.0, psycopg 3.3.10, drf-spectacular 0.30.0 and PostgreSQL 18.7.

| Step | Django 6.1.4 | Django 5.2.20 |
|---|---|---|
| Offline image build with hash checking | exit 0 (image `sha256:88b7c88a…`) | exit 0 (image `sha256:88100744…`) |
| `check` | No issues, exit 0 | No issues, exit 0 |
| `check --deploy` | exit 0 with 4 warnings (W002, W003, W004, W008) | The same 4 warnings |
| `migrate` | exit 0 | exit 0 |
| `makemigrations --check --dry-run` | exit 0 | exit 0 |
| `spectacular --validate --fail-on-warn` | exit 0 | exit 0 |
| `GET /api/v1/ping` through Gunicorn | `{"status":"ok"}` | `{"status":"ok"}` |
| `pip-audit` | No known vulnerabilities | No known vulnerabilities |

The deploy warnings come from the minimal probe settings. They say nothing about the product baseline.

**Container hardening as rendered.** This is the output of `docker compose config`, recorded in `20-celery.log`:

- The app, worker and broker ran with a read-only root filesystem, `cap_drop: [ALL]` and `no-new-privileges`.
- The app and worker ran as UID 10001 (the image default). The broker ran as UID 999.
- **The database ran with image defaults:** a root entrypoint, a writable root filesystem and no capabilities dropped.

The probe therefore makes no hardening claim for PostgreSQL. WP-002 must design and test that hardening.

### 5.2 Celery and Valkey observations (F-002, claims narrowed)

| ID | What was done | What was observed | What it does **not** show |
|---|---|---|---|
| Auth | Sent an unauthenticated `PING` inside the broker container, and ran `redis.Redis(host='broker').ping()` from the backend network | `NOAUTH Authentication required.` and a client `AuthenticationError` with exit 1 | ACL design or how secrets are delivered |
| T1 | Enqueued 50 jobs with 2 worker processes | 50 rows `done`, 1 attempt each | Throughput |
| T2 | Enqueued the same 50 keys again **after** they had completed | The 50 rows stayed at 1 attempt; the tasks returned `already-done` | Exclusion of **concurrent** duplicates. The row lock is released before the work runs. |
| T3 | Settings: `acks_late`, `reject_on_worker_lost`, prefetch 1, `visibility_timeout=15`. Two 25 s tasks. The worker was killed with SIGKILL at 11:34:43Z. | The worker was ready again at 11:34:46Z. The unacked count was still 2 at +30 s and +60 s. The tasks were **received again at 11:36:15Z**, 92 s after the kill. They finished at 11:36:40Z, and the rows show `done` with `attempts=2`. | An upper bound on redelivery delay, behaviour with the 1 h default timeout, or duplicate side effects |
| T4 | Queued 20 messages with the worker stopped, then restarted the broker (AOF on) | The queue length was 20 before and after the restart. All 20 jobs were `done` after the worker started. | A crash during an AOF fsync window |
| T5 | Queued 10 jobs, then ran `FLUSHALL` on the broker | The messages were gone. The 10 rows stayed `queued` with 0 attempts. | Any recovery: the probe has no reconciliation |
| T6 | Ran Beat with the default scheduler, the schedule file on tmpfs, a 5 s schedule and a 22 s window | 4 "Sending due task" log lines; the tick row shows `attempts=4` | Scheduler failover or handling of missed ticks |
| T7 | Took an idle memory snapshot | Worker 152 MiB, PostgreSQL 43 MiB, Valkey 5 MiB | Behaviour under load |

Owning work: under DEC-033, WP-008/015 must define and test atomic job claims, bounded retries, the relationship between task timeouts and `visibility_timeout`, assertions about duplicate effects, and reconciliation after broker loss.

### 5.3 Proxy

A TLS request through Caddy 2.11.9 returned HTTP/2 200. Caddy ran as non-root UID 10002, with a read-only root filesystem, `cap_drop: ALL`, the admin endpoint off and an internal CA. A request that trusted only the system certificate store failed with curl exit 60, as expected.

**Probe deviation:** the overlay attached the proxy to both the `edge` and `backend` networks. The target design attaches it to `edge` only (trust-boundary map, section 3).

### 5.4 Frontend on Node 26.15.0 and npm 11.21.3

| Step | TypeScript 6.0.3 | TypeScript 7.0.2 variant |
|---|---|---|
| `npm ci` | exit 0, 0 vulnerabilities | — |
| `tsc -b` | exit 0 | exit 0 |
| `vite build` | exit 0 | exit 0 |
| `vitest run` | 1 passed | 1 passed |
| `eslint .` | exit 0 | **exit 2**: "typescript-eslint does not support TS 7.0" |
| `npm audit --omit=dev` | 0 vulnerabilities | — |

## 6. Recommendations that need a PO decision

### 6.1 D-02: Django line (revised)

Both lines passed every step identically on the same tuple. The decision therefore rests on support horizon, upgrade effort and fit with the ecosystem:

| Factor | Django 6.1 | Django 5.2 LTS |
|---|---|---|
| End of security support | Dec 2027 | Apr 2028 |
| Path to 6.2 LTS (supported to Apr 2030) | One feature-release upgrade | Three feature-release upgrades (deprecations in 6.0, 6.1 and 6.2) |
| `django-celery-beat` 2.9.0 | Cannot be installed | Can be installed |
| Evidence | Clean replay | Clean replay |

**Support and upgrade plan, whichever line is chosen:**

1. Pin the chosen patch release exactly. Apply patch releases through the dependency update policy (D-09), with CI as the gate.
2. Once 6.2 LTS is published upstream (planned for April 2027), open an upgrade work package. That package reruns this replay, the product test suite and the deprecation-warning check (`python -Wd`) against 6.2.
3. Finish the upgrade before security support for the current line ends: December 2027 for 6.1, or April 2028 for 5.2.
4. From 2028, Django moves to annual releases numbered by year (YYYY), each with 3 years of support. Revisit the upgrade cadence then.

**DEV recommendation:** Django 6.1. The upgrade to 6.2 is smaller, and AEGIS does not need `django-celery-beat`, which D-06 already excludes. Choose 5.2 LTS instead if the PO values four more months of support headroom more than the smaller upgrade.

Once product migrations exist, neither choice can be reversed except by upgrading forward. As DEC-027 requires, the 6.2 upgrade remains a proposal until 6.2 is actually released.

### 6.2 D-10: CI checkout and runner

- **Checkout candidate:** `actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803` (tag v6.1.0, commit date 2026-07-16), with `persist-credentials: false`.
  - The SHA-256 fix ("Fix checkout init for SHA-256 repositories", actions/checkout#2439) first shipped in v6.0.3. It is an ancestor of the candidate commit; this was checked with `git merge-base --is-ancestor` on a clone of the upstream repository.
  - The fix runs `git init --object-format=sha256` when a 64-character SHA is supplied, or when the repository's hash-algorithm API reports `sha256`.
  - `persist-credentials` defaults to `true` in the action's `action.yml`, so the workflow must set it to `false` explicitly.
- **Runner:** a GitHub-hosted `ubuntu-24.04` runner. The repository is public.
- **Blocker:** this session could not read the repository's Actions settings. The request was refused with "Access to this GitHub Actions path is not permitted through this proxy" (HTTP 403). A workflow run also counts as WP-001 implementation, which is not yet authorised. Until the first run, the Git version on the hosted runner and its SHA-256 support remain unverified. The evidenced failure path remains an item for the implementation review.

## 7. Repository, tooling and CI baseline

The PO approved D-09 (locking policy), D-10 (CI policy), D-11 (layout and command categories) and D-13 (staged services) in DEC-027. The substance of r1 sections 7.1–7.4 is unchanged in r2:

- **Layout:** `backend/`, `frontend/`, `deploy/`, `docs/`, `project/`, `.github/workflows/`.
- **Locking:** uv, with a hashed export for images; `npm ci` with the lockfile; images pinned by digest.
- **Commands:**
  - Backend: `uv sync --locked`, `uv run ruff check`, `uv run ruff format --check`, `uv run mypy`, `uv run pytest`.
  - Frontend: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`.
- **CI:**
  - `permissions: contents: read`
  - Actions pinned by SHA
  - No `pull_request_target`
  - A dependency audit and a secret scan
  - SBOMs generated from the lockfiles
  - An evidenced failure path

None of these commands exists in the repository yet.

## 8. Decision status

| ID | PO disposition (DEC-027) | What changed in r2 |
|---|---|---|
| D-01 | Accepted (Python 3.14) | — |
| D-02 | Revision requested | Section 6.1: both lines replayed on the same tuple; support and upgrade plan |
| D-03 | Deferred to WP-003 | The OpenAPI generator was replayed on both lines; its support gap remains a WP-003 check |
| D-04 | Deferred to WP-002 | Section 4.2: inventory of bundled libraries and patch ownership |
| D-05, D-07 | Leading candidates, deferred to WP-002 | PostgreSQL hardening is explicitly marked as not evidenced |
| D-06 | Design screening, deferred to WP-008/015 | Section 5.2: claims narrowed |
| D-08 | TypeScript 6.0 as candidate, deferred to WP-003 | Replayed on Node 26.15.0 |
| D-09, D-11, D-13 | Approved | — |
| D-10 | Approved with conditions | Section 6.2: checkout candidate and runner blocker |
| D-12 | Apply once implementation is authorised | — |
| ADR-003 | Proposed | Revised: boundaries between bootstrap scope and later packages |

## 9. Risk notes for the PO

The PO registered the r1 risk notes in RISK_REGISTER.md on 2026-12-14. Two notes are new in r2:

- The psycopg binary wheel vendors OpenSSL and Kerberos, so how quickly patches arrive depends on psycopg releases (section 4.2).
- The PostgreSQL probe container ran with image-default privileges, so its hardening has not been evidenced (section 5.1).

## 10. Sources (retrieved 2026-12-14)

- Django support table: <https://www.djangoproject.com/download/>
- Django annual release cycle: <https://djangoproject.com/weblog/2026/aug/10/annual-release-cycle>
- Python versions: <https://devguide.python.org/versions/>
- PostgreSQL versioning: <https://www.postgresql.org/support/versioning>
- Node.js releases: <https://nodejs.org/en/about/releases/>
- Node 26.15.0 tarball and checksums: <https://nodejs.org/dist/v26.15.0/>
- Psycopg 3 installation (binary versus local build, production preference): <https://www.psycopg.org/psycopg3/docs/basic/install.html>
- actions/checkout SHA-256 init: <https://github.com/actions/checkout/blob/main/src/git-command-manager.ts> and PR <https://github.com/actions/checkout/pull/2439>. The v6.1.0 `CHANGELOG.md` and `action.yml` were read from a clone of `https://github.com/actions/checkout` at `d23441a48e51`.
- Celery Redis transport: <https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html>
- Valkey licence: <https://raw.githubusercontent.com/valkey-io/valkey/unstable/COPYING>
- Caddy licence: <https://raw.githubusercontent.com/caddyserver/caddy/master/LICENSE>
- Package metadata: `https://pypi.org/pypi/<name>/json` and `npm view <name>`
