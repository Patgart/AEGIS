"""ASGI application factory for the AEGIS API process."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.api.errors import ErrorResponse, register_error_handlers
from app.api.middleware import RequestContextMiddleware
from app.api.v1 import analytics, domains, memberships, reports, session
from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, expected_schema_revision
from app.core.logging import configure_logging
from app.identity.credentials import password_service
from app.web import mount_frontend

API_V1_PREFIX = "/api/v1"
logger = logging.getLogger("aegis.app")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # The engine connects lazily: the API starts and stays live while PostgreSQL is
        # unavailable, and readiness reports the outage.
        app.state.engine = create_db_engine(settings)
        # Build the password service (and its dummy hash) once, before requests
        # arrive, so the bound on concurrent Argon2 work holds from the first request.
        password_service(settings)
        # Bounds report bodies buffered at once (docs/api/REPORTS.md). Created here so
        # it belongs to the serving event loop.
        app.state.report_upload_slots = asyncio.Semaphore(settings.report_upload_max_concurrency)
        logger.info(
            "startup",
            extra={
                "fields": {
                    "environment": settings.environment,
                    "expected_revision": expected_schema_revision(),
                }
            },
        )
        try:
            yield
        finally:
            app.state.engine.dispose()
            logger.info("shutdown")

    app = FastAPI(
        title="AEGIS API",
        version="0.1.0",
        openapi_url=f"{API_V1_PREFIX}/openapi.json",
        docs_url=f"{API_V1_PREFIX}/docs" if settings.enable_api_docs else None,
        redoc_url=None,
        lifespan=lifespan,
        # Every non-2xx response not documented otherwise uses the error envelope.
        responses={"default": {"model": ErrorResponse, "description": "Error envelope"}},
    )
    app.state.settings = settings
    register_error_handlers(app)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(session.router, prefix=API_V1_PREFIX)
    app.include_router(memberships.router, prefix=API_V1_PREFIX)
    app.include_router(domains.router, prefix=API_V1_PREFIX)
    if settings.report_intake_enabled:
        # Synthetic verification only (ADR-0003, DR-002): the routes do not exist in a
        # default deployment, and production refuses the setting.
        app.include_router(reports.router, prefix=API_V1_PREFIX)
        app.include_router(analytics.router, prefix=API_V1_PREFIX)
    if settings.frontend_dist_dir is not None:
        # Last: the catch-all UI routes must never shadow API or health routes.
        mount_frontend(app, settings.frontend_dist_dir)
    return app
