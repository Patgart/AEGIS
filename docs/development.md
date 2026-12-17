<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Development

Status: WP-001 bootstrap (COORD-20261214-PO-004), extended by WP-002 (`deploy/`) and the isolated WP-003 shell (`frontend/`, COORD-20261216-PO-005). These are the canonical commands approved as DEC-027 D-11.

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | uv project: `pyproject.toml`, hashed `uv.lock`, `src/aegis/` (Django project), `tests/`, `manage.py` |
| `frontend/` | Application shell: React/TypeScript/Vite, exact `package.json` versions and `package-lock.json` (ADR-004, proposed) |
| `backend/contracts/openapi/` | REST API v1 contract, locked by the PO at revision 5 (ADR-014) |
| `backend/src/aegis/api/` | API v1 runtime code (ADR-014): problems, request IDs, strict queries, `getApiMeta` |
| `backend/apidev/` | Development/CI only, not in the image: `apidev.urls` (serves `getApiMeta`), schema settings and declarations, runtime-only smoke check, closures and notices |
| `backend/schema_tests/` | Generated OpenAPI vs the locked contract (development group) |
| `docs/` | Architecture, ADRs and (later) installation, administration, security and API docs |
| `project/` | Governance, owned by the Product Owner |
| `.github/workflows/ci.yml` | CI and security baseline |
| `.github/ci-tools/requirements.txt` | Hash-locked uv version for CI |

## The backend scaffold is not deployable

`backend/src/aegis/settings.py` has no database, URL configuration, WSGI/ASGI entry point, installed product app or service image. Those need their own reviews (WP-002, WP-003). Its defaults fail closed:

- `AEGIS_SECRET_KEY` must be set to a random value of at least 50 characters, or settings refuse to load. There is no default and no secret in the repository. The test settings (`backend/tests/settings.py`) generate a fresh random value per process.
- `DEBUG` is `False`, `ALLOWED_HOSTS` is empty, and HTTPS, HSTS, secure cookies, `nosniff`, referrer and frame policies are on.
- `manage.py check --deploy` reports no errors and exactly two deliberate warnings: `security.W020` (no allowed hosts while the scaffold serves nothing) and `security.W021` (HSTS preload stays an operator decision). A smoke test fails if any other warning appears.

## Prerequisites

- Python 3.14 (`backend/.python-version`)
- uv 0.13.15 (enforced by `required-version` in `backend/pyproject.toml`). Install the hash-locked copy with
  `python3.14 -m pip install --require-hashes --no-deps -r .github/ci-tools/requirements.txt`.

## Backend commands

Run from `backend/`:

| Purpose | Command |
|---|---|
| Install exactly the locked dependencies | `uv sync --locked` |
| Check the lockfile matches `pyproject.toml` | `uv lock --check` |
| Lint | `uv run ruff check` |
| Format check | `uv run ruff format --check` |
| Types (mypy strict, django-stubs) | `uv run mypy` |
| Bootstrap smoke tests | `uv run pytest` |
| Export hashed locks | `uv export --frozen --format requirements-txt --all-groups --no-emit-project -o ../ci-output/requirements-all.lock.txt` and the same with `--no-dev` for `requirements-runtime.lock.txt` |
| Dependency audit | `uv run pip-audit --strict --require-hashes --disable-pip -r ../ci-output/requirements-all.lock.txt` |
| Lockfile SBOM (CycloneDX 1.6) | `uv run cyclonedx-py requirements --pyproject pyproject.toml --of JSON --sv 1.6 --output-reproducible --validate -o ../ci-output/sbom-backend-runtime.cdx.json ../ci-output/requirements-runtime.lock.txt` |
| Secret scan (full history) | `gitleaks git --redact --no-banner --exit-code 1 .` from the repository root, gitleaks 8.30.1 |

## Frontend commands

Prerequisites: Node.js 26.15.0 and npm 11.21.3 (`frontend/.nvmrc`, `engines`, `engine-strict`). CI installs the official tarball and checks its SHA-256 against `SHASUMS256.txt`. `.npmrc` disables dependency lifecycle scripts.

Run from `frontend/`:

| Purpose | Command |
|---|---|
| Install exactly the locked dependencies | `npm ci` |
| Registry signatures and audit | `npm audit signatures` and `npm audit` |
| Lint (ESLint, strict type-checked) | `npm run lint` |
| Types | `npm run typecheck` |
| Unit tests (Vitest, jsdom) | `npm test` |
| Build and post-build checks | `npm run build` (writes `dist/`, including `third-party-inventory.json` and `THIRD-PARTY-NOTICES.txt`) |
| Everything above except install and audit | `npm run check` |
| Local development server | `npx vite` (synthetic data only; the shell makes no API calls) |

