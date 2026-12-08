"""Identity and tenant-boundary operations shared by the API and the operator CLI.

All functions run inside the caller's transaction. Tenant and account context are set
with ``set_config(..., true)``, i.e. transaction-local, so they can never leak to the
next user of a pooled connection.
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection, text

from app import audit
from app.core.config import Settings
from app.identity.capabilities import Capability, TenantRole, capabilities_for
from app.identity.credentials import PasswordService, normalize_login
from app.identity.tokens import new_session_token, session_token_hash


class IdentityError(Exception):
    """A business-rule failure with a stable error code and HTTP status."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --- context --------------------------------------------------------------------------


def set_account_context(conn: Connection, account_id: uuid.UUID) -> None:
    conn.execute(text("SELECT set_config('aegis.account_id', :v, true)"), {"v": str(account_id)})


def set_tenant_context(conn: Connection, tenant_id: uuid.UUID) -> None:
    conn.execute(text("SELECT set_config('aegis.tenant_id', :v, true)"), {"v": str(tenant_id)})


def lock_tenant_memberships(conn: Connection, tenant_id: uuid.UUID) -> None:
    """Serialize membership changes of one tenant (last-admin protection)."""
    conn.execute(text("SELECT lock_tenant_memberships(:t)"), {"t": tenant_id})


# --- authentication -------------------------------------------------------------------


@dataclass(frozen=True)
class Session:
    session_id: uuid.UUID
    account_id: uuid.UUID
    expires_at: datetime


def authenticate(
    conn: Connection,
    settings: Settings,
    passwords: PasswordService,
    raw_login: str,
    password: str,
    source: str,
) -> uuid.UUID | None:
    """Return the account id for valid credentials, else None. Records throttling + audit."""
    try:
        login = normalize_login(raw_login)
    except ValueError:
        passwords.verify(None, password)
        return None
    locked = conn.execute(
        text("SELECT login_locked_until(:l, :s)"), {"l": login, "s": source}
    ).scalar_one()
    if locked is not None:
        # While locked: no credential lookup, no Argon2 work and no new failure, so a
        # flood of attempts can neither burn CPU nor push the lock further out.
        audit.record(
            conn,
            action="session.login",
            outcome="failed",
            actor_type="anonymous",
            actor_id=None,
            details={"reason": "locked"},
        )
        return None
    row = conn.execute(
        text("SELECT account_id, password_hash, disabled FROM auth_lookup(:l)"), {"l": login}
    ).one_or_none()
    valid = passwords.verify(row.password_hash if row else None, password)
    if valid and row is not None and not row.disabled:
        conn.execute(text("SELECT login_succeeded(:l, :s)"), {"l": login, "s": source})
        audit.record(
            conn,
            action="session.login",
            outcome="success",
            actor_type="account",
            actor_id=row.account_id,
        )
        return uuid.UUID(str(row.account_id))
    conn.execute(
        text("SELECT login_failed(:l, :s, :th, :base, :max, :win)"),
        {
            "l": login,
            "s": source,
            "th": settings.login_lock_threshold,
            "base": settings.login_lock_base_seconds,
            "max": settings.login_lock_max_seconds,
            "win": settings.login_failure_window_seconds,
        },
    )
    reason = "disabled" if row is not None and row.disabled else "invalid_credentials"
    audit.record(
        conn,
        action="session.login",
        outcome="failed",
        actor_type="anonymous",
        actor_id=row.account_id if row else None,
        details={"reason": reason},
    )
    return None


def create_session(
    conn: Connection, settings: Settings, account_id: uuid.UUID
) -> tuple[str, datetime]:
    token = new_session_token()
    expires_at = conn.execute(
        text("SELECT session_create(:id, :h, :a, :abs)"),
        {
            "id": uuid.uuid4(),
            "h": session_token_hash(token),
            "a": account_id,
            "abs": settings.session_absolute_seconds,
        },
    ).scalar_one()
    return token, expires_at


