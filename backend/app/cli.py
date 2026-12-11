"""Operator CLI for Phase 1 provisioning (docs/architecture/IDENTITY_AND_TENANCY.md s.7).

Run inside the backend image with the runtime role configuration, for example::

    docker compose run --rm -T api python -m app.cli bootstrap --login admin < password.txt

Passwords are read from stdin (one per line, or prompted on a terminal), never from
arguments. Every command except ``bootstrap`` and ``recover-admin`` authenticates an
instance administrator (``--as``) first. ``recover-admin`` is the break-glass path for a
lost last administrator: it needs the migrator credentials, so it runs in the ``migrate``
service (docs/operations/BACKUP_RESTORE.md).

Exit codes: 0 success, 1 error, 2 usage, 3 already bootstrapped, 4 authentication failed.
"""

from __future__ import annotations

import argparse
import getpass
import sys
import uuid
from collections.abc import Callable

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app import audit
from app.core.config import Settings
from app.core.database import create_db_engine
from app.core.logging import configure_logging
from app.identity import service
from app.identity.capabilities import TenantRole
from app.identity.credentials import CredentialPolicyError, normalize_login, password_service

EXIT_OK, EXIT_ERROR, EXIT_ALREADY, EXIT_AUTH = 0, 1, 3, 4
# Business-rule refusals raised by the database functions (SQLSTATE P0001 + HINT);
# their message is safe to show to the operator.
REFUSAL_HINTS = frozenset({"last_active_admin", "inactive_account"})


def _read_secret(prompt: str) -> str:
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    line = sys.stdin.readline()
    if not line:
        raise SystemExit(f"error: expected a line on stdin for: {prompt.strip()}")
    return line.removesuffix("\n").removesuffix("\r")


def _authenticate_operator(conn: Connection, settings: Settings, login: str) -> uuid.UUID | None:
    password = _read_secret(f"Password for {login}: ")
    account = service.authenticate(
        conn, settings, password_service(settings), login, password, "operator_cli"
    )
    if account is None:
        return None
    is_admin = conn.execute(
        text("SELECT is_instance_admin FROM accounts WHERE id = :a"), {"a": account}
    ).scalar_one()
    return account if is_admin else None


def cmd_bootstrap(conn: Connection, settings: Settings, args: argparse.Namespace) -> int:
    login = normalize_login(args.login)
    password_hash = password_service(settings).hash(_read_secret("New admin password: "))
    account_id = uuid.uuid4()
    created = conn.execute(
        text("SELECT bootstrap_admin(:id, :l, :h)"),
        {"id": account_id, "l": login, "h": password_hash},
    ).scalar_one()
    if not created:
        print("already bootstrapped; nothing changed", file=sys.stderr)
        return EXIT_ALREADY
    audit.record(
        conn,
        action="instance.bootstrapped",
        outcome="success",
        actor_type="operator_cli",
        actor_id=None,
        resource_type="account",
        resource_id=str(account_id),
        details={"login": login},
    )
    print(f"created instance administrator {login} ({account_id})")
    return EXIT_OK


def cmd_create_account(conn: Connection, settings: Settings, args: argparse.Namespace) -> int:
    actor = _authenticate_operator(conn, settings, args.as_login)
    if actor is None:
        return EXIT_AUTH
    login = normalize_login(args.login)
    password_hash = password_service(settings).hash(_read_secret(f"New password for {login}: "))
    account_id = uuid.uuid4()
    conn.execute(
        text("SELECT account_create(:actor, :id, :l, :h, :adm)"),
        {
            "actor": actor,
            "id": account_id,
            "l": login,
            "h": password_hash,
            "adm": args.instance_admin,
        },
    )
    audit.record(
        conn,
        action="account.created",
        outcome="success",
        actor_type="operator_cli",
        actor_id=actor,
        resource_type="account",
        resource_id=str(account_id),
        details={"login": login, "instance_admin": args.instance_admin},
    )
    print(f"created account {login} ({account_id})")
    return EXIT_OK


