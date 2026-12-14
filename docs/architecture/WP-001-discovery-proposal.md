# WP-001 — Discovery proposal for DEC-027 (bootstrap stack, dependency/licence policy and CI baseline)

| Field | Value |
|---|---|
| Status | **Proposed** — awaiting PO review. Nothing in this document is approved. |
| Author | Developer (DEV) |
| Date (UTC) | 2026-12-14 |
| Assignment | [COORD-20261214-PO-001](../../project/AGENT_COORDINATION.md#coord-20261214-po-001--wp-001-architecture-discovery) |
| Decision request | [COORD-20261214-DEV-001](../../project/AGENT_COORDINATION.md#coord-20261214-dev-001--dec-027-decision-request-bootstrap-stack-dependency-policy-and-ci) |
| Repository base | `main` at `666fb81a58cfa38abd2bdbaebbe55c4a7799c3480af689c94e0978834420a9f1` |
| Evidence | [wp-001-evidence/](wp-001-evidence/README.md) |
| Related | DEC-026, DEC-027, DEC-052, ADR-001, ADR-003 (drafts in `docs/adr/`), ADR-004/005/006 screening, ADR-019, ADR-028, NFR-006, SEC-009, SEC-010, SEC-014, RSK-002, RSK-018–021, RSK-034 |

## 1. Summary

The candidate baseline from VISION.md section 7 is technically viable on currently supported upstream versions. Every probed combination built, migrated, served an API, generated a valid OpenAPI document and executed background jobs in a hardened, non-root container topology. Three findings change the "take the latest of everything" answer:

1. **`django-celery-beat` 2.9.0 does not allow Django 6.1** (`Django<6.1`). The recommended path is Django 6.1 without `django-celery-beat`, keeping dynamic schedules in AEGIS's own PostgreSQL tables (decided at WP-015). The alternative is Django 5.2 LTS with `django-celery-beat`.
2. **TypeScript 7.0 is not supported by `typescript-eslint` 8.75** (peer range `<6.1.0`; ESLint aborts with an explicit "does not support TS 7.0" error). `tsc`, Vite and Vitest work on 7.0.2. Recommend TypeScript 6.0.x until `typescript-eslint` supports 7.x.
3. **Celery redelivery after a worker crash is bounded by the Redis-transport `visibility_timeout`**, not immediate. With a 15 s timeout, killed tasks were redelivered about 90 s after the crash. A wiped broker loses queued messages, which remained visible only as `queued` rows in PostgreSQL. This confirms DEC-052: durable job state must live in PostgreSQL with reconciliation, and tasks must be idempotent.

Each recommendation below is independently decidable (D-01 to D-13 in section 8).

## 2. Method and limits

- Upstream versions, support windows and licence metadata were read on 2026-12-14 from PyPI JSON, the npm registry and the official project pages listed in section 10.
- Runtime probes ran in a disposable cloud container (section "Environment" in the evidence README). Probes used synthetic data only, an internal Docker network and no external targets.
- **Not representative:** the host is a 4 vCPU / 15 GiB cloud VM with cgroup v1. Memory figures are idle snapshots, not workload measurements. The 2–4 GB and 1,000-domain targets remain unverified.
- **Not run / blocked:** ARM64 runtime (only ARM64 wheel availability was checked), container image SBOM and OS-package licence scan (no Syft/Trivy available; GHCR blob storage blocked), Node 26 build (the frontend probe ran on host Node 22.23.5), Playwright, GitHub Actions execution, IPv6, migration rollback, backup/restore. These belong to the owning work packages listed in section 7.

## 3. Candidate version, support and licence matrix

Support dates come from the official sources in section 10. "Probe" refers to the evidence logs.

### 3.1 Backend runtime

| Component | Recommended | Support / EOL (upstream) | Licence | Probe result | Alternative |
|---|---|---|---|---|---|
| Python | **3.14.x** (image `python:3.14-slim`, Debian 13) | Bugfix now; EOL 2030-10 | PSF-2.0 | PASS: build, check, migrate, OpenAPI, Celery (`evidence-py314.log`, `evidence-celery.log`) | 3.13.x (security-only since Oct 2026, EOL 2029-10): PASS for check/migrate/OpenAPI (`evidence-py313.log`) |
| Django | **6.1.x** now; upgrade to **6.2 LTS** after its April 2027 release | 6.1: mainstream to Apr 2027, extended to Dec 2027. 6.2 LTS: extended to Apr 2030 | BSD-3-Clause | PASS (6.1.4) | 5.2 LTS (5.2.20, extended to Apr 2028). Resolves with the same stack plus `django-celery-beat` (`alt-django52-resolution.txt`). Later 5.2 → 6.2 hop crosses three feature releases of deprecations. |
| Django REST Framework | **3.18.x** | Declares Django 5.2, 6.0, 6.1 | BSD-3-Clause | PASS (3.18.3) | — |
| OpenAPI generation | **drf-spectacular 0.30.x** | Classifiers stop at Django 6.0; Django 6.1 not declared | BSD-3-Clause | PASS: `spectacular --validate --fail-on-warn` exit 0 on 6.1.4 | Hand-maintained OpenAPI with contract tests (higher maintenance); re-check before WP-003 adoption |
| PostgreSQL driver | **psycopg 3.3.x** (`[binary]` wheels) | Python ≥3.10 | **LGPL-3.0-only**; binary wheel bundles libpq and its TLS libraries | PASS (3.3.10) | `psycopg[c]` built against the base image's libpq (adds compiler stage, system-library notices instead of bundled ones) |
| WSGI server | **Gunicorn 27.x** | Python ≥3.10 | MIT | PASS behind Caddy | Uvicorn/ASGI only when an async requirement is demonstrated |
| Task queue | **Celery 5.7.0 + Kombu 5.7.0** (Celery pins Kombu exactly) | Python 3.10–3.14 | BSD-3-Clause | PASS: enqueue/consume, idempotent re-delivery, crash redelivery, broker restart | See 3.2 |
| Broker client | **redis-py 8.2.x** (Kombu requires `>=6.4,<9`) | — | MIT | PASS against Valkey 9.2.2 | `valkey` client 6.2 is not what Kombu's `redis` transport imports; not proposed |
| Scheduler | **Celery Beat with the default `PersistentScheduler`** (fixed ticks only) | — | BSD-3-Clause | PASS: starts on read-only root FS with schedule file on tmpfs (`beat.out`) | `django-celery-beat` 2.9.0 — **incompatible with Django 6.1** (uv resolution failure recorded in section 5.3) |

### 3.2 Services and images

| Component | Recommended | Support / EOL | Licence | Probe result | Alternative |
|---|---|---|---|---|---|
| Database | **PostgreSQL 18.x** (`postgres:18`) | EOL 2030-11-14 | PostgreSQL Licence | PASS (18.7). Note: the 18 image uses `/var/lib/postgresql` as its volume root. | 17.x (EOL 2029-11). 19.0 was released 2026-11-19; defer until a later minor and a migration test. |
| Broker | **Valkey 9.2.x** (`valkey/valkey:9`) | Active upstream; 9.2.2 in the official image. No formal EOL table found in this session | BSD-3-Clause | PASS: auth enforced, AOF persistence kept 20 queued messages across a restart | Redis 8 (licence terms not re-verified in this session; DEV understanding is an RSALv2/SSPLv1/AGPLv3 choice, to be confirmed before it is considered). **Broker-less PostgreSQL-backed queue** (removes one mandatory service; not probed; needs its own durability and locking design). |
| Reverse proxy | **Caddy 2.11.x** (`caddy:2`) | Active | Apache-2.0 | PASS: non-root UID 10002, `cap_drop: ALL`, read-only root, `admin off`, internal TLS, HTTP/2; untrusted CA correctly rejected by curl (exit 60) | nginx (manual certificate lifecycle). Existing operator proxy (ADM-016, WP-002). |
| Application base image | **`python:3.14-slim`** pinned by digest | Debian 13 | Debian packages: mixed (GPL, LGPL, MIT …) | Image builds offline with `pip --require-hashes --no-index`; runs as UID 10001 | Distroless/Chainguard images (smaller attack surface, more build complexity; vendor terms to review) |
| Frontend build stage | **Node 26 LTS** (`node:26-slim`), build stage only | LTS line (v26.15.0 on 2026-12-07) | MIT | **NOT RUN** on 26. Probe ran on host Node 22.23.5. | Node 24 LTS (maintenance; v24.24.0) |

### 3.3 Frontend toolchain (adoption gate WP-003)

| Component | Recommended | Licence | Probe result | Note |
|---|---|---|---|---|
| React / react-dom | 19.3.x | MIT | PASS: build and component test | — |
| Vite / @vitejs/plugin-react | 8.4.x / 6.3.x | MIT | PASS | Requires Node `^20.19 \|\| >=22.12` |
| TypeScript | **6.0.x** | Apache-2.0 | PASS on 6.0.3 for `tsc -b`, build, test, ESLint | 7.0.2: `tsc`, build and test PASS; **ESLint FAIL** (typescript-eslint unsupported) |
| Tailwind CSS (+ `@tailwindcss/vite`) | 4.3.x | MIT | PASS; class-based dark variant compiled | Uses lightningcss (MPL-2.0) at build time only |
| shadcn/ui | CLI 4.24.x; components copied into the repo | MIT | **NOT RUN** | Components become first-party source; their Radix UI dependencies need the same licence review at WP-003 |
| i18next / react-i18next | 27.2.x / 18.0.x | MIT | PASS: translated text rendered; markup in interpolated values stayed text (no element created) | Keep `escapeValue: false` only because React escapes output; never combine with `dangerouslySetInnerHTML` |
| Vitest / jsdom / Testing Library | 5.1.x / 31.x / 16.3.x | MIT | PASS (1 test) | — |
| ESLint / typescript-eslint | 10.17.x / 8.75.x | MIT | PASS with TS 6.0.3 | — |
| Playwright | 1.66.x | Apache-2.0 | **NOT RUN** | Adopt with the first end-to-end workflow |

### 3.4 Development and supply-chain tooling (not shipped)

| Tool | Version seen | Licence | Use | Probe |
|---|---|---|---|---|
| uv | 0.11.32 | MIT OR Apache-2.0 | Python locking with hashes, virtualenvs | PASS (`uv pip compile --generate-hashes`) |
| pip | bundled in base image | MIT | Hash-checked offline install inside the image | PASS (`--require-hashes --no-index`) |
| pytest / pytest-django | 9.2.0 / 4.14.0 | MIT / BSD-3-Clause | Backend tests | NOT RUN |
| Ruff / mypy / django-stubs | 0.17.7 / 2.4.1 / 6.1.3 | MIT | Lint, format, types | NOT RUN |
| pip-audit | 2.10.1 | Apache-2.0 | Python vulnerability audit | PASS: "No known vulnerabilities found" for the locked probe set (PyPI advisory source) |
| npm audit | npm 10.9.9 | — | JS vulnerability audit | PASS: 0 vulnerabilities (`--omit=dev`) |
| cyclonedx-bom (Python) / @cyclonedx/cyclonedx-npm | 9.0.2 / — | Apache-2.0 | Lockfile SBOMs | NOT RUN |

## 4. Licence assessment (SEC-010, AC-SEC-010)

Project licence: **AGPL-3.0-only** (DEC-026). Findings from the probe inventories (`logs/licences-py.txt`, `logs/licences-npm.txt`):

| Scope | Result |
|---|---|
| Python runtime set (33 distributions) | All permissive (BSD, MIT, Apache-2.0, PSF-2.0, ISC-style) except **psycopg / psycopg-binary: LGPL-3.0-only**. LGPLv3 code may be combined with AGPLv3 code. Obligations when distributing images: ship the LGPL text and notices, keep psycopg replaceable (it is a separately installed package; satisfied by normal Python packaging). The binary wheel bundles libpq and TLS libraries whose notices must also be shipped. Three packages (`prompt_toolkit`, `sqlparse`, `wcwidth`) declare licences only via classifiers; record the licence file in the SBOM. |
| Frontend runtime bundle | 9 packages from `npm ls --omit=dev`; React, i18next and their dependencies are MIT. TypeScript and `@types/react` appear only as optional peer metadata and are not bundled. The built JavaScript must carry third-party notices (MIT requires the copyright notice to accompany copies). |
| Frontend build-only (230 packages) | MIT, ISC, Apache-2.0, BSD, BlueOak-1.0.0, 0BSD, **MPL-2.0** (`lightningcss`, used by Tailwind at build time; not redistributed in the bundle) and **CC-BY-4.0** (browser compatibility data, build-time). No obligation arises unless these files are redistributed; offline build packages (WP-068) would redistribute them and need notices. |
| Container images | **NOT RUN.** Debian and Alpine base images contain GPL/LGPL packages. Distributing AEGIS images creates source-availability and notice obligations for those packages. Requires an image SBOM and licence report at WP-002, before any image is published. |
| Datasets and feeds | Not applicable to bootstrap. Remain gated by DEC-045/049. |

No AGPL-incompatible runtime dependency was found in the probed sets. This is a metadata-level screen, not legal advice; the PO decides whether human or expert review is needed (RSK-021).

## 5. Compatibility and behaviour results

All commands, timestamps and exit codes are in `logs/`.

### 5.1 Backend (Python 3.14.11, Django 6.1.4, DRF 3.18.3, Celery 5.7.0, Kombu 5.7.0, redis-py 8.2.0, psycopg 3.3.10, drf-spectacular 0.30.0)

| Check | Result |
|---|---|
| `manage.py check` | PASS (exit 0) |
| `manage.py check --deploy` | Exit 0 with 4 expected warnings (W002 X-Frame-Options, W003 CSRF middleware, W004 HSTS, W008 SSL redirect). The probe settings are deliberately minimal; the product baseline must clear these in WP-003/WP-004. |
| `migrate` against PostgreSQL 18.7 | PASS |
| `makemigrations --check --dry-run` | PASS (no drift) |
| `spectacular --validate --fail-on-warn` | PASS (OpenAPI 3.0.3) |
| HTTP API via Gunicorn | PASS: `GET /api/v1/ping` → `{"status":"ok"}` |
| Process identity | App UID 10001, broker UID 999; all hardened services ran with read-only root, `cap_drop: ALL`, `no-new-privileges` |
| Egress from the internal network | Blocked as intended (`getaddrinfo` failure). Consequence: services that must reach the internet (worker checks, collectors, ACME) need an explicit egress network. |
| ARM64 | Wheel availability only: all 33 packages have `manylinux` aarch64 wheels for cp313 and cp314. Runtime NOT RUN. |

### 5.2 Celery and Valkey

| Test | Setup | Result |
|---|---|---|
| Unauthenticated broker access | Valkey `protected-mode yes`, no password | Clients on the network were **denied**. Production must use authentication; the probe then set a password. Unauthenticated `PING` afterwards → `NOAUTH`. |
| T1 enqueue/consume | 50 jobs | PASS: 50 `done`, 1 attempt each |
| T2 duplicate delivery | Same 50 keys enqueued again | PASS: 50 `already-done`, no second execution (row lock + state check) |
| T3 worker crash | `acks_late`, `reject_on_worker_lost`, prefetch 1, `visibility_timeout=15`, task 25 s, `SIGKILL` at ~8 s | PASS with latency: 2 unacked messages remained, redelivered ~90 s after the kill, completed with `attempts=2`. With Kombu's default visibility timeout (1 h) redelivery would take about an hour; long tasks exceeding the timeout would run twice. |
| T4 broker restart | AOF on, 20 queued messages, worker stopped | PASS: 20 messages present after restart, all processed |
| T5 broker data loss | `FLUSHALL` with 10 queued jobs | Messages lost; 10 PostgreSQL rows stayed `queued`. Demonstrates the need for a database-owned job record and a reconciliation sweep. |
| T6 Beat | Default scheduler, schedule file on tmpfs | PASS: starts on read-only root |
| Idle memory | No load | app 108–134 MiB (2 Gunicorn workers), worker 142 MiB (concurrency 2), PostgreSQL 52–57 MiB, Valkey 5–6 MiB, Caddy 16 MiB. **About 350 MiB total idle.** Not a workload measurement. |

### 5.3 Resolution conflicts

```
django==6.1.4 + django-celery-beat==2.9.0
  → No solution: django-celery-beat>=2.9.0 depends on django>=2.2,<6.1
django>=5.2,<5.3 + django-celery-beat==2.9.0
  → django==5.2.20, django-celery-beat==2.9.0 (resolves)
typescript@7.0.2 + typescript-eslint@8.75.0
  → npm ERESOLVE peer warning (typescript ">=4.8.4 <6.1.0"); eslint exits 2
```

## 6. Recommendations with rationale

### 6.1 Django 6.1 now, 6.2 LTS next (D-02)

v0.1 work will extend into 2027. Starting on 6.1 makes the move to 6.2 LTS (supported to April 2030) a single feature-release hop, versus three from 5.2. The cost is losing `django-celery-beat`, which AEGIS does not need: VISION requires adaptive, per-domain, versioned schedules that are business data, and DEC-052 requires durable job state independent of the broker. Those belong in AEGIS-owned tables, with Beat emitting a fixed "dispatch due jobs" tick. **Reversal:** if the PO prefers 5.2 LTS, the same lock resolves today; only the later upgrade path changes. **Hard deadline:** 6.1 extended support ends December 2027; the 6.2 upgrade must be planned before then.

### 6.2 Celery/Valkey retained, with conditions for WP-008/015 (D-06)

The combination works. It is not, by itself, a durable job system. Proposed conditions for adoption at WP-008: authenticated broker on a private network with AOF; `acks_late` + `reject_on_worker_lost` + prefetch 1; a `visibility_timeout` longer than the longest task's hard time limit; every task idempotent against a PostgreSQL job row; a reconciliation sweep that re-enqueues jobs stuck in `queued`/`running` beyond a bound. The simplest alternative is a PostgreSQL-backed queue with no broker at all; it removes one service and the "broker vs database" split-brain, at the cost of building or adopting less mature queue semantics. I recommend keeping Celery/Valkey because it is the approved baseline and passed every probe, and recording the PostgreSQL queue as the fallback if WP-008 reliability tests fail.

### 6.3 TypeScript 6.0 (D-08)

TypeScript 7 is the native compiler and builds faster, but linting is a mandatory CI check. Stay on 6.0.x, pin exactly, and re-evaluate when `typescript-eslint` supports 7.x.

### 6.4 Staged service introduction (D-13)

| Option | Services at WP-002 | Pros | Cons |
|---|---|---|---|
| A. Full six-service baseline at WP-002 | proxy, app, worker, scheduler, db, broker | Topology fixed early; fewer later compose changes | Services with no consumer until WP-008; more to secure and document early (RSK-019) |
| **B. Staged (recommended)** | WP-002: proxy, app, db, one-shot migrate. WP-008: add worker, scheduler, broker | Each service introduced with its first real consumer and its tests; smaller first deployable slice | One topology change at WP-008; upgrade path must handle service addition |

Option B matches DEC-052 ("justify introducing each service in its owning package").

## 7. Repository, tooling and CI proposal (D-09 to D-12)

### 7.1 Layout

```
backend/          pyproject.toml, uv.lock, src/aegis/ (Django project; modules as Django apps), tests/
frontend/         package.json, package-lock.json, src/, tests/
deploy/           compose.yaml, Caddyfile, Dockerfile (WP-002)
docs/             adr/, architecture/, installation/, administration/, security/, api/
project/          governance (PO-owned)
.github/workflows/
```

One multi-stage Dockerfile builds the frontend in a Node stage and copies only compiled assets into the Python image (no production Node service; DEC-052). How the app serves compiled assets (WhiteNoise vs proxy file server) is decided at WP-003.

### 7.2 Locking and dependency policy

- Python: `pyproject.toml` with exact top-level pins, `uv.lock` committed. Images install from `uv export --format requirements-txt` with hashes using plain `pip --require-hashes --no-index` from a prepared wheelhouse, so the runtime image needs no uv and the same path supports offline builds (probe-proven).
- JavaScript: exact versions (`save-exact`), `package-lock.json` committed, `npm ci` only.
- Images: pin by digest in Compose/Dockerfiles; record tag and digest together.
- Updates: automated update PRs (Renovate or Dependabot; Dependabot is built into GitHub and needs no extra service), grouped, never auto-merged.
- New runtime dependencies require a licence and maintenance check in the PR description; major or mandatory ones need a PO decision (AGENTS.md section 6).

### 7.3 Canonical commands (proposed; **not implemented yet**)

| Purpose | Command |
|---|---|
| Backend setup | `cd backend && uv sync --locked` |
| Backend lint/format/types | `uv run ruff check . && uv run ruff format --check . && uv run mypy` |
| Backend tests | `uv run pytest` (with a disposable PostgreSQL) |
| Frontend setup | `cd frontend && npm ci` |
| Frontend checks | `npm run lint && npm run typecheck && npm test && npm run build` |
| Audits | `uv run pip-audit` (or against the exported lock), `npm audit --omit=dev` |

### 7.4 CI baseline (GitHub Actions)

- Workflow-level `permissions: contents: read`; elevate per job only where needed.
- Third-party actions pinned to full commit SHAs; no `pull_request_target`; no secrets for pull-request jobs.
- Jobs: backend lint/types/tests (PostgreSQL service container), frontend lint/types/tests/build, lockfile consistency (`uv lock --check`, `npm ci`), dependency audit, secret scan (GitHub secret scanning/push protection where available, plus `gitleaks` in CI — MIT), licence report.
- **Evidenced failure path:** demonstrate a red run with an intentionally failing check on a throw-away branch and record the run link.
- **When later controls apply:** lockfile SBOMs (CycloneDX) from WP-001 once lockfiles exist; image vulnerability scan and image SBOM at WP-002 when the first image is built; signing and signature verification at WP-010 or first public distribution (DEC-050).
- **Open check:** this repository uses Git's SHA-256 object format. Verify that `actions/checkout` and every CI tool handle it before relying on CI evidence. Not verified here.

### 7.5 Licence metadata (DEC-026 follow-up, after readiness)

Add `license = "AGPL-3.0-only"` to `backend/pyproject.toml`, `"license": "AGPL-3.0-only"` to `frontend/package.json`, a licence section in README, and SPDX headers if the PO wants per-file headers. The root `LICENSE` already contains the AGPLv3 text.

## 8. Decision items for the PO

| ID | Decision | Recommendation | Main alternative | Gate |
|---|---|---|---|---|
| D-01 | Python runtime | 3.14.x | 3.13.x | WP-001 |
| D-02 | Django line | 6.1.x → 6.2 LTS by Dec 2027 | 5.2 LTS | WP-001 (ADR-003) |
| D-03 | API/OpenAPI | DRF 3.18 + drf-spectacular 0.30, re-check 6.1 support before WP-003 | Hand-maintained OpenAPI | WP-003 |
| D-04 | PostgreSQL driver | psycopg 3.3 binary wheels, LGPL notices shipped | psycopg C build on system libpq | WP-002 |
| D-05 | Database | PostgreSQL 18.x | 17.x | WP-002 (ADR-005) |
| D-06 | Jobs | Celery 5.7/Kombu 5.7/redis-py 8.2/Valkey 9.2 with the section 6.2 conditions; no django-celery-beat | PostgreSQL-backed queue; Redis 8 | WP-008 (ADR-006) |
| D-07 | Reverse proxy | Caddy 2.11, non-root, admin off | nginx; operator proxy | WP-002 |
| D-08 | Frontend toolchain | Node 26 build-only, React 19.3, Vite 8.4, TS 6.0, Tailwind 4.3, Vitest 5.1, i18next 27 | Node 24; TS 7 without type-aware lint | WP-003 (ADR-004) |
| D-09 | Locking | uv + uv.lock + hashed export; npm lockfile + `npm ci`; digest-pinned images | pip-tools | WP-001 |
| D-10 | CI | Section 7.4 | — | WP-001 |
| D-11 | Repository layout and commands | Sections 7.1, 7.3 | Single Python package with embedded frontend | WP-001 |
| D-12 | Licence metadata | Section 7.5 | — | WP-001 |
| D-13 | Service introduction | Staged (Option B) | Full six services at WP-002 | WP-002/008 |
| ADR-001 | Modular monolith | Accept draft | See ADR | WP-001 |
| ADR-003 | Django/DRF backend | Accept draft | See ADR | WP-001 |

AGENTS.md section 6 reserves "production dependencies" changes to the human project owner after PO recommendation. The PO should decide whether accepting this baseline needs human confirmation.

## 9. Risks observed (for PO registration)

| Proposed risk | Evidence | Suggested treatment |
|---|---|---|
| OpenAPI generator does not declare Django 6.1 support | drf-spectacular 0.30.0 classifiers | Contract tests on the generated schema; re-check before WP-003 |
| Duplicate or delayed task execution after crashes | T3 | Idempotent tasks, DB job rows, timeout > hard time limit, reconciliation (DEC-033) |
| Broker loss drops queued work silently | T5 | DB-owned job state, reconciliation, health signal for stuck jobs |
| Toolchain version skew (TS 7 vs typescript-eslint) | Section 5.3 | Exact pins, grouped updates, CI lint gate |
| SHA-256 Git object format with CI tooling | `git rev-parse --show-object-format` → `sha256` | Verify in the first CI run |
| Image licence obligations unassessed | Section 4 | Image SBOM and licence report at WP-002 before publishing |
| Local working copy drift (human owner's machine) | See coordination message DEV-001 | Owner reconciles local checkout |

## 10. Sources (retrieved 2026-12-14)

- Django download/support table: <https://www.djangoproject.com/download/>
- Django annual release cycle announcement: <https://djangoproject.com/weblog/2026/aug/10/annual-release-cycle>
- Python version status: <https://devguide.python.org/versions/>
- PostgreSQL versioning policy: <https://www.postgresql.org/support/versioning>
- PostgreSQL backup documentation (DEC-052 reference): <https://www.postgresql.org/docs/current/backup.html>
- Node.js releases: <https://nodejs.org/en/about/releases/>
- Celery Redis transport documentation (DEC-052 reference): <https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html>
- Celery 5.7.0 release summary: <https://newreleases.io/project/pypi/celery/release/5.7.0> (secondary source; the Celery changelog is authoritative)
- Valkey 9.1 announcement: <https://www.linuxfoundation.org/press/valkey-enhances-efficiency-security-and-modular-performance-with-9.1-release-and-new-ecosystem-integrations>
- Valkey licence (BSD-3-Clause): <https://raw.githubusercontent.com/valkey-io/valkey/unstable/COPYING>
- Caddy licence (Apache-2.0): <https://raw.githubusercontent.com/caddyserver/caddy/master/LICENSE>; image label `org.opencontainers.image.licenses=Apache-2.0`
- Package metadata: `https://pypi.org/pypi/<name>/json` and `npm view <name>` (versions, licences, `requires_python`, `engines`, peer dependencies) as captured in the evidence logs.
