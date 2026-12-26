# SPDX-License-Identifier: AGPL-3.0-only
# DRAFT, not in the product (WP-008 PO-059). Management command `serve_worker` for the aegis-worker
# service, beside `serve_check` in aegis/ops/management/commands/. The worker starts only through
# this command, so the web service's start-up check (aegis.ops.readiness.not_ready_reasons, ADR-033)
# runs in configured Django before any job is claimed. The database address comes from the product's
# settings and the password from its file, never from a variable in the Compose file.
import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from aegis.ops.readiness import not_ready_reasons
from jobs.run import main

PASSWORD_FILE = Path("/run/secrets/db_app_password")
HANDLERS = "aegis.jobs.handlers:HANDLERS"  # product code, created at integration


def _dsn() -> str:
    db = settings.DATABASES["default"]
    password = PASSWORD_FILE.read_text().strip()
    return (
        f"host={db['HOST']} port={db['PORT']} dbname={db['NAME']} "
        f"user={db['USER']} password={password} options='-c search_path=aegis'"
    )


class Command(BaseCommand):
    help = "Run the aegis-worker loop after the web service's start-up check."

    def add_arguments(self, parser: object) -> None:
        parser.add_argument("--grace", type=float, default=30.0)  # type: ignore[attr-defined]
        parser.add_argument("--health-file", default="/tmp/aegis-worker/health")  # type: ignore[attr-defined]

    def handle(self, *args: object, **options: object) -> None:
        reasons = not_ready_reasons()
        if reasons:
            raise CommandError("refusing to run the worker: " + "; ".join(reasons))
        os.environ["AEGIS_JOBS_DSN"] = _dsn()
        argv = [
            "--grace", str(options["grace"]),
            "--health-file", str(options["health_file"]),
            "--handlers", HANDLERS,
        ]
        if main(argv) != 0:
            raise CommandError("worker exited with an error; see the log class")
