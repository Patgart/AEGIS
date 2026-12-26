"""Reuses the PostgreSQL fixtures of the store suite (conn: superuser, app: authz_app role)."""

from authz_tests.conftest import app, conn, dsn, mig  # noqa: F401
