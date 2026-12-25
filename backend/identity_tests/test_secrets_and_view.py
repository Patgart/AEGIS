# SPDX-License-Identifier: AGPL-3.0-only
"""WP-004 I1: setup secrets stay out of logs, output, events and the database (AC-04/AC-50
for the I1 paths); the one-shot ``identity.enrol`` command; the internal ``getSetupState``
view against the revision 6 draft (runtime parity, design section 6).
"""

from __future__ import annotations

import io
import json
import logging
import secrets
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from django.db import connection
from django.test import Client
from openapi_schema_validator import OAS31Validator

from identity import enrol, enrolment
from identity.enrolment import token_digest
from identity.models import Account, EnrolmentState

pytestmark = pytest.mark.usefixtures("fresh_state")

DRAFT = (
    Path(__file__).resolve().parents[2]
    / "docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml"
)


class NoSecondFactor:
    """TEST DOUBLE for the I2 second-factor step (does nothing)."""

    def provision(self, account: Account) -> None:
        return None


def run_enrol(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stdin: str, *args: str
) -> tuple[int, str, str]:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = enrol.main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def database_text() -> str:
    """Every row of every table in the test database, as text."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT quote_ident(table_schema) || '.' || quote_ident(table_name) "
            "FROM information_schema.tables WHERE table_type = 'BASE TABLE' "
            "AND table_schema NOT IN ('pg_catalog', 'information_schema')"
        )
        tables = [r[0] for r in cursor.fetchall()]
        chunks = []
        for table in tables:
            cursor.execute(f"SELECT coalesce(string_agg(t::text, '\n'), '') FROM {table} t")  # noqa: S608 - names from the catalogue
            chunks.append(cursor.fetchone()[0])
    return "\n".join(chunks)


def test_setup_secrets_appear_nowhere(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    token = secrets.token_urlsafe(32)
    password = "canary-" + secrets.token_hex(12)  # per-run canary, passes the policy
    digest = token_digest(token)

    code, out, err = run_enrol(monkeypatch, capsys, digest + "\n", "issue")
    assert code == 0 and json.loads(out)["token_version"] == 1
    context = enrolment.begin_setup(token)
    with pytest.raises(enrolment.SetupUnavailableError):
        enrolment.begin_setup(token + "wrong")
    enrolment.complete(
        context,
        username="admin",
        display_name="Admin",
        password=password,
        second_factor=NoSecondFactor(),
    )
    code2, out2, err2 = run_enrol(monkeypatch, capsys, token_digest("x") + "\n", "issue")
    assert code2 == 3

    logs = "\n".join(r.getMessage() for r in caplog.records)
    output = "\n".join((out, err, out2, err2, logs))
    for canary in (token, password, digest):
        assert canary not in output
    stored = database_text()
    assert token not in stored and password not in stored
    assert digest not in stored  # cleared at completion
    assert "enrolment token issued (version 1)" in logs
    assert "enrolment completed" in logs


def test_enrol_command_validates_input(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_enrol(monkeypatch, capsys, "not a digest\n", "issue")
    assert (code, out) == (2, "") and err.startswith("refused:")
    code, out, _ = run_enrol(monkeypatch, capsys, "0" * 64 + "\n", "issue", "--ttl-hours", "73")
    assert code == 2
    code, out, _ = run_enrol(monkeypatch, capsys, "", "state")
    assert (code, out) == (0, "open\n")
    assert EnrolmentState.objects.get().token_version == 0


# ---- getSetupState (internal view, apidev.identity_urls only) --------------------------


@cache
def draft() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(DRAFT.read_text())
    return loaded


def draft_errors(ref: str, instance: Any) -> list[str]:
    root = {"$ref": "#/x-check", "components": draft()["components"], "x-check": {"$ref": ref}}
    validator = OAS31Validator(root, format_checker=OAS31Validator.FORMAT_CHECKER)
    return [e.message for e in validator.iter_errors(instance)]


def get_setup() -> Any:
    return Client().get("/api/v1/setup", secure=True, headers={"host": "aegis.example.test"})


def test_setup_state_matches_the_revision_6_draft_while_open() -> None:
    op = draft()["paths"]["/api/v1/setup"]["get"]
    assert op["operationId"] == "getSetupState"
    response = get_setup()
    assert response.status_code == 200
    assert response["Content-Type"] == "application/json"
    assert response["Cache-Control"] == "no-store"
    assert response["X-Request-ID"]
    assert draft_errors("#/components/schemas/SetupState", response.json()) == []
    assert response.json() == {"state": "open"}
    assert "200" in op["responses"]


def test_setup_state_after_completion_is_setup_unavailable() -> None:
    token = secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token))
    enrolment.complete(
        enrolment.begin_setup(token),
        username="admin",
        display_name="Admin",
        password="synthetic correct horse battery 7",  # noqa: S106 - synthetic
        second_factor=NoSecondFactor(),
    )
    response = get_setup()
    assert response.status_code == 404
    assert response["Content-Type"] == "application/problem+json"
    assert response["Cache-Control"] == "no-store"
    body = response.json()
    assert draft_errors("#/components/schemas/Problem", body) == []
    assert body["code"] == "setup-unavailable"
    assert body["request_id"] == response["X-Request-ID"]
    example = draft()["components"]["responses"]["SetupUnavailable"]["content"][
        "application/problem+json"
    ]["example"]
    assert {k: body[k] for k in ("type", "title", "status", "code")} == example


def test_setup_state_refuses_other_methods() -> None:
    response = Client().post("/api/v1/setup", secure=True, headers={"host": "aegis.example.test"})
    assert response.status_code in (403, 405)  # CSRF first for unsafe methods (ADR-014)
    assert EnrolmentState.objects.get().state == "open"


def test_draft_declares_429_only_where_admission_applies() -> None:
    """DEC-029 on DEV-045 (a): the generic 429s on operations without a limiter are removed;
    the D6 admission operations keep 429 too-many-attempts. getCurrentSession keeps its
    revision 5 declaration (revision 5 is locked)."""
    paths = draft()["paths"]
    attempts = "#/components/responses/TooManyAttempts"
    admission_ops = [
        ("/api/v1/setup/token", "post"),
        ("/api/v1/setup/complete", "post"),
        ("/api/v1/session", "post"),
        ("/api/v1/session/second_factor", "post"),
        ("/api/v1/session/totp/confirm", "post"),
    ]
    for path, method in admission_ops:
        assert paths[path][method]["responses"]["429"] == {"$ref": attempts}, path
    for path, method in [
        ("/api/v1/auth/csrf", "get"),
        ("/api/v1/setup", "get"),
        ("/api/v1/session/totp", "post"),
        ("/api/v1/session", "delete"),
    ]:
        assert "429" not in paths[path][method]["responses"], path
    assert set(paths["/api/v1/setup"]["get"]["responses"]) == {"200", "404", "default"}