def resolve_session(conn: Connection, settings: Settings, token: str) -> Session | None:
    row = conn.execute(
        text("SELECT session_id, account_id, expires_at FROM session_resolve(:h, :idle)"),
        {"h": session_token_hash(token), "idle": settings.session_idle_seconds},
    ).one_or_none()
    if row is None:
        return None
    return Session(uuid.UUID(str(row.session_id)), uuid.UUID(str(row.account_id)), row.expires_at)


def revoke_session(conn: Connection, token: str) -> uuid.UUID | None:
    account = conn.execute(
        text("SELECT session_revoke(:h)"), {"h": session_token_hash(token)}
    ).scalar_one()
    return uuid.UUID(str(account)) if account else None


# --- views ----------------------------------------------------------------------------


@dataclass(frozen=True)
class MembershipView:
    tenant_id: uuid.UUID
    tenant_name: str
    role: str
    capabilities: list[Capability]


@dataclass(frozen=True)
class AccountView:
    id: uuid.UUID
    login: str
    is_instance_admin: bool


def account_view(conn: Connection, account_id: uuid.UUID) -> AccountView:
    row = conn.execute(
        text("SELECT id, login, is_instance_admin FROM accounts WHERE id = :id"),
        {"id": account_id},
    ).one()
    return AccountView(uuid.UUID(str(row.id)), row.login, row.is_instance_admin)


def own_memberships(conn: Connection) -> list[MembershipView]:
    """Memberships of the account in context (RLS policy memberships_own)."""
    rows = conn.execute(
        text(
            "SELECT m.tenant_id, t.name, m.role FROM memberships m "
            "JOIN tenants t ON t.id = m.tenant_id "
            "WHERE m.account_id = ctx_account() ORDER BY t.name, m.tenant_id"
        )
    ).all()
    return [
        MembershipView(uuid.UUID(str(r.tenant_id)), r.name, r.role, capabilities_for(r.role))
        for r in rows
    ]


def membership_role(conn: Connection, tenant_id: uuid.UUID, account_id: uuid.UUID) -> str | None:
    return conn.execute(
        text("SELECT role FROM memberships WHERE tenant_id = :t AND account_id = :a"),
        {"t": tenant_id, "a": account_id},
    ).scalar_one_or_none()


# --- membership administration (tenant context must be set) ---------------------------


@dataclass(frozen=True)
class MemberRow:
    account_id: uuid.UUID
    login: str
    role: str


def encode_cursor(login: str) -> str:
    return base64.urlsafe_b64encode(login.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> str:
    try:
        return base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        raise IdentityError(422, "invalid_input", "Invalid cursor") from None


def list_members(
    conn: Connection, tenant_id: uuid.UUID, limit: int, cursor: str | None
) -> tuple[list[MemberRow], str | None]:
    after = decode_cursor(cursor) if cursor else ""
    rows = conn.execute(
        text(
            "SELECT m.account_id, a.login, m.role FROM memberships m "
            "JOIN accounts a ON a.id = m.account_id "
            "WHERE m.tenant_id = :t AND a.login > :after ORDER BY a.login LIMIT :lim"
        ),
        {"t": tenant_id, "after": after, "lim": limit + 1},
    ).all()
    items = [MemberRow(uuid.UUID(str(r.account_id)), r.login, r.role) for r in rows[:limit]]
    next_cursor = encode_cursor(items[-1].login) if len(rows) > limit else None
    return items, next_cursor


def _is_last_active_admin(conn: Connection, tenant_id: uuid.UUID, account_id: uuid.UUID) -> bool:
    """True if ``account_id`` is an active tenant admin and no other active admin exists.

    Disabled admins do not count. Callers hold the tenant's membership lock, which
    ``account_set_disabled`` also takes, so the answer cannot change before commit.
    """
    return bool(
        conn.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM accounts WHERE id = :a AND disabled_at IS NULL) "
                "AND NOT EXISTS (SELECT 1 FROM memberships m JOIN accounts a "
                "ON a.id = m.account_id WHERE m.tenant_id = :t AND m.role = 'tenant_admin' "
                "AND m.account_id <> :a AND a.disabled_at IS NULL)"
            ),
            {"t": tenant_id, "a": account_id},
        ).scalar_one()
    )


