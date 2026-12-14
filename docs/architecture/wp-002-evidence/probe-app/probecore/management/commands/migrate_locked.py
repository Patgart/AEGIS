# SPDX-License-Identifier: AGPL-3.0-only
# Serialised migration: hold a PostgreSQL session advisory lock for the whole run so two
# migration jobs (a retried one-shot, a second host-side invocation) can never interleave.
# Migration integrity (F-014): before migrating, every already-applied migration must have an
# integrity record whose SHA-256 equals this image's file; then migrations are applied one at a
# time and each success is recorded with the hash of the file that was applied.
import os
import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from probecore.schema import INTEGRITY_TABLE, applied_migrations, artifact_migrations, integrity_rows

LOCK_KEY = 0x4145474953  # "AEGIS"


class Command(BaseCommand):
    help = "Run migrate under a PostgreSQL advisory lock, with migration integrity records."

    def add_arguments(self, parser):
        parser.add_argument("--wait-seconds", type=int, default=300)
        parser.add_argument("--hold-seconds", type=float, default=0.0, help="probe only: hold the lock longer")

    def handle(self, *args, **opts):
        runtime = connection.ops.quote_name(os.environ.get("AEGIS_DB_RUNTIME_ROLE", "aegis_app"))
        deadline = time.monotonic() + opts["wait_seconds"]
        with connection.cursor() as cur:
            while True:
                cur.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_KEY])
                if cur.fetchone()[0]:
                    break
                if time.monotonic() > deadline:
                    raise SystemExit("migration lock not acquired before deadline")
                self.stdout.write("migration lock held by another job; waiting")
                time.sleep(1)
            self.stdout.write("migration lock acquired")
            try:
                if opts["hold_seconds"]:
                    time.sleep(opts["hold_seconds"])
                cur.execute(f"CREATE TABLE IF NOT EXISTS {INTEGRITY_TABLE} (app varchar(255) NOT NULL, "
                            "name varchar(255) NOT NULL, sha256 char(64) NOT NULL, "
                            "applied timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (app, name))")
                cur.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {INTEGRITY_TABLE} FROM {runtime}")
                files = artifact_migrations()
                recorded = integrity_rows()
                bad = [m for m in applied_migrations() if recorded.get(m) is None or recorded[m] != files.get(m)]
                if bad:
                    raise SystemExit(f"refusing to migrate: applied migrations without a matching integrity record: {bad}")
                executor = MigrationExecutor(connection)
                plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
                for migration, backwards in plan:
                    if backwards:
                        raise SystemExit("refusing to migrate: plan contains a backwards step")
                    label = f"{migration.app_label}.{migration.name}"
                    call_command("migrate", migration.app_label, migration.name, interactive=False, verbosity=1)
                    cur.execute(f"INSERT INTO {INTEGRITY_TABLE} (app, name, sha256) VALUES (%s, %s, %s)",
                                [migration.app_label, migration.name, files[label]])
                    self.stdout.write(f"integrity recorded {label} {files[label][:12]}")
                if not plan:
                    self.stdout.write("No migrations to apply.")
                # The runtime role gets DML on new tables through default privileges; the
                # migration history is the migrator's alone (F-010).
                cur.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON django_migrations FROM {runtime}")
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])
                self.stdout.write("migration lock released")
