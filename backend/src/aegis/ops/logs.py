# SPDX-License-Identifier: AGPL-3.0-only
"""Bounded structured logs (DEC-033, F-064).

Every log line of the web service is one JSON object built from an allowlist of fields:
``time``, ``severity``, ``logger``, ``event`` and, per event, bounded values such as
``status``, ``duration_ms``, ``request_id`` (server-generated), ``state`` and ``reasons``
(fixed reason classes). Request-controlled data never reaches a log line: no request line,
path, query, header, body, client-supplied identifier or exception text.

- Records that carry an ``aegis_event`` (see :func:`event`) contribute only their allowlisted
  fields.
- Other records of AEGIS's own loggers (``aegis.*``) keep their message: every such template
  in ``src/aegis`` formats bounded codes, counts, class names or the server request ID only.
- Records of every other logger (Django, gunicorn, libraries) keep **no** message, because
  their texts can quote request data (for example Django's ``Invalid HTTP_HOST header`` or
  ``Internal Server Error: <path>``). Only a few gunicorn start-up and shutdown templates whose
  arguments are local process facts are kept, so that operators still see worker boots.
- Exception text and tracebacks are never written; ``error_class`` names the exception type.

This module uses the standard library only: gunicorn's master imports it through
``aegis.ops.gunicorn_conf`` before Django is set up.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

# Allowlisted event fields (checked and bounded in ``_bounded``); anything else is dropped.
FIELDS = frozenset({"status", "duration_ms", "request_id", "state", "previous", "reasons"})
_REQUEST_ID_CHARS = frozenset("0123456789abcdef")
REASON_CLASSES = frozenset(
    {
        "no-database",
        "database-unavailable",
        "installation-missing",
        "update-open",
        "migrations-pending",
        "migrations-mismatch",
        "other",
    }
)
# gunicorn templates whose arguments are the server's own configuration or process facts.
GUNICORN_TEMPLATES = frozenset(
    {
        "Starting gunicorn %s",
        "Listening at: %s (%s)",
        "Using worker: %s",
        "Booting worker with pid: %s",
        "Worker exiting (pid: %s)",
        "Handling signal: %s",
        "Shutting down: %s",
        "Control socket disabled",
    }
)


def event(logger: logging.Logger, level: int, name: str, **fields: Any) -> None:
    """Log one structured event; only allowlisted, well-typed fields survive formatting."""
    logger.log(level, name, extra={"aegis_event": name, "aegis_fields": fields})


def _bounded(name: str, value: object) -> object:
    """The value if it is allowlisted for ``name`` and has a bounded form, else ``None``."""
    if isinstance(value, bool):
        return None
    if name == "status":
        return value if isinstance(value, int) else None
    if name == "duration_ms":
        return round(float(value), 1) if isinstance(value, int | float) else None
    if name == "request_id":
        ok = isinstance(value, str) and len(value) == 32 and set(value) <= _REQUEST_ID_CHARS
        return value if ok else None
    if name in ("state", "previous"):
        return value if value in ("ready", "not-ready", "unknown") else None
    if name == "reasons" and isinstance(value, list):
        return sorted({r for r in value if isinstance(r, str) and r in REASON_CLASSES}) or None
    return None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "severity": record.levelname.lower(),
            "logger": record.name,
        }
        name = getattr(record, "aegis_event", None)
        if isinstance(name, str):
            out["event"] = name
            for key, value in dict(getattr(record, "aegis_fields", {}) or {}).items():
                bounded = _bounded(key, value)
                if bounded is not None:
                    out[key] = bounded
        else:
            out["event"] = "log"
            own = record.name == "aegis" or record.name.startswith("aegis.")
            known = record.name.startswith("gunicorn") and record.msg in GUNICORN_TEMPLATES
            if own or known:
                out["message"] = record.getMessage()
            status = getattr(record, "status_code", None)
            if isinstance(status, int) and not isinstance(status, bool):
                out["status"] = status
        if record.exc_info and record.exc_info[0] is not None:
            out["error_class"] = record.exc_info[0].__name__
        return json.dumps(out, ensure_ascii=True, separators=(",", ":"))


def logging_config(level: str = "INFO") -> dict[str, Any]:
    """The ``logging.config.dictConfig`` shape shared by Django and gunicorn."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": "aegis.ops.logs.JsonFormatter"}},
        "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
        "root": {"handlers": ["console"], "level": level},
        # Django's per-response 4xx warnings duplicate the access event (DEC-033: suppress
        # duplicate access output); server errors stay, with the exception class only.
        "loggers": {"django.request": {"level": "ERROR"}},
    }
