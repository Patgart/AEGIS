"""WP-008-10 (PO-033): report worker role separation, checked from the catalog.

One check serves three callers, so a manually provisioned database is validated the
same way wherever it is met:

- migration ``0008`` before it grants anything (fresh databases and upgrades from 0007);
- migration ``0009`` for databases that already reached ``0008`` without the check;
- the worker at start-up and the repeatable deployment preflight
  ``python -m app.reports.role_guard`` (docs/operations/RUNTIME.md).

The check only reads ``pg_roles``, ``pg_namespace`` and ``pg_proc`` and never changes
a privilege. Membership is tested with ``pg_has_role(..., 'MEMBER')``, which follows
indirect membership through intermediate roles. API access to the worker functions is
tested with ``has_function_privilege`` for every role the runtime role is a member of
(``SET ROLE`` reaches them even under NOINHERIT), which covers direct grants, grants
to PUBLIC and grants held by any role it can become.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import Connection, text

from app.core.config import Settings
from app.core.database import create_db_engine

WORKER_FUNCTIONS = (
    "report_job_claim(text, int)",
    "report_expiry_lock(int, int)",
    "report_pending_overdue(int)",
)

_PRIVILEGED = "SUPERUSER, BYPASSRLS, CREATEROLE, CREATEDB or REPLICATION"


def _role(conn: Connection, name: str) -> tuple[bool, bool] | None:
    """(can log in, privileged) for ``name``, or None when it does not exist."""
    row = conn.execute(
        text(
            "SELECT rolcanlogin, rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb "
            "OR rolreplication FROM pg_roles WHERE rolname = :n"
        ),
        {"n": name},
    ).one_or_none()
    return None if row is None else (bool(row[0]), bool(row[1]))


def _member(conn: Connection, member: str, of: str) -> bool:
    """Whether ``member`` is ``of`` or a direct or indirect member of it."""
    return bool(
        conn.execute(
            text(
                "SELECT coalesce((SELECT pg_has_role(m.oid, o.oid, 'MEMBER') "
                "FROM pg_roles m, pg_roles o WHERE m.rolname = :m AND o.rolname = :o), false)"
            ),
            {"m": member, "o": of},
        ).scalar()
    )


def worker_role_problems(
    conn: Connection,
    *,
    schema: str,
    worker: str,
    runtime: str,
    migrator: str | None = None,
) -> list[str]:
    """Every reason the configured roles break the worker boundary; empty when sound.

    The worker must be an existing, unprivileged login role that is neither the API's
    runtime role nor an owner (the migrator, the schema owner or the owner of a worker
    function), and shares no membership with any of them in either direction. The
    runtime role must not be a member of an owner and must not be able to execute the
    worker functions by any route.
    """
    problems: list[str] = []
    owners: dict[str, str] = {}
    if migrator:
        owners[migrator] = "migrator"
    schema_owner = conn.execute(
        text("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = :s"), {"s": schema}
    ).scalar()
    if schema_owner:
        owners.setdefault(str(schema_owner).strip('"'), "schema owner")
    functions: dict[str, str] = {}
    for fn in WORKER_FUNCTIONS:
        row = conn.execute(
            text(
                "SELECT p.oid::regprocedure::text, p.proowner::regrole::text FROM pg_proc p "
                "WHERE p.oid = to_regprocedure(:f)"
            ),
            {"f": f'"{schema}".{fn}'},
        ).one_or_none()
        if row is not None:
            functions[fn] = f"{schema}.{fn}"
            owners.setdefault(str(row[1]).strip('"'), f"owner of {fn}")

    role = _role(conn, worker)
    if role is None:
        return [
            f'report worker role "{worker}" does not exist: provision it first '
            "(scripts/provision-worker-role.sh)"
        ]
    can_login, privileged = role
    if worker == runtime:
        problems.append(f'report worker role "{worker}" is also the runtime role')
    for owner, kind in owners.items():
        if worker == owner:
            problems.append(f'report worker role "{worker}" is also the {kind} role')
    if not can_login:
        problems.append(f'report worker role "{worker}" cannot log in (NOLOGIN)')
    if privileged:
        problems.append(f'report worker role "{worker}" is privileged ({_PRIVILEGED})')

    if worker != runtime and _role(conn, runtime) is not None:
        for member, of in ((worker, runtime), (runtime, worker)):
            if _member(conn, member, of):
                problems.append(
                    f'role "{member}" is a member of "{of}": the report worker and the '
                    "runtime role must not share privileges through membership"
                )
        for owner, kind in owners.items():
            if runtime != owner and _member(conn, runtime, owner):
                problems.append(
                    f'runtime role "{runtime}" is a member of the {kind} "{owner}": the API '
                    "must not hold owner privileges"
                )
        for fn, signature in functions.items():
            # Any role the runtime role is a member of counts, inherited or not: a
            # NOINHERIT member can still SET ROLE and execute with that role's grants.
            if conn.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_roles r "
                    "WHERE pg_has_role(:r, r.oid, 'MEMBER') "
                    "AND has_function_privilege(r.oid, to_regprocedure(:f), 'EXECUTE'))"
                ),
                {"r": runtime, "f": f'"{schema}".{fn}'},
            ).scalar():
                problems.append(
                    f'runtime role "{runtime}" can execute {signature}: the API must not run '
                    "the cross-tenant worker functions"
                )
    for owner, kind in owners.items():
        if worker == owner:
            continue
        for member, of in ((worker, owner), (owner, worker)):
            if _member(conn, member, of):
                problems.append(
                    f'role "{member}" is a member of "{of}" ({kind}): the report worker must '
                    "not share privileges with an owner through membership"
                )
    return problems


def check(conn: Connection, settings: Settings, migrator: str | None = None) -> list[str]:
    return worker_role_problems(
        conn,
        schema=settings.db_schema,
        worker=settings.db_worker_role,
        runtime=settings.db_runtime_role,
        migrator=migrator,
    )


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    """Deployment preflight: exit 0 when the roles are sound, 1 with the reasons."""
    parser = argparse.ArgumentParser(
        prog="python -m app.reports.role_guard",
        description="Check report worker role separation (read-only; changes nothing).",
    )
    parser.parse_args(argv)
    settings = settings or Settings()
    engine = create_db_engine(settings)
    try:
        with engine.connect() as conn:
            problems = check(conn, settings)
    finally:
        engine.dispose()
    for p in problems:
        print(f"error: {p}", file=sys.stderr)
    if problems:
        print("remediation: docs/operations/RUNTIME.md (report worker role)", file=sys.stderr)
        return 1
    print(f'report worker role "{settings.db_worker_role}" is separated from the runtime role')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
