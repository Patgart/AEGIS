# SPDX-License-Identifier: AGPL-3.0-only
"""Handlers for the process-level tests: each case is a kind run by `python -m jobs.run`."""

import time
from collections.abc import Mapping
from typing import Any


def _slow(_payload: Mapping[str, Any], check: Any) -> Mapping[str, Any]:
    for _ in range(30):  # about 3 s, with a checkpoint every 0.1 s
        check()
        time.sleep(0.1)
    return {"done": True}


def _stuck(_payload: Mapping[str, Any], _check: Any) -> Mapping[str, Any]:
    time.sleep(60)  # never checks: only the grace watchdog can end the process
    return {}


def _big(_payload: Mapping[str, Any], _check: Any) -> Mapping[str, Any]:
    return {"x": "a" * (300 * 1024)}


HANDLERS: dict[str, Any] = {
    "ok": lambda p, c: {"ok": 1},
    "none": lambda p, c: None,
    "list": lambda p, c: [1, 2],
    "datetime": lambda p, c: __import__("datetime").datetime(2026, 1, 1),
    "nan": lambda p, c: {"x": float("nan")},
    "nul": lambda p, c: {"x": "a\x00b"},
    "surrogate": lambda p, c: {"x": "\ud800"},
    "big": _big,
    "slow": _slow,
    "stuck": _stuck,
}


def no_refusals() -> list[str]:
    """A start-up check that finds nothing to refuse (the process-level proof uses it)."""
    return []
