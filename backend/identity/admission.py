# SPDX-License-Identifier: AGPL-3.0-only
"""Attempt admission before verification (ADR-034 r3 D6, F-045; probe P-8).

Before any password, TOTP or recovery-code verification the request reserves one slot on every
key that applies, for the current 15-minute window aligned to the Unix epoch:

1. the password-verified context, for code attempts only, limit 5 (``admit_context``); a code
   refused there takes no other slot;
2. the client address (IPv6 keyed by /64), limit 30;
3. the account, limit 10, keyed by the HMAC of the folded username whether or not the account
   exists.

Each reservation is one short transaction of conditional statements; no lock is held while a
hash or code is verified. Only the conditional increments change ``attempts``; nothing deletes,
decrements or resets a row of the current or previous window, a completed sign-in included. So
at most ``limit`` verifications start per key and window, whatever the number of workers,
processes or in-flight requests.

Key lifecycle: an existing account always has its own key. Every other new key (unknown name,
client address) first takes one unit of the kind's budget for the window (default 10,000);
once the budget is spent the request uses the kind's single overflow key, which has the same
limit. First allocation of such a key is serialised per kind and window on the budget row and
rechecks the key under that lock (F-050, COORD-20261221-PO-005), so concurrent first requests of
one key share one counter and one budget unit. Rows of windows older than the previous one are
deleted in bounded batches at admission.

The key digests are HMAC-SHA-256 under a subkey of ``SECRET_KEY`` (``salted_hmac``), so the
table holds no username or address in clear; admission does not depend on the identity key
ring, so a missing ring cannot open or close admission.

Client address (I2 boundary): the caller passes it. In I2 the internal views take it from
``REMOTE_ADDR`` as explicit trusted synthetic input; the production policy (Caddy's
``X-Aegis-Client-Ip``, relay attestation) is I3 (COORD-20261221-PO-004).
"""

from __future__ import annotations

import ipaddress
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import connection, transaction
from django.utils.crypto import salted_hmac

from identity.models import Account

WINDOW = timedelta(minutes=15)
ACCOUNT_LIMIT = 10
ADDRESS_LIMIT = 30
CONTEXT_LIMIT = 5
DEFAULT_KEY_BUDGET = 10_000
OVERFLOW_KEY = "0" * 64
RETENTION_BATCH = 1_000
_SALT = "aegis/identity/admission/v1"

# Test hook (contention tests only): called with (kind, key) when a reservation found no row
# for its key, before first allocation. Production code never sets it.
before_allocation: Callable[[str, str], None] | None = None


