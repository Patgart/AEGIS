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
limit. Rows of windows older than the previous one are deleted in bounded batches at admission.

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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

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


def _retain(cursor: object, previous: datetime) -> None:
    for table in ("identity_admissioncounter", "identity_admissionbudget"):
        cursor.execute(  # type: ignore[attr-defined]
            f"DELETE FROM {table} WHERE id IN "  # noqa: S608 - fixed table names
            f"(SELECT id FROM {table} WHERE window_start < %s LIMIT %s)",
            [previous, RETENTION_BATCH],
        )


def reserve(kind: str, key: str, limit: int, moment: datetime, *, own_key: bool) -> bool:
    """Reserve one slot of ``key`` in the window of ``moment``; one short transaction."""
    window = window_start(moment)
    with transaction.atomic(), connection.cursor() as cursor:
        _retain(cursor, window - WINDOW)
        # READ COMMITTED: a row that another request inserts after this UPDATE's snapshot is
        # visible to the following SELECT. Then the UPDATE is repeated once (it sees the row
        # now) instead of reading "exists" as "at the limit", which would refuse a request
        # below the limit (found by test_cc2 in DEV-045; the bound itself was never exceeded).
        for _ in range(2):
            cursor.execute(
                "UPDATE identity_admissioncounter SET attempts = attempts + 1 WHERE kind = %s "
                "AND key_digest = %s AND window_start = %s AND attempts < %s RETURNING attempts",
                [kind, key, window, limit],
            )
            if cursor.fetchone():
                return True
            cursor.execute(
                "SELECT attempts FROM identity_admissioncounter WHERE kind = %s "
                "AND key_digest = %s AND window_start = %s",
                [kind, key, window],
            )
            row = cursor.fetchone()
            if row is None:
                break  # a new key
            if row[0] >= limit:
                return False  # the key is at its limit
        else:
            return False  # still not admitted after the repeat: refuse (conservative)
        if not own_key and key != OVERFLOW_KEY:
            cursor.execute(
                "INSERT INTO identity_admissionbudget (kind, window_start, used) "
                "VALUES (%s, %s, 0) ON CONFLICT (kind, window_start) DO NOTHING",
                [kind, window],
            )
            cursor.execute(
                "UPDATE identity_admissionbudget SET used = used + 1 WHERE kind = %s "
                "AND window_start = %s AND used < %s RETURNING used",
                [kind, window, _budget()],
            )
            if not cursor.fetchone():
                key = OVERFLOW_KEY
        cursor.execute(
            "INSERT INTO identity_admissioncounter AS a (kind, key_digest, window_start, attempts) "
            "VALUES (%s, %s, %s, 1) ON CONFLICT (kind, key_digest, window_start) "
            "DO UPDATE SET attempts = a.attempts + 1 WHERE a.attempts < %s RETURNING attempts",
            [kind, key, window, limit],
        )
        return cursor.fetchone() is not None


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
