# SPDX-License-Identifier: AGPL-3.0-only
"""Conditions under which the web service must not serve (readiness and start-up check)."""

from django.db import DatabaseError, connection

from aegis.ops import state


def not_ready_reasons() -> list[str]:
    try:
        connection.ensure_connection()
        ident = state.identity()
        reasons: list[str] = []
        if ident["installation_id"] is None:
            reasons.append("installation record missing")
        update = ident["update"]
        if update is not None and update["outcome"] is None:
            reasons.append(f"update {update['update_id']} is open (maintenance)")
        pending = state.pending_migrations()
        if pending:
            reasons.append(f"pending migrations: {pending}")
        files = state.artifact_migrations()
        integrity = state.integrity_rows()
        mismatched = [
            m for m in state.applied_migrations() if m in files and integrity.get(m) != files[m]
        ]
        if mismatched:
            reasons.append(f"applied migrations do not match this release's files: {mismatched}")
        return reasons
    except DatabaseError as exc:
        return [f"database unavailable ({type(exc).__name__})"]
