# SPDX-License-Identifier: AGPL-3.0-only
# Serialised migration: hold a PostgreSQL session advisory lock for the whole `migrate` run so
# two migration jobs (a retried one-shot, a second host-side invocation) can never interleave.
import os
import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection

LOCK_KEY = 0x4145474953  # "AEGIS"


class Command(BaseCommand):
    help = "Run migrate under a PostgreSQL advisory lock."

    def add_arguments(self, parser):
        parser.add_argument("--wait-seconds", type=int, default=300)
        parser.add_argument("--hold-seconds", type=float, default=0.0, help="probe only: hold the lock longer")

    def handle(self, *args, **opts):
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
                call_command("migrate", interactive=False, verbosity=1)
                # The runtime role gets DML on new tables through default privileges; the
                # migration history is the migrator's alone (F-010).
                cur.execute("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON django_migrations FROM %s"
                            % connection.ops.quote_name(os.environ.get("AEGIS_DB_RUNTIME_ROLE", "aegis_app")))
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s)", [LOCK_KEY])
                self.stdout.write("migration lock released")
