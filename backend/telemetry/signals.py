# SPDX-License-Identifier: AGPL-3.0-only
"""Database and storage signals for readiness and metrics (ADM-013, T-5).

The collector only reads: it runs ``SHOW transaction_read_only`` and ``pg_database_size`` through
a caller-supplied scalar query function and reads the volume with ``shutil.disk_usage``. It never
writes, so it cannot change the state it reports. Reasons are fixed codes, never messages.
"""

from __future__ import annotations

import errno
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_MIN_FREE_BYTES = 512 * 1024 * 1024
ScalarQuery = Callable[[str], Any]
DiskUsage = Callable[[str], Any]


@dataclass(frozen=True)
class StorageSignals:
    database_read_only: bool | None
    database_size_bytes: int | None
    volume_free_bytes: int | None
    volume_total_bytes: int | None
    collection_errors: tuple[str, ...] = ()


def collect(
    query: ScalarQuery,
    data_path: str,
    *,
    disk_usage: DiskUsage = shutil.disk_usage,
) -> StorageSignals:
    errors: list[str] = []
    read_only: bool | None
    size: int | None
    free: int | None
    total: int | None
    try:
        read_only = str(query("SHOW transaction_read_only")).strip().lower() == "on"
    except Exception as exc:
        read_only = None
        errors.append(f"database:{type(exc).__name__}")
    try:
        size = int(query("SELECT pg_database_size(current_database())"))
    except Exception as exc:
        size = None
        errors.append(f"database_size:{type(exc).__name__}")
    try:
        usage = disk_usage(data_path)
        free, total = int(usage.free), int(usage.total)
    except OSError as exc:
        free = total = None
        errors.append(f"volume:{type(exc).__name__}")
    return StorageSignals(read_only, size, free, total, tuple(errors))


def storage_reasons(
    signals: StorageSignals, *, min_free_bytes: int = DEFAULT_MIN_FREE_BYTES
) -> list[str]:
    """Readiness reason codes. Empty when storage is writable and has room."""
    reasons: list[str] = []
    if signals.database_read_only is None and signals.volume_free_bytes is None:
        # Nothing could be read: report an unknown state, never an empty (healthy) list.
        return ["storage_unknown"]
    if signals.database_read_only is None:
        reasons.append("database_unknown")
    elif signals.database_read_only:
        reasons.append("database_read_only")
    if signals.volume_free_bytes is None:
        reasons.append("volume_unknown")
    elif signals.volume_free_bytes < min_free_bytes:
        reasons.append("storage_low")
    return reasons


def write_failure_reason(exc: BaseException) -> str | None:
    """Map a failed write to a fixed reason code, or None when it is not a storage problem."""
    sqlstate = getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)
    if sqlstate == "53100":  # disk_full
        return "database_full"
    if sqlstate == "25006":  # read_only_sql_transaction
        return "database_read_only"
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "database_full"
    return None
