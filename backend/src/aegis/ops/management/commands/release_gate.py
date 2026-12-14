# SPDX-License-Identifier: AGPL-3.0-only
"""Release gate (ADR-033 r3). Reads the installer's update record on standard input.

Exit status: 0 the named release may start (or cut over), 3 restore required, 4 stop.
"""

import json
import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from aegis.ops import state
from aegis.ops.gate import evaluate


class Command(BaseCommand):
    help = "Bind the update record to this database and image, then classify the state."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--mode", choices=["update", "recovery"], required=True)
        parser.add_argument(
            "--record-sha256",
            required=True,
            help="digest of the record as stored by the installer on the host",
        )
        parser.add_argument(
            "--selected",
            required=True,
            help="JSON: the installer's verified previous and target release artifacts",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        raw = sys.stdin.buffer.read()
        decision = evaluate(
            options["mode"],
            raw,
            options["record_sha256"],
            state.live_state(),
            state.artifact(),
            json.loads(options["selected"]),
        )
        self.stdout.write(state.dumps(decision.as_dict()))
        sys.exit(decision.exit_code)
