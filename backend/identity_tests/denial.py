# SPDX-License-Identifier: AGPL-3.0-only
"""Value-level evidence that a denied request changed nothing (PO-011 evidence correction).

Row counts cannot see an increment of an existing row, so :func:`snapshot` reads the values
that a denied request must not change: admission attempts per key and window, budget usage,
password-verified context attempts, events, account streaks and credential versions, TOTP
devices (state, last accepted step), recovery code use and the session registry (level, last
activity, expiry). :func:`seed` creates existing admission rows for the keys that a denied
request would use, so that a wrong increment changes a value instead of adding a row.

The queries are plain SQL so that the Caddy fixture (psycopg, admin connection) and the Django
tests (``django.db.connection``) compare exactly the same thing. Nothing secret is read: key
digests are HMACs, and no digest, sealed secret or session key is part of the snapshot.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from typing import Any

#: name -> query; every query has a total order so that equal states compare equal.
QUERIES: dict[str, str] = {
    "admission_counters": (
        "SELECT kind, left(key_digest, 12), window_start, attempts "
        "FROM identity_admissioncounter ORDER BY kind, key_digest, window_start"
    ),
    "admission_budgets": (
        "SELECT kind, window_start, used FROM identity_admissionbudget ORDER BY kind, window_start"
    ),
    "pending_contexts": (
        "SELECT id::text, attempts, expires_at FROM identity_pendingsecondfactor ORDER BY id"
    ),
    "events": "SELECT id, action, outcome FROM identity_securityevent ORDER BY id",
    "accounts": (
        "SELECT id::text, failed_streak, credential_version, is_active "
        "FROM identity_account ORDER BY id"
    ),
    "totp_devices": (
        "SELECT id::text, state, last_step, confirmed_at FROM identity_totpdevice ORDER BY id"
    ),
    "recovery_codes": "SELECT id, used_at FROM identity_recoverycode ORDER BY id",
    "sessions": (
        "SELECT id::text, level, last_seen_at, absolute_expiry, credential_version "
        "FROM identity_sessionrecord ORDER BY id"
    ),
}

Rows = tuple[tuple[Any, ...], ...]
Execute = Callable[[str, Sequence[Any]], list[tuple[Any, ...]]]


def snapshot(execute: Execute) -> dict[str, Rows]:
    return {name: tuple(tuple(row) for row in execute(sql, ())) for name, sql in QUERIES.items()}


def differences(before: dict[str, Rows], after: dict[str, Rows]) -> list[str]:
    """Names of the tables whose values changed (no values: they may be diagnostics)."""
    return [name for name in QUERIES if before[name] != after[name]]


def seed(
    execute: Execute,
    *,
    window: datetime,
    address_keys: Iterable[str] = (),
    account_keys: Iterable[str] = (),
    attempts: int = 1,
) -> None:
    """Existing admission rows (counter and budget) for the keys a denied request would use."""
    for kind, keys in (("address", address_keys), ("account", account_keys)):
        for key in keys:
            execute(
                "INSERT INTO identity_admissioncounter (kind, key_digest, window_start, attempts) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (kind, key_digest, window_start) "
                "DO UPDATE SET attempts = EXCLUDED.attempts RETURNING attempts",
                (kind, key, window, attempts),
            )
        execute(
            "INSERT INTO identity_admissionbudget (kind, window_start, used) VALUES (%s, %s, %s) "
            "ON CONFLICT (kind, window_start) DO UPDATE SET used = EXCLUDED.used RETURNING used",
            (kind, window, attempts),
        )


def django_execute(sql: str, params: Sequence[Any]) -> list[tuple[Any, ...]]:
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(sql, list(params))
        return list(cursor.fetchall()) if cursor.description else []
