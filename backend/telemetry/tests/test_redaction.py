# SPDX-License-Identifier: AGPL-3.0-only
"""T-1: seeded canaries never reach logs, the diagnostic bundle or metrics text."""

import json
import logging
from datetime import UTC, datetime

import pytest

from telemetry.diagnostics import ALLOWED_SETTINGS, RequestSample, build_bundle
from telemetry.redact import REDACTED, RedactingFilter, Redactor
from telemetry.tests.canaries import (
    CANARY_BODY,
    CANARY_HEADER,
    CANARY_HOST,
    CANARY_PASSWORD,
    CANARY_QUERY,
    CANARY_SECRET_KEY,
    CANARY_TOKEN,
)

# PEM markers are assembled at runtime so that no literal header is in the source (secret scan).
PEM_OPEN = "-----" + "BEGIN "
PEM_OPEN_END = "-----" + "END "
PEM_CLOSE = "-----"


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
    assert redact("Authorization: Bearer abc.def-ghi") == f"Authorization: {REDACTED}"
    assert redact("Cookie: session=xyz; csrftoken=abc") == f"Cookie: {REDACTED}"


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
        known_routes=frozenset({"/api/v1/session", "/api/v1/assets/{id}"}),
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
        known_routes=frozenset(),
    )
    assert CANARY_SECRET_KEY not in bundle


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ('{"password": "hunter-json"}', "hunter-json"),
        ("{'api_key': 'key-single-quoted'}", "key-single-quoted"),
        ("db_password=dbpass-kv", "dbpass-kv"),
        ("AEGIS_SECRET_KEY=setting-kv-value", "setting-kv-value"),
        ("csrftoken=csrf-cookie-value", "csrf-cookie-value"),
        ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
        ("Cookie: a=one; b=two-cookie", "two-cookie"),
        (
            f"{PEM_OPEN}PRIVATE KEY{PEM_CLOSE}\nMIIEvQIBADANBgkqhkiG9w0B\n"
            f"{PEM_OPEN_END}PRIVATE KEY{PEM_CLOSE}",
            "MIIEvQIBADANBgkqhkiG9w0B",
        ),
    ],
)
def test_quoted_header_and_key_shapes_are_redacted(text: str, leaked: str) -> None:
    out = Redactor()(text)
    assert leaked not in out
    assert REDACTED in out or "private key" in out


def test_exception_text_and_extra_fields_are_redacted() -> None:
    lines: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))
            lines.append(repr(record.__dict__.get("dsn_hint")))

    logger = logging.getLogger("telemetry.test.exc")
    logger.setLevel(logging.INFO)
    capture = Capture()
    capture.addFilter(RedactingFilter(Redactor([CANARY_PASSWORD])))
    logger.addHandler(capture)
    try:
        raise RuntimeError(f"connect failed password={CANARY_PASSWORD}")
    except RuntimeError:
        logger.exception("query failed", extra={"dsn_hint": f"postgres://u:{CANARY_PASSWORD}@h/x"})
    finally:
        logger.removeHandler(capture)
    joined = "\n".join(lines)
    assert joined and CANARY_PASSWORD not in joined
    assert "Traceback" not in joined or "RuntimeError" in joined


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ('password="quoted-value-x"', "quoted-value-x"),
        ('password: "colon-quoted-x"', "colon-quoted-x"),
        (r"{\"password\":\"escaped-json-value\"}", "escaped-json-value"),
        (r'{"password": "pa\"ss-escaped"}', "ss-escaped"),
        ('{"tokens": ["tok-one-list", "tok-two-list"]}', "tok-one-list"),
        ("passphrase=pass-phrase-value", "pass-phrase-value"),
        ("credential=cred-value-xyz", "cred-value-xyz"),
        ("otp=123456", "123456"),
        (f"{PEM_OPEN}RSA PRIVATE KEY{PEM_CLOSE}\nAAAAtruncatedkeymaterial", "truncatedkeymaterial"),
    ],
)
def test_f123_shapes_are_redacted(text: str, leaked: str) -> None:
    assert leaked not in Redactor()(text)


def test_f132_redaction_time_is_linear_on_hostile_input() -> None:
    import time

    redact = Redactor([CANARY_PASSWORD])
    for hostile in (
        "password." * 8000,
        "password=" * 8000,
        '"password" ' * 4000,
        '"' * 16000,
        "a" * 64000,
        f"{PEM_OPEN}PRIVATE KEY{PEM_CLOSE}" + "x" * 64000,
        "Cookie: " + "a=b; " * 12000,
    ):
        start = time.perf_counter()
        redact(hostile)
        assert time.perf_counter() - start < 0.5, hostile[:20]


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ("password=" + "L" * 611 + "tail-secret-end", "tail-secret-end"),
        ('password= "quoted value with spaces"', "with spaces"),
        ("password      =      spaced-separator-value", "spaced-separator-value"),
        ("totp=123456", "123456"),
        ("totp_code=987654", "987654"),
        ("otpCode=445566", "445566"),
        ("recovery_code=recov-code-xyz", "recov-code-xyz"),
        ("{'Authorization': 'Basic dGVzdDpwYXNz'}", "dGVzdDpwYXNz"),
        ("('Authorization', 'Basic dGVzdDpwYXNz')", "dGVzdDpwYXNz"),
        ("postgresql://aegis:pa/ss-slash@db:5432/aegis", "pa/ss-slash"),
    ],
)
def test_po027_remaining_shapes_are_redacted(text: str, leaked: str) -> None:
    out = Redactor()(text)
    assert leaked not in out, out


def test_text_past_the_bound_is_dropped_before_patterns_run() -> None:
    from telemetry.redact import MAX_TEXT, TRUNCATED

    text = "x" * (MAX_TEXT + 50) + " password=tail-after-bound"
    out = Redactor()(text)
    assert "tail-after-bound" not in out
    assert out.endswith(TRUNCATED)


def test_registered_secret_is_removed_even_past_the_bound() -> None:
    from telemetry.redact import MAX_TEXT

    secret = "registered-long-value-0001"
    out = Redactor([secret])("y" * (MAX_TEXT + 10) + secret)
    assert secret not in out
