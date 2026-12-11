# Runtime foundation (WP-001)

Scope follows ADR-0001: PostgreSQL, a one-shot migration entry point and the API on host loopback. WP-001 (runtime) is merged and awaits PO acceptance; WP-003 (identity and tenants) is Ready for Review. No broker, cache or proxy exists; the report worker (WP-008) is optional and off by default.

## Quick start (Linux, Docker Engine + Compose v2)

```bash
scripts/generate-dev-secrets.sh     # random local DB passwords in ./secrets (git-ignored)
docker compose up -d --build --wait
curl -s http://127.0.0.1:8000/health/ready   # {"status":"ready"}
docker compose down                 # keep data;  add --volumes to delete it
```

Run the full foundation check (clean volume, migrations, port inventory, DB outage and recovery):

```bash
scripts/compose-smoke.sh            # tears its own stack down; KEEP_STACK=1 keeps it
```

Behind a TLS-intercepting proxy, pass its CA to the image build: `AEGIS_BUILD_CA_FILE=/path/ca.crt scripts/compose-smoke.sh` (or `docker build --secret id=build_ca,src=/path/ca.crt -t aegis-backend:local backend`). The CA is mounted only during the build and is not stored in the image.

## Services

| Service | Image | Networks | Host port | Identity |
| --- | --- | --- | --- | --- |
| `postgres` | `postgres:18-trixie` (digest pinned) | `data` (internal) | none | superuser used only by first-run initdb |
| `migrate` | `aegis-backend:local` | `data` | none | `aegis_migrator`, runs `alembic upgrade head` once and exits |
| `api` | `aegis-backend:local` | `data`, `edge` | `127.0.0.1:8000` | `aegis_runtime`, uid 10001 |
| `worker` (profile `reports`, off by default) | `aegis-backend:local` | `data` | none | `aegis_worker`, uid 10001; leased report worker, needs `AEGIS_REPORT_INTAKE_ENABLED=true` ([REPORTS.md](../api/REPORTS.md#worker-wp-008-03)). Health: heartbeat file `/tmp/aegis-worker.heartbeat`, checked by `python -m app.reports.worker --health` (stale after lease + 90 s, no database access), not the API's HTTP probe (WP-008-11); verified by `scripts/tests/worker-health.sh`, which reserves a fresh Compose project and runs in CI through `scripts/tests/compose-project-safety.sh` |

- `data` is `internal: true`: PostgreSQL has no route to or from outside Docker. Only `api` is on `edge`, which exists to publish its port.
- `api` and `migrate` run as non-root uid 10001 with a read-only root filesystem, all capabilities dropped and `no-new-privileges`. No container is privileged or mounts the Docker socket.
- CPU and memory limits are set per service (`deploy.resources.limits`).
- Startup order (`postgres` healthy → `migrate` completed → `api`) is a convenience only. The API starts and stays live without a database and reports the outage through readiness. It reconnects without a restart.

## Database roles

Created once by [`deploy/postgres/initdb/provision-roles.psql`](../../deploy/postgres/initdb/provision-roles.psql) on an empty volume; the same script provisions test databases and can be run by an operator against an external PostgreSQL.

**Report worker role separation (WP-008-10, PO-033).** One read-only catalog check ([`app/reports/role_guard.py`](../../backend/app/reports/role_guard.py)) guards manually provisioned databases wherever they are met. Requirements: the report worker role (`AEGIS_DB_WORKER_ROLE`) exists and can log in; it has none of SUPERUSER, BYPASSRLS, CREATEROLE, CREATEDB and REPLICATION; it is not the runtime role, the migrator, the schema owner or the owner of a worker function; and it shares no membership, direct or through intermediate roles, with any of them in either direction. The runtime role (`AEGIS_DB_RUNTIME_ROLE`) must exist, must not itself be the migrator, schema owner or a function owner, must not be a member of any of them, and must not be able to execute `report_job_claim`, `report_expiry_lock` or `report_pending_overdue` by any route: a direct grant, a grant to `PUBLIC` or a grant held by any role it can `SET ROLE` to (NOINHERIT does not stop that).

- *Where it runs.* Migration `0008` checks before it grants anything (fresh databases and upgrades from `0007`). Migration `0009` repeats the check for databases that reached `0008` before the check existed; it changes no object or privilege. On an already migrated database (`0009`, worker start-up, preflight) the schema and all three worker functions must exist; a missing one is refused as incomplete catalog state, not skipped. Restore the function (for example rename it back, or restore from backup) and rerun. The worker checks at every start and exits 2 on any problem. Before a rollout or after changing roles by hand, run the preflight with any role's credentials, for example `docker compose --profile reports run --rm --no-deps worker python -m app.reports.role_guard`. It exits 0 when the roles are sound and 1 with every problem listed, and changes nothing.
- *Remediation.* A refused upgrade leaves the database at its previous revision (`0007` or `0008`) with all privileges as they were. Correct the roles as the message says, for example `REVOKE "aegis_worker" FROM "aegis_runtime"`, `ALTER ROLE aegis_worker NOCREATEDB` or `REVOKE EXECUTE ON FUNCTION aegis.report_job_claim(text, int) FROM PUBLIC`. Then rerun the preflight and `alembic upgrade head` (the `migrate` service). If the worker and runtime roles were one role, provision a separate worker role with `scripts/provision-worker-role.sh` and set `AEGIS_DB_WORKER_ROLE` and the worker's credentials.
- *Rollback.* `alembic downgrade 0008` removes only the `0009` revision marker and changes no privilege. Report processing keeps working at `0008`; only the forward check is lost, while the worker's start-up check stays in the image.

| Role | Attributes | Privileges |
| --- | --- | --- |
| `aegis_migrator` | LOGIN; no SUPERUSER/CREATEDB/CREATEROLE/BYPASSRLS | CONNECT + CREATE on database `aegis`; owns schema `aegis` and every object in it |
| `aegis_runtime` | LOGIN, NOINHERIT; no SUPERUSER/CREATEDB/CREATEROLE/BYPASSRLS | CONNECT; USAGE on schema `aegis`; SELECT/INSERT/UPDATE/DELETE on tables the migrator creates (default privileges); SELECT only on `aegis.alembic_version` |
| `aegis_worker` (WP-008-08) | LOGIN, NOINHERIT; no SUPERUSER/CREATEDB/CREATEROLE/BYPASSRLS | CONNECT; USAGE on schema `aegis`; only what report processing needs (migration 0008): SELECT/UPDATE on report intakes and jobs, SELECT/DELETE on pending payloads, SELECT/INSERT on aggregate reports and records, SELECT on domains, INSERT on audit events; and, as the only role, EXECUTE on the cross-tenant worker functions `report_job_claim`, `report_expiry_lock`, `report_pending_overdue`. Tenant row-level security applies to it like to the runtime role |

The runtime role never owns tables, so row-level security policies added under ADR-0002 will apply to it. Migration `0001` refuses to run if the runtime role has SUPERUSER, BYPASSRLS, CREATEROLE or CREATEDB. `PUBLIC` has no privileges on the database or the `public` schema.

## Migrations

- Entry point: `alembic upgrade head` in the backend image (`migrate` service). Connection settings come from `AEGIS_DB_*`; nothing is stored in `alembic.ini`.
- Concurrent runs are serialized with a PostgreSQL advisory lock; a repeat run is a no-op.
- Offline SQL generation is disabled.
- Revision history lives in `aegis.alembic_version`. The API's readiness compares it with the single head shipped in the image; a mismatch is reported as not ready.
- Upgrades: `docker compose build && docker compose up -d` re-runs `migrate` before replacing `api`. Back up before upgrading ([BACKUP_RESTORE.md](BACKUP_RESTORE.md)).
- **Upgrading a volume created before WP-008-08 to revision 0008:** run `AEGIS_COMPOSE_PROJECT=<project> scripts/provision-worker-role.sh` once first. It creates `./secrets/aegis_db_worker_password` if missing, recreates the `postgres` container if it lacks that secret (the volume is kept) and adds the `aegis_worker` role. Migration 0008 refuses to run without the role. The script is safe to repeat.

## Health endpoints

| Endpoint | Meaning | Codes |
| --- | --- | --- |
| `GET /health/live` | Process is serving requests. No dependency checks. Used by the container `HEALTHCHECK`. | 200 |
| `GET /health/ready` | Database reachable as the runtime role **and** applied schema revision equals the image's expected revision. | 200 `{"status":"ready"}` / 503 `{"status":"not_ready"}` |

Bodies are deliberately generic. The reason (`database_unavailable`, `schema_revision_mismatch`) is in the API log as a `readiness_failed` event.

## Configuration

All settings are `AEGIS_*` environment variables ([`app/core/config.py`](../../backend/app/core/config.py)). Secrets are read only from files (`*_FILE`), never from plain variables.

| Variable | Default | Notes |
| --- | --- | --- |
| `AEGIS_ENVIRONMENT` | `production` | `development`, `test`, `production` |
| `AEGIS_LOG_LEVEL` | `INFO` | DEBUG adds tracebacks to error logs |
| `AEGIS_DB_HOST` / `_PORT` / `_NAME` | `postgres` / `5432` / `aegis` | |
| `AEGIS_DB_USER` | `aegis_runtime` | `aegis_migrator` for the migrate process |
| `AEGIS_DB_PASSWORD_FILE` | unset | path to a Docker secret |
| `AEGIS_DB_SSLMODE` | `prefer` (Compose sets `disable` on the internal network) | use `verify-full` for an external server |
| `AEGIS_DB_CONNECT_TIMEOUT_SECONDS` | `3` | |
| `AEGIS_DB_STATEMENT_TIMEOUT_MS` | `5000` | per-connection `statement_timeout` |
| `AEGIS_DB_POOL_SIZE` / `_MAX_OVERFLOW` | `5` / `5` | |
| `AEGIS_DB_SCHEMA` | `aegis` | validated identifier |
| `AEGIS_DB_RUNTIME_ROLE` | `aegis_runtime` | used by migrations for grants |
| `AEGIS_READINESS_TIMEOUT_MS` | `2000` | |
| `AEGIS_PUBLIC_ORIGIN` | `http://127.0.0.1:8000` | exact origin browsers use; unsafe requests must send it as `Origin` |
| `AEGIS_SESSION_IDLE_SECONDS` / `_ABSOLUTE_SECONDS` | `1800` / `43200` | |
| `AEGIS_SESSION_COOKIE_SECURE` | `true` | `false` only outside production, for plain-HTTP dev hosts other than loopback |
| `AEGIS_PASSWORD_HASH_TIME_COST` / `_MEMORY_KIB` / `_PARALLELISM` | `3` / `65536` / `4` | Argon2id; production refuses less than t=2, m=19 MiB |
| `AEGIS_PASSWORD_HASH_MAX_CONCURRENCY` | `2` | Argon2 hashes running at once; others wait. Keep this times `_MEMORY_KIB` well below the API memory limit (512 MiB in Compose) |
| `AEGIS_LOGIN_LOCK_THRESHOLD` / `_BASE_SECONDS` / `_MAX_SECONDS` | `5` / `30` / `900` | per login and source address |
| `AEGIS_LOGIN_FAILURE_WINDOW_SECONDS` | `900` | failures older than this stop counting once no lock is active |
| `AEGIS_DNS_RESOLVER` | `none` | `none`: domain verification answers 503 `dns_unavailable`; `servers`: TXT queries only to `AEGIS_DNS_RESOLVER_ADDRESSES` (comma-separated IPs, port `AEGIS_DNS_RESOLVER_PORT`, default 53); `fake`: answers from `AEGIS_DNS_FAKE_RECORDS_FILE` (refused in production). See [domains](../api/DOMAINS.md) |
| `AEGIS_DOMAIN_CHALLENGE_TTL_SECONDS` / `AEGIS_DNS_DEADLINE_SECONDS` / `AEGIS_DNS_MAX_ATTEMPTS` | `86400` / `5` / `2` | challenge expiry and lookup bounds |
| `AEGIS_DNS_VERIFY_PER_DOMAIN_PER_MINUTE` / `_PER_TENANT_PER_MINUTE` | `10` / `60` | 429 `rate_limited` with `Retry-After` beyond these |
| `AEGIS_ENABLE_API_DOCS` | `false` | Swagger UI at `/api/v1/docs` loads third-party browser assets |
| `AEGIS_API_BIND_ADDRESS` / `AEGIS_API_PORT` | `127.0.0.1` / `8000` | Compose only. A non-loopback bind is network exposure and needs the DR-003 decision. |

## API conventions in place

- OpenAPI 3.1 at `GET /api/v1/openapi.json`; committed copy in [`backend/openapi.json`](../../backend/openapi.json). CI fails when it drifts from code.
- Error envelope on every error: `{"error": {"code", "message", "request_id"}}` with the status codes in [interfaces](../architecture/INTERFACES.md). Validation errors list field locations, never submitted values.
- `X-Request-ID`: a caller value matching `[A-Za-z0-9._:-]{8,64}` is propagated, anything else is replaced with a UUID. It is returned on every response and included in every log line for that request.

## Identity and tenants (WP-003)

Design: [identity and tenancy](../architecture/IDENTITY_AND_TENANCY.md). Provision with the operator CLI in the API image. Passwords are read from stdin (or prompted on a terminal), never from arguments:

```bash
docker compose run --rm api python -m app.cli bootstrap --login admin              # once; exit 3 if already done
docker compose run --rm api python -m app.cli create-account --as admin --login alice
docker compose run --rm api python -m app.cli create-tenant --as admin --name "Example" --admin alice
docker compose run --rm api python -m app.cli add-member --as admin --tenant <tenant-id> --login bob --role viewer
docker compose run --rm api python -m app.cli set-password    --as admin --login alice   # revokes alice's sessions
docker compose run --rm api python -m app.cli disable-account --as admin --login alice   # revokes alice's sessions
```

An instance administrator has no access to tenant data unless they also hold a membership. Only instance administrators add accounts to tenants (`add-member`), so the API never reveals whether a login exists. Tenant admins list members, change roles and remove members through `/api/v1/tenants/{tenant_id}/memberships`. Every tenant keeps at least one active tenant admin and the instance at least one active instance administrator: the last active tenant admin cannot be removed or demoted (409 `last_admin`), and `disable-account` refuses (exit code 1) to disable the last active admin of a tenant or of the instance. Disabled admins do not count.

Browser clients: `POST /api/v1/session` with the `Origin` header, then send `X-CSRF-Token` (from the session response) and `Origin` on every POST/PATCH/DELETE.

## Logs

One JSON object per line on stdout: `timestamp` (UTC), `level`, `component`, `event`, `request_id`, plus event fields. Request logs record the route template, not the raw path. Fields whose names contain password, secret, token, authorization, cookie or key are redacted, and exception messages are not logged below DEBUG (they can contain connection strings). `docker compose logs api | jq .` reads them.

## Failure diagnosis

| Symptom | Check |
| --- | --- |
| `docker compose up` fails: secret file not found | Run `scripts/generate-dev-secrets.sh`. |
| `migrate` exits non-zero | `docker compose logs migrate`. `runtime role ... does not exist`: the volume was initialized without the AEGIS init script; recreate the volume or run `provision-roles.psql` as a superuser. `refusing to grant`: the runtime role was given elevated attributes. `report worker role ... is also the ... role`, `... must not share privileges through membership` or `refusing to grant it report privileges`: the worker role is shared or privileged; see the manually provisioned databases note under database roles. |
| Readiness 503, log `database_unavailable` | `docker compose ps postgres`; password files changed after the volume was initialized (initdb runs only on an empty volume, so role passwords do not follow later secret changes). |
| Readiness 503, log `schema_revision_mismatch` | Run `docker compose run --rm migrate`. The image is newer or older than the database schema. |
| Port 8000 already in use | Set `AEGIS_API_PORT`. |
| Sign-in or a change answers 403 `csrf_failed` | Log `origin_rejected` shows `configured_origin` and `observed_origin`. They must match exactly: `http://localhost:8000` is not `http://127.0.0.1:8000`. Open the UI at `AEGIS_PUBLIC_ORIGIN`, or set it to the origin the browser uses. |
| Sign-in succeeds, the next request answers 401 | Log `session_rejected` with `session_presented: false` means the browser did not send the session cookie (it is `Secure` and `__Host-` prefixed; check the browser's cookie storage for the origin). `true` means the session expired, was revoked or the account lost access. |

## CI

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), read-only token, actions pinned by commit SHA, no secrets:

- `backend`: `uv sync --locked`, ruff lint and format check, mypy (strict), pytest including real-PostgreSQL tests against `postgres:18` (`AEGIS_TEST_REQUIRE_PG=1` turns a missing database into a failure instead of a skip).
- `frontend`: Node from `frontend/.node-version` (npm pinned by `engines`, enforced by `engine-strict`), `npm ci --ignore-scripts`, `npm run check` (lint, transport tests, type check, production build), then Playwright browser tests against the built preview. Commands from Developer 2's WP-002 handoff ([frontend/README.md](../../frontend/README.md)).
- `compose-smoke`: `scripts/compose-smoke.sh` on a clean runner, including the UI served from the image.

## User interface

The API image carries the built UI: a `node:24.23.0` build stage (pinned by digest) runs `npm ci --ignore-scripts` and `npm run build` on the named build context `frontend` (`additional_contexts` in `compose.yaml`; `--build-context frontend=frontend` for plain `docker build`). The runtime image holds only the static files in `/opt/aegis/frontend`; there is no Node process. With `AEGIS_FRONTEND_DIST_DIR` set (the image does), the API serves them at the origin root:

- `/api/…` and `/health/…` always win; unknown paths there keep the JSON 404 envelope.
- `/assets/*` (fingerprinted by Vite) is sent with `Cache-Control: public, max-age=31536000, immutable`; `index.html` and other files with `no-cache`.
- Paths without a file extension return `index.html` (client-side routes); missing files return 404.
- UI responses carry a strict same-origin `Content-Security-Policy` (`frame-ancestors 'none'`), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.

Unset `AEGIS_FRONTEND_DIST_DIR` to run the API without the UI (for example in backend tests).

## Pinned inventory (2026-12-08)

| Component | Version | License |
| --- | --- | --- |
| Base image | `python:3.13-slim-trixie@sha256:168d3a5d…e82a7` (Debian 13) | PSF / Debian packages |
| UI build image | `node:24.23.0-trixie-slim@sha256:83079001…92143` (build stage only, not in the runtime image) | MIT / Debian packages |
| PostgreSQL | `postgres:18-trixie@sha256:64c8b0d3…a9328` (18.7) | PostgreSQL |
| uv (build only) | 0.11.32 | MIT / Apache-2.0 |
| fastapi 0.165.2, starlette 1.10.0, pydantic 2.14.4, pydantic-settings 2.16.4, sqlalchemy 2.1.10, alembic 1.20.1, uvicorn 0.56.0 | locked in `backend/uv.lock` | MIT / BSD-3-Clause |
| argon2-cffi 25.1.0, argon2-cffi-bindings 26.2.0, cffi 2.1.1, pycparser 3.12 (WP-003, decision D1) | locked | MIT / MIT / MIT-0 / BSD-3-Clause |
| psycopg / psycopg-binary 3.3.9 | wheel bundles libpq and OpenSSL | LGPL-3.0-only (libpq: PostgreSQL, OpenSSL: Apache-2.0) |
| idna 3.21 (WP-004 domain normalization; was already locked transitively, now a direct dependency) | locked | BSD-3-Clause |
| dnspython 2.9.2 (WP-004 TXT lookups, owner decision 2026-12-08; no runtime dependencies) | locked | ISC |
| Transitive: anyio, h11, click, mako, markupsafe, annotated-types, annotated-doc, typing-extensions, typing-inspection, python-dotenv, opentelemetry-api | locked | MIT / BSD-3-Clause / PSF-2.0 / Apache-2.0 |

Python 3.13 was chosen over 3.14 because it is the version the backend is tested on here and is supported upstream until 2029. All licenses above are compatible with distribution under AGPL-3.0; a machine-generated SBOM and image notices remain open under R-06 before any image is distributed.

## Known limitations

- Tested on Linux only (Docker Engine 29.9, Compose 5.7). Docker Desktop on Windows is not the reference platform.
- PostgreSQL traffic inside the internal network is unencrypted.
- Role passwords are set at volume initialization; rotate them with the procedure in [BACKUP_RESTORE.md](BACKUP_RESTORE.md#rotate-a-database-role-password).
- Lost last instance administrator: `recover-admin` with the migrator credentials, see [BACKUP_RESTORE.md](BACKUP_RESTORE.md#lost-administrator-recover-admin).
- Argon2 hashes are not upgraded on login when parameters are raised (rehash-on-login needs one more definer function).
- Backups are logical (`pg_dump`) and encrypted; no point-in-time recovery. See [BACKUP_RESTORE.md](BACKUP_RESTORE.md). No metrics endpoint yet.
- The Python base image is pinned by digest and must be refreshed deliberately for security updates; no automated update or vulnerability scan exists yet.
