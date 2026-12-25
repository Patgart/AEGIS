# SPDX-License-Identifier: AGPL-3.0-only
"""Print the live database state, or with ``--artifact`` this image's release, as JSON.

The installer composes its update record from both. Runs with the runtime principal.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from aegis.ops import state


class Command(BaseCommand):
    help = "Print database state or this image's release artifact as JSON."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--artifact",
            action="store_true",
            help="print this image's release and migration file hashes",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(
            state.dumps(state.artifact() if options["artifact"] else state.live_state())
        )
