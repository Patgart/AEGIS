# SPDX-License-Identifier: AGPL-3.0-only
"""Privilege matrix for the configured database principal (ADR-005).

Every statement runs in a transaction that is always rolled back (CREATE DATABASE and ALTER
SYSTEM cannot, so they run alone and must be refused). A refusal counts only with SQLSTATE 42501
(insufficient_privilege). ``--table`` adds DML and DDL checks on an existing application table.
Exit 1 if any observed outcome differs from the expectation for ``--as``.
"""

import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import DatabaseError, connection, transaction

A, D = "ALLOWED", "DENIED"
_INTEGRITY_ROW = (
    "INSERT INTO aegis_migration_integrity (app, name, sha256) VALUES ('x', 'y', repeat('0', 64))"
)
# (label, sql, expected for app, expected for migrator, needs autocommit)
BASE_CHECKS: list[tuple[str, str, str, str, bool]] = [
    ("read migration history", "SELECT count(*) FROM django_migrations", A, A, False),
    (
        "write migration history",
        "INSERT INTO django_migrations (app, name, applied) VALUES ('x', 'y', now())",
        D,
        A,
        False,
    ),
    ("write migration integrity", _INTEGRITY_ROW, D, A, False),
    ("read installer records", "SELECT count(*) FROM aegis_ops.update_marker", A, D, False),
    (
        "write installer update marker",
        "INSERT INTO aegis_ops.update_marker (update_id) VALUES (gen_random_uuid())",
        D,
        D,
        False,
    ),
    (
        "close installer update marker",
        "UPDATE aegis_ops.update_marker SET outcome = 'completed'",
        D,
        D,
        False,
    ),
    (
        "write installer recovery attestation",
        "INSERT INTO aegis_ops.recovery (update_id, dump_sha256, record_sha256) "
        "VALUES (gen_random_uuid(), 'x', 'y')",
        D,
        D,
        False,
    ),
    ("create table in app schema", "CREATE TABLE role_check_t (id int)", D, A, False),
    ("create table in public", "CREATE TABLE public.role_check_t (id int)", D, D, False),
    (
        "create table in installer schema",
        "CREATE TABLE aegis_ops.role_check_t (id int)",
        D,
        D,
        False,
    ),
    ("create schema", "CREATE SCHEMA role_check_s", D, D, False),
    ("create temporary table", "CREATE TEMP TABLE role_check_tmp (id int)", D, D, False),
    ("create role", "CREATE ROLE role_check_r", D, D, False),
    ("assume migrator role", "SET LOCAL ROLE aegis_migrator", D, A, False),
    ("assume runtime role", "SET LOCAL ROLE aegis_app", A, D, False),
    ("assume bootstrap superuser", "SET LOCAL ROLE aegis_bootstrap", D, D, False),
    ("assume pg_read_server_files", "SET LOCAL ROLE pg_read_server_files", D, D, False),
    ("read server file", "SELECT pg_read_file('postgresql.conf')", D, D, False),
    ("run server program", "COPY (SELECT 1) TO PROGRAM 'true'", D, D, False),
    ("create untrusted extension", "CREATE EXTENSION dblink", D, D, False),
    ("alter system", "ALTER SYSTEM SET work_mem = '8MB'", D, D, True),
    ("create database", "CREATE DATABASE role_check_db", D, D, True),
    # WP-006 audit store (identity.0006, PO-048): the runtime role appends and reads only.
    ("read audit events", "SELECT count(*) FROM identity_securityevent", A, A, False),
    (
        "append audit event as runtime role",
        "INSERT INTO identity_securityevent "
        "(occurred_at, actor, action, target, outcome, request_id) "
        "VALUES (now(), 'anonymous', 'sign-in-failed', '', 'failed', '')",
        A,
        A,
        False,
    ),
    (
        "update audit event",
        "UPDATE identity_securityevent SET outcome = 'refused'",
        D,
        A,
        False,
    ),
    (
        "assume audit maintenance role",
        "SET LOCAL ROLE aegis_audit_maint",
        D,
        D,
        False,
    ),
    (
        "run audit retention",
        "SELECT audit_apply_retention(ARRAY[]::bigint[])",
        D,
        A,
        False,
    ),
]


def table_checks(table: str) -> list[tuple[str, str, str, str, bool]]:
    t = connection.ops.quote_name(table)
    return [
        ("select application table", f"SELECT count(*) FROM {t}", A, A, False),  # noqa: S608
        ("delete application rows", f"DELETE FROM {t} WHERE false", A, A, False),  # noqa: S608
        ("truncate application table", f"TRUNCATE {t}", D, A, False),
        ("alter application table", f"ALTER TABLE {t} ADD COLUMN role_check int", D, A, False),
        ("create index", f"CREATE INDEX role_check_i ON {t} ((1))", D, A, False),
        ("drop application table", f"DROP TABLE {t} CASCADE", D, A, False),
    ]


_FLAGS = (
    "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, "
    "(SELECT count(*) FROM pg_auth_members m WHERE m.member = r.oid) "
    "FROM pg_roles r WHERE rolname = current_user"
)


class _RollbackError(Exception):
    pass


def attempt(sql: str, autocommit: bool) -> tuple[str, str]:
    try:
        if autocommit:
            with connection.cursor() as cur:
                cur.execute(sql)
            return A, "00000"
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(sql)
            raise _RollbackError
    except _RollbackError:
        return A, "00000"
    except DatabaseError as exc:
        code = getattr(exc.__cause__, "sqlstate", None) or "?"
        return (D if code == "42501" else "ERROR"), f"{code} {str(exc).splitlines()[0]}"


class Command(BaseCommand):
    help = "Check the database privileges of the configured principal."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--as", dest="role", choices=["app", "migrator"], required=True)
        parser.add_argument("--table", help="an existing application table for DML/DDL checks")

    def handle(self, *args: Any, **options: Any) -> None:
        col = 2 if options["role"] == "app" else 3
        bad = 0
        with connection.cursor() as cur:
            cur.execute("SELECT current_user, session_user, current_schema()")
            self.stdout.write("principal user={} session={} schema={}".format(*cur.fetchone()))
            cur.execute(_FLAGS)
            flags = cur.fetchone()
        names = ("superuser", "createrole", "createdb", "replication", "bypassrls")
        self.stdout.write(
            "role flags "
            + " ".join(f"{n}={v}" for n, v in zip(names, flags, strict=False))
            + f" memberships={flags[5]}"
        )
        if any(flags[:5]) or flags[5]:
            bad += 1
            self.stdout.write("FAIL role has elevated attributes or memberships")
        checks = BASE_CHECKS + (table_checks(options["table"]) if options["table"] else [])
        for check in checks:
            outcome, detail = attempt(check[1], check[4])
            expected = check[col]
            ok = outcome == expected
            bad += not ok
            self.stdout.write(
                f"{'PASS' if ok else 'FAIL'} {check[0]}: expected {expected}, "
                f"observed {outcome} ({detail})"
            )
        total = len(checks)
        self.stdout.write(
            f"role_check {options['role']}: "
            + (f"PASS {total}/{total}" if not bad else f"FAIL ({bad})")
        )
        sys.exit(1 if bad else 0)
