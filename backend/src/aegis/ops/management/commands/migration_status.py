# SPDX-License-Identifier: AGPL-3.0-only
"""Whether this release's migrations are completely applied (ADR-033, PO-012 F-015).

Used by ``aegisctl resolve`` after an interruption, with the TARGET image and the runtime
principal (read only), to tell a finished migration job from an unfinished one. It ignores an
open update marker, because resolving the update is what closes it.

Exit status: 0 every migration of this image is applied with matching integrity; 3 pending or
mismatched migrations; 1 database error.
"""

import sys
from typing import Any

from django.core.management.base import BaseCommand

from aegis.ops import state


class Command(BaseCommand):
    help = "Report pending or mismatched migrations of this release (read only)."

    def handle(self, *args: Any, **options: Any) -> None:
        files = state.artifact_migrations()
        integrity = state.integrity_rows()
        applied = state.applied_migrations()
        report = {
            "release": state.release_manifest()["release"],
            "pending": state.pending_migrations(),
            "mismatched": sorted(m for m in applied if m in files and integrity.get(m) != files[m]),
        }
        report["complete"] = not report["pending"] and not report["mismatched"]
        self.stdout.write(state.dumps(report))
        sys.exit(0 if report["complete"] else 3)