def cmd_create_tenant(conn: Connection, settings: Settings, args: argparse.Namespace) -> int:
    actor = _authenticate_operator(conn, settings, args.as_login)
    if actor is None:
        return EXIT_AUTH
    admin_login = normalize_login(args.admin)
    admin = conn.execute(
        text("SELECT id FROM accounts WHERE login = :l AND disabled_at IS NULL"),
        {"l": admin_login},
    ).scalar_one_or_none()
    if admin is None:
        print(f"error: no active account {admin_login}", file=sys.stderr)
        return EXIT_ERROR
    tenant_id = uuid.uuid4()
    conn.execute(
        text("SELECT tenant_create(:actor, :id, :n, :adm)"),
        {"actor": actor, "id": tenant_id, "n": args.name, "adm": admin},
    )
    audit.record(
        conn,
        action="tenant.created",
        outcome="success",
        actor_type="operator_cli",
        actor_id=actor,
        tenant_id=tenant_id,
        resource_type="tenant",
        resource_id=str(tenant_id),
        details={"name": args.name, "login": admin_login},
    )
    print(f"created tenant {args.name} ({tenant_id}) with tenant admin {admin_login}")
    return EXIT_OK


def cmd_add_member(conn: Connection, settings: Settings, args: argparse.Namespace) -> int:
    actor = _authenticate_operator(conn, settings, args.as_login)
    if actor is None:
        return EXIT_AUTH
    service.set_tenant_context(conn, args.tenant)
    if (
        conn.execute(text("SELECT 1 FROM tenants WHERE id = :t"), {"t": args.tenant}).first()
        is None
    ):
        print(f"error: no tenant {args.tenant}", file=sys.stderr)
        return EXIT_ERROR
    try:
        row = service.add_member(conn, args.tenant, actor, args.login, TenantRole(args.role))
    except service.IdentityError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    print(f"added {row.login} to tenant {args.tenant} as {row.role}")
    return EXIT_OK


def cmd_recover_admin(conn: Connection, settings: Settings, args: argparse.Namespace) -> int:
    is_owner = conn.execute(
        text(
            "SELECT pg_get_userbyid(nspowner) = current_user FROM pg_namespace WHERE nspname = :s"
        ),
        {"s": settings.db_schema},
    ).scalar_one_or_none()
    if not is_owner:
        print(
            "error: recover-admin needs the migrator credentials; run it in the migrate "
            "service: docker compose run --rm -T migrate python -m app.cli recover-admin ...",
            file=sys.stderr,
        )
        return EXIT_ERROR
    if conn.execute(text("SELECT 1 FROM instance_state WHERE id = 1")).first() is None:
        print("error: instance is not bootstrapped; use bootstrap", file=sys.stderr)
        return EXIT_ERROR
    login = normalize_login(args.login)
    password_hash = password_service(settings).hash(_read_secret(f"New password for {login}: "))
    # Same lock as account_set_disabled, so a concurrent disable cannot interleave.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('aegis.instance_admins', 0))"))
    account_id = conn.execute(
        text(
            "UPDATE accounts SET password_hash = :h, password_changed_at = now(), "
            "is_instance_admin = true, disabled_at = NULL WHERE login = :l RETURNING id"
        ),
        {"l": login, "h": password_hash},
    ).scalar_one_or_none()
    outcome = "existing_account"
    if account_id is None:
        outcome = "new_account"
        account_id = uuid.uuid4()
        conn.execute(
            text(
                "INSERT INTO accounts (id, login, password_hash, is_instance_admin) "
                "VALUES (:id, :l, :h, true)"
            ),
            {"id": account_id, "l": login, "h": password_hash},
        )
    conn.execute(
        text("UPDATE sessions SET revoked_at = now() WHERE account_id = :a AND revoked_at IS NULL"),
        {"a": account_id},
    )
    conn.execute(text("DELETE FROM login_attempts WHERE login = :l"), {"l": login})
    audit.record(
        conn,
        action="instance.admin_recovered",
        outcome="success",
        actor_type="operator_cli",
        actor_id=None,
        resource_type="account",
        resource_id=str(account_id),
        details={"login": login, "reason": outcome},
    )
    print(f"recovered instance administrator {login} ({account_id}); sign in with the new password")
    return EXIT_OK