The API contract checks run with the backend tests: `uv run pytest tests/test_openapi_contract.py`. The disposable DRF/drf-spectacular compatibility probe has its own lock: `cd docs/architecture/wp-003-evidence/drf-probe && uv sync --locked && uv run --locked pytest -v`.

The PostgreSQL contention tests (F-027) need a disposable server and are skipped without one: `AEGIS_TEST_PG_DSN="host=127.0.0.1 port=5432 user=postgres dbname=postgres" uv run pytest tests/test_pg_contention.py`. Use synthetic data only; each test creates and drops its own schema. CI runs them in the `backend-postgres` job against the official PostgreSQL image.

API v1 (WP-003, PO-004), from `backend/`:

- Tests (API tests in `tests/api/`): `uv run pytest`.
- Schema parity and drift (development group): `uv run pytest schema_tests --ds=apidev.schema_settings`.
- Runtime-only check, with exactly the closure the image installs: `UV_PROJECT_ENVIRONMENT=/tmp/aegis-runtime uv sync --locked --no-dev`, then `UV_PROJECT_ENVIRONMENT=/tmp/aegis-runtime uv run --locked --no-dev --no-sync python -m apidev.runtime_smoke`.
- Local server: `DJANGO_SETTINGS_MODULE=apidev.settings PYTHONPATH=src:. uv run gunicorn aegis.wsgi`, then request `/api/v1/meta` with `Host: aegis.example.test` and `X-Forwarded-Proto: https`.
- After a runtime dependency change: `uv run python -m apidev.notices --write` (CI checks `THIRD-PARTY-NOTICES.txt`).

Update dependencies with `uv lock --upgrade-package <name>` and commit `pyproject.toml` and `uv.lock` together. New runtime dependencies need a licence and maintenance check in the PR description, and major or mandatory ones need a PO decision (AGENTS.md section 6).

## CI

`.github/workflows/ci.yml` runs on every push, pull request and manual dispatch.

- The workflow token is `contents: read` only. There is no `pull_request_target` and no secrets are used.
- Actions are pinned to full commit SHAs: `actions/checkout` v6.1.0 (SHA-256 repository support, `persist-credentials: false`), `actions/setup-python` v7.1.0 and `actions/upload-artifact` v7.0.2.
- The `backend` job runs every command in the table above and uploads the exported locks and runtime SBOM as the `backend-sbom` artifact.
- The `frontend` job installs the hash-verified Node.js tarball, runs `npm ci`, `npm audit signatures`, `npm audit`, lint, typecheck, tests and build, and uploads the bundle inventory and notices as `frontend-notices`.
- The `secret-scan` job downloads gitleaks 8.30.1, verifies its SHA-256 and scans the full history.
- Dependabot (`.github/dependabot.yml`) proposes grouped weekly updates for the uv project, the npm project and the pinned actions once the file is on the default branch. Updates are never auto-merged.

### Not covered yet

| Control | Applies from |
|---|---|
| Image vulnerability scan and image SBOM | WP-002, when the first image is built |
| PostgreSQL service tests and migrations | WP-002 |
| Release signing and signature verification | WP-010 or first public distribution (DEC-050) |
| Real-browser frontend tests | Local evidence only (`docs/architecture/wp-003-evidence/`); a CI job is a PO decision (ADR-004) |
| Dependency licence policy check | Automated for the bundled frontend packages (`npm run build`). Not automated for Python. The runtime set (Django, asgiref, sqlparse, tzdata on Windows) is BSD-3-Clause or Apache-2.0 per package metadata at WP-001 |

## Discovery probe runner

`docs/architecture/wp-001-evidence/replay.sh` is disposable discovery tooling, not product tooling. Since F-006 and F-008 it requires `AEGIS_PROBE_DISPOSABLE=1`, a unique Compose project per run and new scratch and log directories outside the checkout. It refuses to start when any prerequisite or Docker inventory check fails. Each run generates its own non-reusable Compose project name, and the name cannot be chosen. Teardown (`down -v`) is scoped to that project only. The boundary is a disposable Docker host: the runner does not protect resources outside its own project from other users of the daemon. See its [README](architecture/wp-001-evidence/README.md).
