# AEGIS backend

FastAPI application, Alembic migrations and tests. Operator documentation: [docs/operations/RUNTIME.md](../docs/operations/RUNTIME.md).

```bash
uv sync --locked                    # Python 3.13, dev tools included
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                       # PostgreSQL tests skip without a server

# PostgreSQL tests: a superuser URL to a disposable server
AEGIS_TEST_PG_ADMIN_URL=postgresql://postgres:pw@127.0.0.1:5432/postgres uv run pytest

# After changing routes or schemas, refresh the published contract
uv run python -m app.openapi_export > openapi.json
```

Layout: `app/core` (configuration, logging, database), `app/api` (routes, error envelope, middleware), `migrations` (Alembic), `tests/unit`, `tests/integration` (real PostgreSQL).
