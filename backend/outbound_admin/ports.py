# SPDX-License-Identifier: AGPL-3.0-only
"""Narrow interfaces to the permission, second factor and audit owners (WP-005, WP-006)."""

from __future__ import annotations

from typing import Protocol

import psycopg


class Permissions(Protocol):
    def allowed(self, actor: str, permission: str) -> bool: ...


class SecondFactor(Protocol):
    def verify(self, actor: str, proof: str | None) -> bool: ...


class Audit(Protocol):
    def write(
        self, conn: psycopg.Connection, actor: str, event: str, detail: dict[str, object]
    ) -> None: ...