def _account_change(
    action: str, fn: str, extra: Callable[[argparse.Namespace], object]
) -> Callable[[Connection, Settings, argparse.Namespace], int]:
    def run(conn: Connection, settings: Settings, args: argparse.Namespace) -> int:
        actor = _authenticate_operator(conn, settings, args.as_login)
        if actor is None:
            return EXIT_AUTH
        login = normalize_login(args.login)
        target = conn.execute(
            text(f"SELECT {fn}(:actor, :l, :x)"),
            {"actor": actor, "l": login, "x": extra(args)},
        ).scalar_one()
        if target is None:
            print(f"error: no account {login}", file=sys.stderr)
            return EXIT_ERROR
        audit.record(
            conn,
            action=action,
            outcome="success",
            actor_type="operator_cli",
            actor_id=actor,
            resource_type="account",
            resource_id=str(target),
            details={"login": login},
        )
        print(f"{action}: {login}")
        return EXIT_OK

    return run


def _new_hash(args: argparse.Namespace) -> str:
    return password_service(args.settings).hash(_read_secret("New password: "))


COMMANDS: dict[str, Callable[[Connection, Settings, argparse.Namespace], int]] = {
    "bootstrap": cmd_bootstrap,
    "create-account": cmd_create_account,
    "create-tenant": cmd_create_tenant,
    "add-member": cmd_add_member,
    "set-password": _account_change("account.password_changed", "account_set_password", _new_hash),
    "disable-account": _account_change("account.disabled", "account_set_disabled", lambda _: True),
    "recover-admin": cmd_recover_admin,
    "enable-account": _account_change("account.enabled", "account_set_disabled", lambda _: False),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("bootstrap", help="create the first instance administrator (once)")
    p.add_argument("--login", required=True)
    p = sub.add_parser("create-account", help="create a local account")
    p.add_argument("--as", dest="as_login", required=True)
    p.add_argument("--login", required=True)
    p.add_argument("--instance-admin", action="store_true")
    p = sub.add_parser("create-tenant", help="create a tenant and its first tenant admin")
    p.add_argument("--as", dest="as_login", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--admin", required=True, help="login of the first tenant admin")
    p = sub.add_parser("add-member", help="add an account to a tenant with a role")
    p.add_argument("--as", dest="as_login", required=True)
    p.add_argument("--tenant", required=True, type=uuid.UUID, help="tenant id")
    p.add_argument("--login", required=True)
    p.add_argument("--role", required=True, choices=[r.value for r in TenantRole])
    p = sub.add_parser(
        "recover-admin",
        help="break-glass: make LOGIN an active instance admin with a new password "
        "(migrator credentials)",
    )
    p.add_argument("--login", required=True)
    for name in ("set-password", "disable-account", "enable-account"):
        p = sub.add_parser(name)
        p.add_argument("--as", dest="as_login", required=True)
        p.add_argument("--login", required=True)
    return parser


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = settings or Settings()
    args.settings = settings
    configure_logging("WARNING")
    engine = create_db_engine(settings)
    try:
        with engine.connect() as conn:
            trans = conn.begin()
            try:
                code = COMMANDS[args.command](conn, settings, args)
            except (CredentialPolicyError, ValueError) as exc:
                trans.rollback()
                print(f"error: {exc}", file=sys.stderr)
                return EXIT_ERROR
            except DBAPIError as exc:
                trans.rollback()
                diag = getattr(exc.orig, "diag", None)
                if diag is not None and diag.message_hint in REFUSAL_HINTS:
                    print(f"error: {diag.message_primary}", file=sys.stderr)
                    return EXIT_ERROR
                print(
                    f"error: database rejected the operation ({exc.orig.__class__.__name__})",
                    file=sys.stderr,
                )
                return EXIT_ERROR
            # Failed authentication still commits: the throttling counter and audit
            # event must persist.
            trans.commit()
            if code == EXIT_AUTH:
                print("error: authentication as instance administrator failed", file=sys.stderr)
            return code
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
