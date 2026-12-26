# SPDX-License-Identifier: AGPL-3.0-only
"""T-5: database full or read-only is reported by readiness reasons and the storage signals."""

import errno
import types
from collections.abc import Callable

import pytest

from telemetry.signals import collect, storage_reasons, write_failure_reason


def _usage(free: int, total: int = 10 * 1024**3) -> types.SimpleNamespace:
    return types.SimpleNamespace(free=free, total=total)


def _query(read_only: str = "off", size: int = 1000) -> Callable[[str], object]:
    def run(sql: str) -> object:
        if sql == "SHOW transaction_read_only":
            return read_only
        if "pg_database_size" in sql:
            return size
        raise AssertionError(sql)

    return run


def test_writable_database_with_room_reports_no_reason() -> None:
    signals = collect(_query(), "/data", disk_usage=lambda _p: _usage(5 * 1024**3))
    assert signals.database_read_only is False
    assert signals.database_size_bytes == 1000
    assert storage_reasons(signals) == []


def test_read_only_database_is_named_by_reason_code() -> None:
    signals = collect(_query(read_only="on"), "/data", disk_usage=lambda _p: _usage(5 * 1024**3))
    assert storage_reasons(signals) == ["database_read_only"]


def test_low_volume_space_is_named_by_reason_code() -> None:
    signals = collect(_query(), "/data", disk_usage=lambda _p: _usage(1024))
    assert storage_reasons(signals) == ["storage_low"]


def test_failing_query_gives_class_name_only_and_no_false_reason() -> None:
    def broken(_sql: str) -> object:
        raise RuntimeError("password authentication failed for user aegis")

    signals = collect(broken, "/data", disk_usage=lambda _p: _usage(5 * 1024**3))
    assert signals.database_read_only is None
    assert set(signals.collection_errors) == {"database:RuntimeError", "database_size:RuntimeError"}
    assert all("password" not in e for e in signals.collection_errors)
    assert storage_reasons(signals) == ["database_unknown"]


def test_missing_volume_is_recorded_not_raised() -> None:
    def gone(_p: str) -> object:
        raise FileNotFoundError("/data")

    signals = collect(_query(), "/data", disk_usage=gone)
    assert signals.volume_free_bytes is None
    assert signals.collection_errors == ("volume:FileNotFoundError",)
    assert storage_reasons(signals) == ["volume_unknown"]


class SqlstateError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__("write refused")
        self.sqlstate = code


@pytest.mark.parametrize(
    ("exc", "reason"),
    [
        (SqlstateError("53100"), "database_full"),
        (SqlstateError("25006"), "database_read_only"),
        (OSError(errno.ENOSPC, "No space left on device"), "database_full"),
        (ValueError("unrelated"), None),
    ],
)
def test_write_failures_map_to_fixed_reason_codes(exc: BaseException, reason: str | None) -> None:
    assert write_failure_reason(exc) == reason


def test_no_readable_signal_reports_unknown_not_healthy() -> None:
    def broken(_sql: str) -> object:
        raise RuntimeError("down")

    def gone(_p: str) -> object:
        raise FileNotFoundError("/data")

    signals = collect(broken, "/data", disk_usage=gone)
    assert storage_reasons(signals) == ["storage_unknown"]
