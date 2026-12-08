"""Structured JSON logging on the standard library.

Each record is one JSON object per line on stdout with timestamp (UTC, RFC 3339),
level, logger (component), event, and the current request correlation id when one is
bound. Callers pass structured fields with ``extra={"fields": {...}}``. Fields whose
names suggest secrets are redacted defensively.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.request_context import current_request_id

_REDACT_MARKERS = ("password", "secret", "token", "authorization", "cookie", "key")
REDACTED = "[REDACTED]"


def _redact(fields: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for name, value in fields.items():
        if any(marker in name.lower() for marker in _REDACT_MARKERS):
            clean[name] = REDACTED
        else:
            clean[name] = value
    return clean


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "component": record.name,
            "event": record.getMessage(),
        }
        request_id = current_request_id()
        if request_id is not None:
            payload["request_id"] = request_id
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update(_redact(fields))
        if record.exc_info and record.exc_info[0] is not None:
            # Exception type only: messages and tracebacks can carry connection strings
            # or input fragments. Full tracebacks are available at DEBUG level.
            payload["error_type"] = record.exc_info[0].__name__
            if record.levelno <= logging.DEBUG or logging.getLogger().level <= logging.DEBUG:
                payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # Route server logs through the same formatter; request logs come from our middleware.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
