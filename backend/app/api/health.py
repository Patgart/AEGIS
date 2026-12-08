"""Liveness and readiness endpoints.

- ``GET /health/live``: the process is serving requests. No dependency checks.
- ``GET /health/ready``: the database is reachable with the runtime role and the
  applied schema revision equals the revision this build expects.

Both return a generic status only. Failure detail goes to the structured log, not to
the caller, so unauthenticated callers learn nothing about the infrastructure.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.database import current_schema_revision, expected_schema_revision

logger = logging.getLogger("aegis.health")
router = APIRouter(prefix="/health", tags=["health"])


class HealthStatus(BaseModel):
    status: Literal["ok", "ready", "not_ready"]


@router.get("/live", response_model=HealthStatus)
def live() -> HealthStatus:
    return HealthStatus(status="ok")


@router.get(
    "/ready",
    response_model=HealthStatus,
    responses={503: {"model": HealthStatus, "description": "A dependency is unavailable"}},
)
def ready(request: Request, response: Response) -> HealthStatus:
    settings: Settings = request.app.state.settings
    expected = expected_schema_revision()
    try:
        applied = current_schema_revision(
            request.app.state.engine, settings.db_schema, settings.readiness_timeout_ms
        )
    except SQLAlchemyError as exc:
        logger.warning(
            "readiness_failed",
            extra={"fields": {"reason": "database_unavailable", "error_type": type(exc).__name__}},
        )
        response.status_code = 503
        return HealthStatus(status="not_ready")
    if applied != expected:
        logger.warning(
            "readiness_failed",
            extra={
                "fields": {
                    "reason": "schema_revision_mismatch",
                    "applied_revision": applied,
                    "expected_revision": expected,
                }
            },
        )
        response.status_code = 503
        return HealthStatus(status="not_ready")
    return HealthStatus(status="ready")