def add_member(
    conn: Connection, tenant_id: uuid.UUID, actor: uuid.UUID, raw_login: str, role: TenantRole
) -> MemberRow:
    """Operator CLI only (instance administrator); tenant context must be set."""
    login = normalize_login(raw_login)
    lock_tenant_memberships(conn, tenant_id)
    account = conn.execute(
        text("SELECT id, login FROM accounts WHERE login = :l AND disabled_at IS NULL"),
        {"l": login},
    ).one_or_none()
    if account is None:
        raise IdentityError(404, "account_not_found", "No active local account with that login")
    if membership_role(conn, tenant_id, account.id) is not None:
        raise IdentityError(409, "membership_exists", "Account is already a member")
    conn.execute(
        text("INSERT INTO memberships (tenant_id, account_id, role) VALUES (:t, :a, :r)"),
        {"t": tenant_id, "a": account.id, "r": role.value},
    )
    audit.record(
        conn,
        action="membership.created",
        outcome="success",
        actor_type="operator_cli",
        actor_id=actor,
        tenant_id=tenant_id,
        resource_type="account",
        resource_id=str(account.id),
        details={"role": role.value},
    )
    return MemberRow(uuid.UUID(str(account.id)), account.login, role.value)


def _audit_last_admin_refusal(
    conn: Connection,
    action: str,
    tenant_id: uuid.UUID,
    actor: uuid.UUID,
    account_id: uuid.UUID,
) -> None:
    # Recorded in the request transaction; the API commits it with the 409 response.
    audit.record(
        conn,
        action=action,
        outcome="failed",
        actor_type="account",
        actor_id=actor,
        tenant_id=tenant_id,
        resource_type="account",
        resource_id=str(account_id),
        details={"reason": "last_admin"},
    )


def change_member_role(
    conn: Connection,
    tenant_id: uuid.UUID,
    actor: uuid.UUID,
    account_id: uuid.UUID,
    role: TenantRole,
) -> MemberRow:
    lock_tenant_memberships(conn, tenant_id)
    current = membership_role(conn, tenant_id, account_id)
    if current is None:
        raise IdentityError(404, "not_found", "Not Found")
    if (
        current == TenantRole.TENANT_ADMIN
        and role != TenantRole.TENANT_ADMIN
        and _is_last_active_admin(conn, tenant_id, account_id)
    ):
        _audit_last_admin_refusal(conn, "membership.role_changed", tenant_id, actor, account_id)
        raise IdentityError(
            409, "last_admin", "A tenant must keep at least one active tenant admin"
        )
    if current != role.value:
        conn.execute(
            text("UPDATE memberships SET role = :r WHERE tenant_id = :t AND account_id = :a"),
            {"t": tenant_id, "a": account_id, "r": role.value},
        )
        audit.record(
            conn,
            action="membership.role_changed",
            outcome="success",
            actor_type="account",
            actor_id=actor,
            tenant_id=tenant_id,
            resource_type="account",
            resource_id=str(account_id),
            details={"role": role.value, "previous_role": current},
        )
    login = conn.execute(
        text("SELECT login FROM accounts WHERE id = :a"), {"a": account_id}
    ).scalar_one()
    return MemberRow(account_id, login, role.value)


def remove_member(
    conn: Connection, tenant_id: uuid.UUID, actor: uuid.UUID, account_id: uuid.UUID
) -> None:
    lock_tenant_memberships(conn, tenant_id)
    current = membership_role(conn, tenant_id, account_id)
    if current is None:
        raise IdentityError(404, "not_found", "Not Found")
    if current == TenantRole.TENANT_ADMIN and _is_last_active_admin(conn, tenant_id, account_id):
        _audit_last_admin_refusal(conn, "membership.removed", tenant_id, actor, account_id)
        raise IdentityError(
            409, "last_admin", "A tenant must keep at least one active tenant admin"
        )
    conn.execute(
        text("DELETE FROM memberships WHERE tenant_id = :t AND account_id = :a"),
        {"t": tenant_id, "a": account_id},
    )
    audit.record(
        conn,
        action="membership.removed",
        outcome="success",
        actor_type="account",
        actor_id=actor,
        tenant_id=tenant_id,
        resource_type="account",
        resource_id=str(account_id),
        details={"previous_role": current},
    )
