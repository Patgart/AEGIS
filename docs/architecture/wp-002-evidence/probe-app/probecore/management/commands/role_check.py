# SPDX-License-Identifier: AGPL-3.0-only
# Privilege matrix for the database principal of this service (F-010). Every statement runs in
# a transaction that is always rolled back (CREATE DATABASE cannot, so it runs alone and is
# expected to be refused). A refusal counts only with SQLSTATE 42501 (insufficient_privilege).
# Exit 1 if any observed outcome differs from the expectation for --as.
import sys

from django.db import DatabaseError, connection, transaction
from django.core.management.base import BaseCommand

A, D = "ALLOWED", "DENIED"
# (label, sql, expected for app, expected for migrator, needs autocommit)
CHECKS = [
    ("select business table", "SELECT count(*) FROM probecore_item", A, A, False),
    ("insert business row", "INSERT INTO probecore_item (name) VALUES ('synthetic-role-check')", A, A, False),
    ("update business row", "UPDATE probecore_item SET name = name WHERE id = 1", A, A, False),
    ("delete business row", "DELETE FROM probecore_item WHERE name = 'none'", A, A, False),
    ("read migration history", "SELECT count(*) FROM django_migrations", A, A, False),
    ("write migration history", "INSERT INTO django_migrations (app, name, applied) VALUES ('x', 'y', now())", D, A, False),
    ("write migration integrity", "INSERT INTO aegis_migration_integrity (app, name, sha256) VALUES ('x', 'y', repeat('0', 64))", D, A, False),
    ("read installer records", "SELECT count(*) FROM aegis_ops.update_marker", A, D, False),
    ("write installer update marker", "INSERT INTO aegis_ops.update_marker (update_id) VALUES (gen_random_uuid())", D, D, False),
    ("write installer recovery attestation", "INSERT INTO aegis_ops.recovery (update_id, dump_sha256) VALUES (gen_random_uuid(), 'x')", D, D, False),
    ("truncate business table", "TRUNCATE probecore_item", D, A, False),
    ("create table in app schema", "CREATE TABLE role_check_t (id int)", D, A, False),
    ("create table in public", "CREATE TABLE public.role_check_t (id int)", D, D, False),
    ("alter business table", "ALTER TABLE probecore_item ADD COLUMN role_check int", D, A, False),
    ("create index", "CREATE INDEX role_check_i ON probecore_item (id)", D, A, False),
    ("drop business table", "DROP TABLE probecore_item CASCADE", D, A, False),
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
]
FLAGS = ("SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, "
         "(SELECT count(*) FROM pg_auth_members m WHERE m.member = r.oid) FROM pg_roles r WHERE rolname = current_user")


class _Rollback(Exception):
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
            raise _Rollback
    except _Rollback:
        return A, "00000"
    except DatabaseError as exc:
        code = getattr(exc.__cause__, "sqlstate", None) or "?"
        return (D if code == "42501" else "ERROR"), f"{code} {str(exc).splitlines()[0]}"


class Command(BaseCommand):
    help = "Check the database privileges of the configured principal."

    def add_arguments(self, parser):
        parser.add_argument("--as", dest="role", choices=["app", "migrator"], required=True)

    def handle(self, *args, **opts):
        col = 2 if opts["role"] == "app" else 3
        bad = 0
        with connection.cursor() as cur:
            cur.execute("SELECT current_user, session_user, current_schema()")
            self.stdout.write("principal user=%s session=%s schema=%s" % cur.fetchone())
            cur.execute(FLAGS)
            flags = cur.fetchone()
        names = ("superuser", "createrole", "createdb", "replication", "bypassrls")
        self.stdout.write("role flags " + " ".join(f"{n}={v}" for n, v in zip(names, flags)) + f" memberships={flags[5]}")
        if any(flags[:5]) or flags[5]:
            bad += 1
            self.stdout.write("FAIL role has elevated attributes or memberships")
        for check in CHECKS:
            outcome, detail = attempt(check[1], check[4])
            expected = check[col]
            ok = outcome == expected
            bad += not ok
            self.stdout.write(f"{'PASS' if ok else 'FAIL'} {check[0]}: expected {expected}, observed {outcome} ({detail})")
        self.stdout.write(f"role_check {opts['role']}: {'PASS' if not bad else f'FAIL ({bad})'}")
        sys.exit(1 if bad else 0)
