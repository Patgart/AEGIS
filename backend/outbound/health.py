# SPDX-License-Identifier: AGPL-3.0-only
"""Availability status for internet-dependent sources (NFR-019, WP-007 P8)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from outbound.client import OutboundError

Status = Literal["unknown", "available", "unavailable"]


@dataclass(frozen=True)
class HealthStatus:
    """Shows the last success, never a retry storm: one attempt per observation."""

    status: Status = "unknown"
    reason: str = ""  # a closed rule name, never a destination with path or query
    last_success: float | None = None


def observe(
    previous: HealthStatus,
    call: Callable[[], object],
    now: Callable[[], float],
) -> HealthStatus:
    """Run one attempt and return the new status; keeps the time of the last success."""
    try:
        call()
    except OutboundError as exc:
        return HealthStatus("unavailable", exc.rule, previous.last_success)
    return HealthStatus("available", "", now())
