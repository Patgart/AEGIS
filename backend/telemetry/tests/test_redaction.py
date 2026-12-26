# SPDX-License-Identifier: AGPL-3.0-only
"""T-1: seeded canaries never reach logs, the diagnostic bundle or metrics text."""

import json
import logging
from datetime import UTC, datetime

from canaries_fixture import (
    CANARY_BODY,
    CANARY_HEADER,
    CANARY_HOST,
    CANARY_PASSWORD,
    CANARY_QUERY,
    CANARY_SECRET_KEY,
    CANARY_TOKEN,
)

from telemetry.diagnostics import ALLOWED_SETTINGS, RequestSample, build_bundle
from telemetry.redact import REDACTED, RedactingFilter, Redactor


def test_registered_secret_values_are_removed_anywhere_in_text() -> None:
    redact = Redactor([CANARY_PASSWORD, CANARY_SECRET_KEY])
    out = redact(f"connect failed for {CANARY_PASSWORD} with key {CANARY_SECRET_KEY}")
    assert CANARY_PASSWORD not in out and CANARY_SECRET_KEY not in out
    assert out.count(REDACTED) == 2


def test_credential_shapes_are_removed_without_registration() -> None:
    redact = Redactor()
    assert redact("postgresql://aegis:hunter2@db:5432/aegis") == (
        f"postgresql://{REDACTED}@db:5432/aegis"
    )
    assert "hunter2" not in redact("dsn=postgres://u:pw@h/x")
    assert redact("password=abc123 user=ok") == f"password={REDACTED} user=ok"
    assert redact("Authorization: Bearer abc.def-ghi") == f"Authorization: Bearer {REDACTED}"
    assert redact("Cookie: session=xyz") == f"Cookie: {REDACTED}"


def test_logging_filter_rewrites_message_and_drops_args() -> None:
    logger = logging.getLogger("telemetry.test")
    logger.setLevel(logging.INFO)
    lines: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    capture = Capture()
    capture.addFilter(RedactingFilter(Redactor([CANARY_PASSWORD])))
    logger.addHandler(capture)
    try:
        logger.info("db %s password=%s", CANARY_PASSWORD, CANARY_TOKEN)
    finally:
        logger.removeHandler(capture)
    assert lines and all(CANARY_PASSWORD not in line for line in lines)
    assert all(CANARY_TOKEN not in line for line in lines)


def test_diagnostic_bundle_contains_no_canary_from_any_input(canaries: tuple[str, ...]) -> None:
    # Every canary is planted in a place an operator could reasonably expect it to appear.
    settings = {
        "product_version": "0.1.0",
        "migration_state": "current",
        "worker_mode": "off",
        "DATABASE_PASSWORD": CANARY_PASSWORD,  # not allowlisted: must be dropped
        "SECRET_KEY": CANARY_SECRET_KEY,  # not allowlisted: must be dropped
        "product_host": CANARY_HOST,  # not allowlisted: must be dropped
    }
    assert set(settings) - ALLOWED_SETTINGS  # the non-allowlisted keys exist and are dropped
    requests = [
        RequestSample("POST", "/api/v1/session", 401, 12),
        RequestSample("GET", "/api/v1/assets/{id}", 200, 4),
    ]
    log_lines = [
        f"request failed: body={CANARY_BODY}",
        f"url /x?token={CANARY_QUERY}",
        f"header {CANARY_HEADER} from {CANARY_HOST}",
        f"db password {CANARY_PASSWORD} rejected",
    ]
    bundle = build_bundle(
        settings=settings,
        readiness_reasons=["database_read_only"],
        storage={"database_read_only": True, "volume_free_bytes": 10, "database_size_bytes": None},
        metrics_text="aegis_storage_free_bytes 10\n",
        requests=requests,
        log_lines=log_lines,
        redactor=Redactor(canaries),
        now=datetime(2026, 12, 26, 14, 0, tzinfo=UTC),
    )
    for canary in canaries:
        assert canary not in bundle, canary
    parsed = json.loads(bundle)
    assert parsed["schema"] == "aegis-diagnostics/1"
    assert parsed["settings"] == {
        "migration_state": "current",
        "product_version": "0.1.0",
        "worker_mode": "off",
    }
    assert parsed["requests"]["by_route_status"] == {
        "GET /api/v1/assets/{id} 2xx": 1,
        "POST /api/v1/session 4xx": 1,
    }
    assert parsed["readiness_reasons"] == ["database_read_only"]


def test_bundle_is_clean_even_without_registered_secrets_when_fields_are_allowlisted() -> None:
    # Allowlisting, not redaction alone, keeps unknown settings out of the bundle.
    bundle = build_bundle(
        settings={"SECRET_KEY": CANARY_SECRET_KEY},
        readiness_reasons=[],
        storage={},
        metrics_text="",
        requests=[],
        log_lines=[],
        redactor=Redactor(),
    )
    assert CANARY_SECRET_KEY not in bundle
