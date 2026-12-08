from __future__ import annotations

import json
import logging

from app.core.logging import REDACTED, JsonFormatter
from app.core.request_context import bind_request_id, reset_request_id


def _record(fields: dict[str, object]) -> logging.LogRecord:
    record = logging.LogRecord("aegis.test", logging.INFO, __file__, 1, "evt", None, None)
    record.fields = fields
    return record


def test_log_line_is_json_with_correlation_and_redaction() -> None:
    token = bind_request_id("corr-1234abcd")
    try:
        line = JsonFormatter().format(
            _record({"db_password": "x", "api_token": "y", "Authorization": "z", "status": 200})
        )
    finally:
        reset_request_id(token)
    payload = json.loads(line)
    assert payload["event"] == "evt"
    assert payload["component"] == "aegis.test"
    assert payload["request_id"] == "corr-1234abcd"
    assert payload["timestamp"].endswith("+00:00")
    assert payload["db_password"] == REDACTED
    assert payload["api_token"] == REDACTED
    assert payload["Authorization"] == REDACTED
    assert payload["status"] == 200


def test_exception_message_is_not_logged_at_info() -> None:
    try:
        raise RuntimeError("postgresql://user:leaked@host/db")
    except RuntimeError:
        import sys

        record = logging.LogRecord(
            "aegis.test", logging.ERROR, __file__, 1, "boom", None, sys.exc_info()
        )
    logging.getLogger().setLevel(logging.INFO)
    line = JsonFormatter().format(record)
    assert "leaked" not in line
    assert json.loads(line)["error_type"] == "RuntimeError"