class TooManyAttemptsError(Exception):
    """Admission refused: answered 429 ``too-many-attempts`` with ``Retry-After``."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("too many attempts")
        self.retry_after = retry_after


class InvalidAddressError(ValueError):
    """The client address is missing or not an IP address (400)."""


@dataclass(frozen=True)
class Keys:
    address: str
    account: str
    account_exists: bool


def window_start(moment: datetime) -> datetime:
    seconds = int(WINDOW.total_seconds())
    return datetime.fromtimestamp(int(moment.timestamp()) // seconds * seconds, tz=UTC)


def retry_after(moment: datetime) -> int:
    end = window_start(moment) + WINDOW
    return max(1, math.ceil((end - moment).total_seconds()))


def _digest(value: str) -> str:
    return salted_hmac(_SALT, value, algorithm="sha256").hexdigest()


def address_key(address: str) -> str:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise InvalidAddressError("client address is not an IP address") from None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv6Address):
        return _digest("ip6:" + str(ipaddress.ip_network(f"{ip}/64", strict=False)))
    return _digest("ip4:" + str(ip))


def account_key(folded_username: str) -> str:
    return _digest("account:" + folded_username)


def keys_for(address: str, folded_username: str) -> Keys:
    return Keys(
        address_key(address),
        account_key(folded_username),
        Account.objects.filter(username=folded_username).exists(),
    )


def _budget() -> int:
    return int(getattr(settings, "AEGIS_IDENTITY_KEY_BUDGET", DEFAULT_KEY_BUDGET))


def _retain(cursor: Any, previous: datetime) -> None:
    for table in ("identity_admissioncounter", "identity_admissionbudget"):
        cursor.execute(
            f"DELETE FROM {table} WHERE id IN "  # noqa: S608 - fixed table names
            f"(SELECT id FROM {table} WHERE window_start < %s LIMIT %s)",
            [previous, RETENTION_BATCH],
        )


def _increment(cursor: Any, kind: str, key: str, window: datetime, limit: int) -> bool:
    cursor.execute(
        "UPDATE identity_admissioncounter SET attempts = attempts + 1 WHERE kind = %s "
        "AND key_digest = %s AND window_start = %s AND attempts < %s RETURNING attempts",
        [kind, key, window, limit],
    )
    return cursor.fetchone() is not None


def _upsert(cursor: Any, kind: str, key: str, window: datetime, limit: int) -> bool:
    cursor.execute(
        "INSERT INTO identity_admissioncounter AS a (kind, key_digest, window_start, attempts) "
        "VALUES (%s, %s, %s, 1) ON CONFLICT (kind, key_digest, window_start) "
        "DO UPDATE SET attempts = a.attempts + 1 WHERE a.attempts < %s RETURNING attempts",
        [kind, key, window, limit],
    )
    return cursor.fetchone() is not None


def reserve(kind: str, key: str, limit: int, moment: datetime, *, own_key: bool) -> bool:
    """Reserve one slot of ``key`` in the window of ``moment``; one short transaction.

    1. Fast path: the conditional increment of an existing row (no lock beyond that row).
       A row already at ``limit`` is refused without further statements; ``attempts`` never
       decreases within a window, so that answer cannot become wrong.
    2. An existing account's own key needs no budget: a conditional upsert, which PostgreSQL
       serialises on the unique (kind, key, window) index.
    3. First allocation of any other key (F-050): the kind's budget row for the window is
       locked ``FOR UPDATE``, which serialises every first allocation of that kind and window.
       Under that lock (READ COMMITTED: each statement sees all commits made before the lock
       was granted) the key is checked again; a row that another request allocated in the
       meantime is used (and never charged again). Only a key still missing spends one
       budget unit, or uses the overflow key when the budget is spent. So one key has one
       counter per window and costs at most one unit, and the bound is exact at the budget
       boundary.
    """
    window = window_start(moment)
    with transaction.atomic(), connection.cursor() as cursor:
        _retain(cursor, window - WINDOW)
        if _increment(cursor, kind, key, window, limit):
            return True
        cursor.execute(
            "SELECT attempts FROM identity_admissioncounter WHERE kind = %s "
            "AND key_digest = %s AND window_start = %s",
            [kind, key, window],
        )
        row = cursor.fetchone()
        if row is not None and row[0] >= limit:
            return False  # at the limit
        if before_allocation is not None:
            before_allocation(kind, key)
        if own_key:
            return _upsert(cursor, kind, key, window, limit)
        cursor.execute(
            "INSERT INTO identity_admissionbudget (kind, window_start, used) "
            "VALUES (%s, %s, 0) ON CONFLICT (kind, window_start) DO NOTHING",
            [kind, window],
        )
        cursor.execute(
            "SELECT used FROM identity_admissionbudget WHERE kind = %s AND window_start = %s "
            "FOR UPDATE",
            [kind, window],
        )
        (spent,) = cursor.fetchone()
        # Serialised from here on: recheck the key under the lock.
        if _increment(cursor, kind, key, window, limit):
            return True
        cursor.execute(
            "SELECT 1 FROM identity_admissioncounter WHERE kind = %s "
            "AND key_digest = %s AND window_start = %s",
            [kind, key, window],
        )
        if cursor.fetchone() is not None:
            return False  # allocated meanwhile and now at the limit
        if spent < _budget():
            cursor.execute(
                "UPDATE identity_admissionbudget SET used = used + 1 WHERE kind = %s "
                "AND window_start = %s",
                [kind, window],
            )
            return _upsert(cursor, kind, key, window, limit)
        return _upsert(cursor, kind, OVERFLOW_KEY, window, limit)


def admit(address: str, folded_username: str, moment: datetime) -> None:
    """Reserve the address slot, then the account slot; raise on the first refusal.

    A slot already reserved on the address stays spent when the account refuses
    (conservative: reservations are at least the verifications started).
    """
    keys = keys_for(address, folded_username)
    if not reserve("address", keys.address, ADDRESS_LIMIT, moment, own_key=False):
        raise TooManyAttemptsError(retry_after(moment))
    if not reserve("account", keys.account, ACCOUNT_LIMIT, moment, own_key=keys.account_exists):
        raise TooManyAttemptsError(retry_after(moment))


def admit_address(address: str, moment: datetime) -> None:
    """Address-only admission (setup token and setup completion: no account exists yet)."""
    if not reserve("address", address_key(address), ADDRESS_LIMIT, moment, own_key=False):
        raise TooManyAttemptsError(retry_after(moment))


def admit_context(context_id: str, moment: datetime) -> bool:
    """Reserve one of the 5 code attempts of a password-verified context (key 1)."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE identity_pendingsecondfactor SET attempts = attempts + 1 WHERE id = %s "
            "AND attempts < %s AND expires_at > %s RETURNING attempts",
            [context_id, CONTEXT_LIMIT, moment],
        )
        return cursor.fetchone() is not None
