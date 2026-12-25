# SPDX-License-Identifier: AGPL-3.0-only
"""F-064 / DEC-033: bounded structured logs, no request data or exception text.

Every check reads the **formatted** output of the configured JSON formatter, so a field that a
record carries but the formatter drops is shown to be absent from the line an operator sees.
"""

from __future__ import annotations

import io
import json
import logging
import sys
from collections.abc import Iterator
from typing import Any

import pytest
from django.test import Client

from aegis.ops import logs, views

CANARY = "f064-canary-5c1e"  # synthetic request-controlled marker


class Captured:
    def __init__(self) -> None:
        self.stream = io.StringIO()

    @property
    def text(self) -> str:
        return self.stream.getvalue()

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.text.splitlines()]

    def access(self) -> list[dict[str, Any]]:
        return [x for x in self.events() if x.get("event") == "http.request"]


@pytest.fixture
def logged(settings: Any) -> Iterator[Captured]:
    """The JSON formatter on the root logger; no line may contain the request canary."""
    settings.ALLOWED_HOSTS = ["aegis.test"]
    captured = Captured()
    handler = logging.StreamHandler(captured.stream)
    handler.setFormatter(logs.JsonFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        yield captured
    finally:
        root.removeHandler(handler)
    assert CANARY not in captured.text


def test_settings_use_the_json_formatter() -> None:
    from django.conf import settings

    assert isinstance(settings.LOGGING["formatters"], dict)
    assert isinstance(settings.LOGGING["root"], dict)
    assert settings.LOGGING["formatters"]["json"]["()"] == "aegis.ops.logs.JsonFormatter"
    assert settings.LOGGING["root"]["handlers"] == ["console"]
    handler = logging.getLogger().handlers[0]
    assert isinstance(handler.formatter, logs.JsonFormatter)


def test_gunicorn_config_has_no_access_log() -> None:
    from aegis.ops import gunicorn_conf

    assert gunicorn_conf.accesslog is None
    loggers = gunicorn_conf.logconfig_dict["loggers"]
    assert loggers["gunicorn.access"]["handlers"] == []
    assert (
        gunicorn_conf.logconfig_dict["formatters"]["json"]["()"] == "aegis.ops.logs.JsonFormatter"
    )


def record(name: str, msg: str, *args: Any, **extra: Any) -> logging.LogRecord:
    rec = logging.LogRecord(name, logging.ERROR, __file__, 1, msg, args, None)
    rec.__dict__.update(extra)
    return rec


def fmt(rec: logging.LogRecord) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(logs.JsonFormatter().format(rec))
    return out


def test_formatter_keeps_only_allowlisted_typed_fields() -> None:
    rec = record(
        "aegis.access",
        "http.request",
        aegis_event="http.request",
        aegis_fields={
            "status": 200,
            "duration_ms": 1.234,
            "request_id": "0" * 32,
            "path": f"/x/{CANARY}",
            "query": CANARY,
            "status_text": CANARY,
            "reasons": ["database-unavailable", CANARY],
        },
    )
    out = fmt(rec)
    assert set(out) == {
        "time",
        "severity",
        "logger",
        "event",
        "status",
        "duration_ms",
        "request_id",
        "reasons",
    }
    assert out["duration_ms"] == 1.2 and out["reasons"] == ["database-unavailable"]
    for bad in (
        {"status": "200"},
        {"status": True},
        {"request_id": CANARY},
        {"request_id": "A" * 32},
    ):
        out = fmt(record("aegis.access", "x", aegis_event="http.request", aegis_fields=bad))
        assert set(out) == {"time", "severity", "logger", "event"}


@pytest.mark.parametrize(
    ("name", "msg", "args"),
    [
        ("django.security.DisallowedHost", "Invalid HTTP_HOST header: %r.", (CANARY,)),
        ("django.request", "Internal Server Error: %s", (f"/p/{CANARY}",)),
        ("gunicorn.error", "Error handling request %s %s", ("GET", f"/?q={CANARY}")),
        ("gunicorn.error", "Invalid request from ip=%s: %s", ("192.0.2.1", CANARY)),
        ("some.library", "%s", (CANARY,)),
    ],
)
def test_foreign_messages_are_dropped(name: str, msg: str, args: tuple[Any, ...]) -> None:
    out = fmt(record(name, msg, *args, status_code=400))
    assert "message" not in out and CANARY not in json.dumps(out)
    assert out["event"] == "log" and out["logger"] == name and out["status"] == 400


def test_known_gunicorn_templates_and_aegis_messages_are_kept() -> None:
    assert (
        fmt(record("gunicorn.error", "Booting worker with pid: %s", 42))["message"]
        == "Booting worker with pid: 42"
    )
    assert (
        fmt(record("aegis.api.boundary", "csrf-failed reason=%s", "origin"))["message"]
        == "csrf-failed reason=origin"
    )


def test_exception_text_is_never_written() -> None:
    try:
        raise RuntimeError(CANARY)
    except RuntimeError:
        rec = logging.LogRecord("aegis.x", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
    out = logs.JsonFormatter().format(rec)
    assert CANARY not in out and "Traceback" not in out
    assert json.loads(out)["error_class"] == "RuntimeError"


def test_request_data_never_reaches_the_log(logged: Captured) -> None:
    client = Client(HTTP_HOST="aegis.test")
    response = client.get(
        f"/api/v1/{CANARY}/x?token={CANARY}&password={CANARY}",
        secure=True,
        HTTP_AUTHORIZATION=f"Bearer {CANARY}",
        HTTP_COOKIE=f"sessionid={CANARY}",
        HTTP_REFERER=f"https://elsewhere.invalid/?code={CANARY}",
        HTTP_USER_AGENT=f"agent {CANARY}",
        HTTP_X_REQUEST_ID=CANARY,
        HTTP_X_FORWARDED_FOR="203.0.113.9",
    )
    assert response.status_code == 404 and response["X-Request-ID"] != CANARY
    assert [e["status"] for e in logged.access()] == [404]
    assert "203.0.113.9" not in logged.text


def test_positive_access_event(logged: Captured) -> None:
    response = Client(HTTP_HOST="aegis.test").get(
        "/api/v1/meta", HTTP_USER_AGENT=CANARY, secure=True
    )
    assert response.status_code == 200
    access = logged.access()
    assert access == [
        {
            "time": access[0]["time"],
            "severity": "info",
            "logger": "aegis.access",
            "event": "http.request",
            "status": 200,
            "duration_ms": access[0]["duration_ms"],
            "request_id": response["X-Request-ID"],
        }
    ]


def test_health_probes_write_no_access_event(logged: Captured) -> None:
    client = Client(HTTP_HOST="aegis.test")
    for _ in range(5):
        assert client.get(f"/livez?q={CANARY}", secure=True).status_code == 200
    assert logged.access() == []


def test_denied_and_malformed_requests(logged: Captured) -> None:
    assert (
        Client().get("/api/v1/meta", HTTP_HOST=f"{CANARY}.invalid", secure=True).status_code == 400
    )
    assert Client(HTTP_HOST="aegis.test").post(
        "/api/v1/meta", {"x": CANARY}, secure=True
    ).status_code in (403, 405)
    assert Client(HTTP_HOST="aegis.test").get(f"/api/v1/%ff{CANARY}", secure=True).status_code in (
        400,
        404,
    )
    assert (
        Client(HTTP_HOST="aegis.test")
        .get("/api/v1/meta", HTTP_ACCEPT=f"{CANARY}/x", secure=True)
        .status_code
        < 500
    )
    events = logged.events()
    assert any(e["logger"] == "django.security.DisallowedHost" for e in events)
    assert len(logged.access()) == 4


@pytest.mark.urls("tests.logs_urls")
def test_unhandled_exception_logs_class_only(logged: Captured) -> None:
    from tests.logs_urls import CANARY as BOOM

    client = Client(HTTP_HOST="aegis.test", raise_request_exception=False)
    response = client.get(f"/__f064__/boom?q={CANARY}", secure=True)
    assert response.status_code == 500
    assert (
        BOOM not in logged.text and "Traceback" not in logged.text and "__f064__" not in logged.text
    )
    failure = next(e for e in logged.events() if e["logger"] == "django.request")
    assert failure["error_class"] == "RuntimeError" and failure["status"] == 500
    assert [(e["status"], e["severity"]) for e in logged.access()] == [(500, "error")]


def test_readiness_changes_are_logged_once(
    logged: Captured, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        views, "settings", SimpleNamespace(DATABASES={"default": {"ENGINE": "postgresql"}})
    )
    monkeypatch.setitem(views._last, "state", "unknown")
    monkeypatch.setitem(views._last, "reasons", ())
    sequence = iter(
        [["database unavailable (OperationalError)"]] * 5
        + [[]] * 5
        + [["update 7f3c is open (maintenance)", f"pending migrations: ['{CANARY}']"]] * 3
    )
    monkeypatch.setattr(views, "not_ready_reasons", lambda: next(sequence))
    client = Client(HTTP_HOST="aegis.test")
    codes = [client.get("/readyz", secure=True).status_code for _ in range(13)]
    assert codes == [503] * 5 + [200] * 5 + [503] * 3
    changes = [
        (e["previous"], e["state"], e.get("reasons"))
        for e in logged.events()
        if e["event"] == "readiness.changed"
    ]
    assert changes == [
        ("unknown", "not-ready", ["database-unavailable"]),
        ("not-ready", "ready", None),
        ("ready", "not-ready", ["migrations-pending", "update-open"]),
    ]
    assert len(logged.events()) == 3  # no access event and no Django 503 line per probe
