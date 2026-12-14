# SPDX-License-Identifier: AGPL-3.0-only
"""The one-shot migration job (ADR-033): the only path that changes the schema.

Runs as ``aegis_migrator`` and holds a PostgreSQL session advisory lock for the whole run, so
two migration jobs can never interleave. Before migrating it refuses if this image's migration
files differ from its release manifest, if the plan contains a backwards step, or if any
already-applied migration lacks an integrity record matching this image's file (so a corrected
release must keep applied migrations byte-identical). Each applied migration is then recorded
with the SHA-256 of the file that was applied.
"""

import os
import time
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from aegis.ops import state

LOCK_KEY = 0x4145474953  # "AEGIS"


class Command(BaseCommand):
    help = "Apply migrations under an advisory lock and record migration integrity."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--wait-seconds", type=int, default=300)

    def handle(self, *args: Any, **options: Any) -> None:
        runtime = connection.ops.quote_name(os.environ.get("AEGIS_DB_RUNTIME_ROLE", "aegis_app"))
        deadline = time.monotonic() + options["wait_seconds"]
        with connection.cursor() as cur:
            while True:
                cur.execute("SELECT pg_try_advisory_lock(%s)", [LOCK_KEY])
                row = cur.fetchone()
                if row and row[0]:
                    break
                if time.monotonic() > deadline:
                    raise CommandError("migration lock not acquired before deadline")
                self.stdout.write("migration lock held by another job; waiting")
                time.sleep(1)
            self.stdout.write("migration lock acquired")
            try:
                self._migrate(cur, runtime)
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])
                self.stdout.write("migration lock released")

    def _migrate(self, cur: Any, runtime: str) -> None:
        art = state.artifact()
        files: dict[str, str] = art["migrations"]
        if sorted(files) != art["manifest_migrations"]:
            raise CommandError(
                "refusing to migrate: migration files differ from the release manifest"
            )
        MigrationRecorder(connection).ensure_schema()
        table = state.INTEGRITY_TABLE
        cur.execute(
            f"CREATE TABLE IF NOT EXISTS {table} (app varchar(255) NOT NULL, "
            "name varchar(255) NOT NULL, sha256 char(64) NOT NULL, "
            "applied timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (app, name))"
        )
        cur.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {table} FROM {runtime}")
        recorded = state.integrity_rows()
        bad = [
            m
            for m in state.applied_migrations()
            if recorded.get(m) is None or recorded[m] != files.get(m)
        ]
        if bad:
            raise CommandError(
                "refusing to migrate: applied migrations without a matching "
                f"integrity record: {bad}"
            )
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if any(backwards for _, backwards in plan):
            raise CommandError("refusing to migrate: plan contains a backwards step")
        for migration, _ in plan:
            label = f"{migration.app_label}.{migration.name}"
            call_command(
                "migrate", migration.app_label, migration.name, interactive=False, verbosity=1
            )
            cur.execute(
                f"INSERT INTO {table} (app, name, sha256) VALUES (%s, %s, %s)",  # noqa: S608
                [migration.app_label, migration.name, files[label]],
            )
            self.stdout.write(f"integrity recorded {label} {files[label][:12]}")
        if not plan:
            self.stdout.write("No migrations to apply.")
        # The runtime role gets DML on new tables through default privileges; the migration
        # history is the migrator's alone (ADR-005).
        cur.execute(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON django_migrations FROM {runtime}")
