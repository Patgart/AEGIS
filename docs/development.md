<!-- SPDX-License-Identifier: AGPL-3.0-only -->
# Development

Status: WP-001 bootstrap (COORD-20261214-PO-004). These are the canonical commands approved as DEC-027 D-11. Only the backend scaffold exists so far. The frontend (`frontend/`) and deployment (`deploy/`) directories arrive with WP-003 and WP-002.

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | uv project: `pyproject.toml`, hashed `uv.lock`, `src/aegis/` (Django project), `tests/`, `manage.py` |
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

Update dependencies with `uv lock --upgrade-package <name>` and commit `pyproject.toml` and `uv.lock` together. New runtime dependencies need a licence and maintenance check in the PR description, and major or mandatory ones need a PO decision (AGENTS.md section 6).

## CI

`.github/workflows/ci.yml` runs on every push, pull request and manual dispatch.

- The workflow token is `contents: read` only. There is no `pull_request_target` and no secrets are used.
- Actions are pinned to full commit SHAs: `actions/checkout` v6.1.0 (SHA-256 repository support, `persist-credentials: false`), `actions/setup-python` v7.1.0 and `actions/upload-artifact` v7.0.2.
- The `backend` job runs every command in the table above and uploads the exported locks and runtime SBOM as the `backend-sbom` artifact.
- The `secret-scan` job downloads gitleaks 8.30.1, verifies its SHA-256 and scans the full history.
- Dependabot (`.github/dependabot.yml`) proposes grouped weekly updates for the uv project and the pinned actions once the file is on the default branch. Updates are never auto-merged.

### Not covered yet

| Control | Applies from |
|---|---|
| Frontend `npm ci`, lint, typecheck, tests, build and `npm audit` | WP-003, when the frontend is added |
| Image vulnerability scan and image SBOM | WP-002, when the first image is built |
| PostgreSQL service tests and migrations | WP-002 |
| Release signing and signature verification | WP-010 or first public distribution (DEC-050) |
| Dependency licence policy check | Not automated yet. The runtime set (Django, asgiref, sqlparse, tzdata on Windows) is BSD-3-Clause or Apache-2.0 per package metadata at WP-001 |

## Discovery probe runner

`docs/architecture/wp-001-evidence/replay.sh` is disposable discovery tooling, not product tooling. Since F-006 and F-008 it requires `AEGIS_PROBE_DISPOSABLE=1`, a unique Compose project per run and new scratch and log directories outside the checkout. It refuses to start when any prerequisite or Docker inventory check fails. Each run generates its own non-reusable Compose project name, and the name cannot be chosen. Teardown (`down -v`) is scoped to that project only. The boundary is a disposable Docker host: the runner does not protect resources outside its own project from other users of the daemon. See its [README](architecture/wp-001-evidence/README.md).
