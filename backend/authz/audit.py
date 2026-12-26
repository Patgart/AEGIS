# SPDX-License-Identifier: AGPL-3.0-only
"""Narrow audit interface for the WP-005 draft (WP-006 owns the real sink).

The write runs inside the caller's transaction, so an audit failure rolls back the change it
records, and the reverse (F-062 pattern).
"""

from __future__ import annotations

from typing import Any, Protocol


class AuditSink(Protocol):
    def write(
        self,
        cur: Any,
        *,
        action: str,
        actor: str,
        subject: str,
        detail: str,
        outcome: str = "success",
    ) -> None: ...


class DraftAuditSink:
    """Writes to ``authz.audit_draft`` (0001). Detail carries reason classes only, never tokens."""

    def write(
        self,
        cur: Any,
        *,
        action: str,
        actor: str,
        subject: str,
        detail: str,
        outcome: str = "success",
    ) -> None:
        cur.execute(
            "INSERT INTO authz.audit_draft (action, actor, subject, detail, outcome)"
            " VALUES (%s, %s, %s, %s, %s)",
            (action, actor, subject, detail, outcome),
        )
