# SPDX-License-Identifier: AGPL-3.0-only
"""Helpers of the WP-004 I2 tests: a browser-like client with CSRF enforced, synthetic key
rings, enrolment through the internal API, TOTP codes from the shown secret, and the revision 6
draft validator. Synthetic data only."""

from __future__ import annotations

import base64
import json
import os
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from django.db import connection
from django.test import Client
from openapi_schema_validator import OAS31Validator

from identity import enrolment, keyring, totp
from identity.enrolment import token_digest

HOST = "aegis.example.test"
ORIGIN = f"https://{HOST}"
DRAFT = (
    Path(__file__).resolve().parents[2]
    / "docs/architecture/wp-004-evidence/contract-rev6/aegis-api-v1.rev6-draft.yaml"
)
SESSION_COOKIE = "__Host-aegis_session"


def make_ring(directory: Path, keys: int = 1) -> list[str]:
    """A key ring as D4 describes it: 0700 directory, one 0600 file per 32-byte key."""
    directory.mkdir(mode=0o700, exist_ok=True)
    ids = []
    for _ in range(keys):
        key = os.urandom(32)
        kid = keyring.key_id_of(key)
        fd = os.open(directory / f"{kid}.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(key)
        ids.append(kid)
    return ids


def write_marker(directory: Path, content: bytes) -> Path:
    """Write the ``active`` marker as a private (0600) file, replacing any earlier one."""
    marker = directory / "active"
    marker.unlink(missing_ok=True)
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(content)
    return marker


#: Caddy's address on the application network as the app sees it (never the client).
CADDY = "172.31.0.2"


class Browser:
    """A same-origin browser: HTTPS as Caddy reports it, CSRF checks enforced."""

    def __init__(self, address: str = "192.0.2.10", **extra: Any) -> None:
        # As Caddy forwards it (ADR-034 D7): the client address only in X-Aegis-Client-Ip;
        # REMOTE_ADDR is Caddy's own address on the application network.
        defaults: dict[str, Any] = {"HTTP_X_AEGIS_CLIENT_IP": address, "REMOTE_ADDR": CADDY}
        self.client = Client(
            HTTP_HOST=HOST,
            HTTP_X_FORWARDED_PROTO="https",
            enforce_csrf_checks=True,
            raise_request_exception=False,
            **{**defaults, **extra},
        )

    def csrf(self) -> str:
        if "csrftoken" not in self.client.cookies:
            response = self.client.get("/api/v1/auth/csrf")
            assert response.status_code == 200
        return str(self.client.cookies["csrftoken"].value)

    def session_key(self) -> str | None:
        morsel = self.client.cookies.get(SESSION_COOKIE)
        return morsel.value if morsel else None

    def get(self, path: str) -> Any:
        return self.client.get(path)

    def send(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        csrf: bool = True,
        origin: str | None = ORIGIN,
        raw: bytes | None = None,
        content_type: str = "application/json",
    ) -> Any:
        headers: dict[str, str] = {}
        if csrf:
            headers["HTTP_X_CSRFTOKEN"] = self.csrf()
        if origin is not None:
            headers["HTTP_ORIGIN"] = origin
        data = raw if raw is not None else (b"" if body is None else json.dumps(body).encode())
        any_client: Any = self.client
        return any_client.generic(method, path, data, content_type=content_type, **headers)


def secret_bytes(shown: str) -> bytes:
    return base64.b32decode(shown + "=" * (-len(shown) % 8))


def code_at(secret: bytes, moment: datetime) -> str:
    return totp.totp(secret, moment)


@dataclass
class Admin:
    """An enrolled synthetic administrator. Secret fields stay out of ``repr`` so that a
    failure report cannot print them (PO-007 F-052 diagnostics rule)."""

    username: str
    password: str = field(repr=False)
    secret: bytes = field(repr=False)
    recovery_codes: list[str] = field(repr=False)
    response: Any = field(repr=False)


def enrol_admin(browser: Browser, now: datetime, username: str = "admin") -> Admin:
    """The whole setup flow through the internal API (host token issue as the service)."""
    token = secrets.token_urlsafe(32)
    enrolment.issue(token_digest(token), clock=lambda: now)
    started = browser.send("POST", "/api/v1/setup/token", {"token": token})
    assert started.status_code == 200, started.content
    secret = secret_bytes(started.json()["totp"]["secret"])
    password = "synthetic-" + secrets.token_hex(10)
    done = browser.send(
        "POST",
        "/api/v1/setup/complete",
        {
            "username": username,
            "display_name": "Synthetic Administrator",
            "password": password,
            "totp_code": code_at(secret, now),
        },
    )
    assert done.status_code == 201, done.content
    return Admin(username, password, secret, done.json()["recovery_codes"], done)


@cache
def draft() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(DRAFT.read_text())
    return loaded


def draft_errors(ref: str, instance: Any) -> list[str]:
    root = {"$ref": "#/x-check", "components": draft()["components"], "x-check": {"$ref": ref}}
    validator = OAS31Validator(root, format_checker=OAS31Validator.FORMAT_CHECKER)
    return [e.message for e in validator.iter_errors(instance)]


def response_schema(path: str, method: str, status: int) -> tuple[str, dict[str, Any]]:
    """The draft's declared media type and schema reference for an operation's status."""
    responses = draft()["paths"][path][method.lower()]["responses"]
    declared = responses.get(str(status)) or responses["default"]
    if "$ref" in declared:
        name = declared["$ref"].rsplit("/", 1)[-1]
        declared = draft()["components"]["responses"][name]
    ((media, content),) = declared.get("content", {"": {"schema": {}}}).items()
    return media, content["schema"]


def parity_errors(path: str, method: str, response: Any) -> list[str]:
    """Runtime parity of one response with the draft: status declared, media type, headers,
    and the body against the declared schema."""
    errors = []
    responses = draft()["paths"][path][method.lower()]["responses"]
    if str(response.status_code) not in responses:
        errors.append(f"status {response.status_code} not declared")
    if response["Cache-Control"] != "no-store":
        errors.append("Cache-Control is not no-store")
    if not response.get("X-Request-ID"):
        errors.append("no X-Request-ID")
    if response.status_code == 204:
        return errors
    media, schema = response_schema(path, method, response.status_code)
    if response["Content-Type"] != media:
        errors.append(f"media type {response['Content-Type']} != {media}")
    ref = schema.get("$ref")
    if ref:
        errors += draft_errors(ref, response.json())
    return errors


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


def make_account(username: str, password: str, now: datetime) -> tuple[Any, bytes]:
    """A synthetic account with an active TOTP device, created directly (test fixture; the
    product creates accounts only through enrolment and, from I3, host recovery)."""
    from identity.models import Account, TotpDevice
    from identity.signin import TOTP_PURPOSE

    ring = keyring.load()
    account = Account(username=username, display_name=username.title(), created_at=now)
    account.set_password(password)
    account.save(force_insert=True)
    secret = totp.new_secret()
    key_id, sealed = keyring.seal(ring, TOTP_PURPOSE, str(account.id), secret)
    TotpDevice.objects.create(
        account=account,
        state="active",
        key_id=key_id,
        sealed_secret=sealed,
        created_at=now,
        confirmed_at=now,
    )
    return account, secret


def other_code(code: str) -> str:
    """A six-digit code that differs from ``code``."""
    return f"{(int(code) + 1) % 10**6:06d}"


def db_conninfo() -> dict[str, str]:
    """libpq parameters of the test database, for a second, independent connection."""
    from django.db import connection

    db = connection.settings_dict
    params = {
        "host": db["HOST"],
        "port": db["PORT"],
        "user": db["USER"],
        "password": db["PASSWORD"],
        "dbname": db["NAME"],
    }
    return {k: str(v) for k, v in params.items() if v}


def stored_session_rows() -> list[str]:
    """Row keys of both session stores (DEC-075): digest rows and legacy raw-key rows."""
    from django.contrib.sessions.models import Session

    from identity.models import DigestSession

    return sorted(
        [
            *DigestSession.objects.values_list("key_sha256", flat=True),
            *Session.objects.values_list("session_key", flat=True),
        ]
    )


def session_rows_exist(keys: set[str | None]) -> bool:
    """Is any of these session keys still stored, in either store (engine-agnostic)?"""
    from django.contrib.sessions.models import Session

    from identity.models import DigestSession
    from identity.signin import key_digest

    real = [k for k in keys if k]
    return (
        DigestSession.objects.filter(key_sha256__in=[key_digest(k) for k in real]).exists()
        or Session.objects.filter(session_key__in=real).exists()
    )
