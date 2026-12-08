"""Audit event writer (envelope in docs/architecture/IDENTITY_AND_TENANCY.md section 9).

Events are written in the caller's transaction, so an action and its audit record
commit or roll back together. ``details`` accepts only allow-listed keys; anything else
is a programming error rather than something to silently store.
"""

from __future__ import annotations

import json
import uuid
from typing import Literal

from sqlalchemy import Connection, text

from app.core.request_context import current_request_id

ActorType = Literal["account", "system", "operator_cli", "anonymous"]
Outcome = Literal["success", "denied", "failed"]

ALLOWED_DETAIL_KEYS = frozenset(
    {
        "role",
        "previous_role",
        "reason",
        "capability",
        "login",
        "name",
        "instance_admin",
        "outcome",
    }
)


def record(
    conn: Connection,
    *,
    action: str,
    outcome: Outcome,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    tenant_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    details: dict[str, object] | None = None,
) -> None:
    details = details or {}
    unknown = set(details) - ALLOWED_DETAIL_KEYS
    if unknown:
        raise ValueError(f"audit details keys not allowed: {sorted(unknown)}")
    conn.execute(
        text(
            "INSERT INTO audit_events (scope, tenant_id, actor_type, actor_id, action, "
            "resource_type, resource_id, outcome, request_id, details) VALUES "
            "(:scope, :tenant_id, :actor_type, :actor_id, :action, :resource_type, "
            ":resource_id, :outcome, :request_id, CAST(:details AS jsonb))"
        ),
        {
            "scope": "tenant" if tenant_id else "instance",
            "tenant_id": tenant_id,
            "actor_type": actor_type,
            "actor_id": actor_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "outcome": outcome,
            "request_id": current_request_id(),
            "details": json.dumps(details),
        },
    )
