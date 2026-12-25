# SPDX-License-Identifier: AGPL-3.0-only
"""Start-up check of the web service (ADR-033).

The container entry point runs this before gunicorn. It refuses to serve while an update is
open, while migrations of this release are pending or while applied migrations do not match
this image's files. A plain ``docker compose up`` therefore cannot start a release in the
middle of a host-side update or against an unverified database.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from aegis.ops.readiness import not_ready_reasons


class Command(BaseCommand):
    help = "Refuse to serve unless the database is ready for this release."

    def handle(self, *args: Any, **options: Any) -> None:
        reasons = not_ready_reasons()
        if reasons:
            raise CommandError("refusing to serve: " + "; ".join(reasons))
        self.stdout.write("serve check passed")
